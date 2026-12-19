"""Optional, snapshot-based @live sources backed by Chirp's SQLite watches."""

from __future__ import annotations

import asyncio
import math
import re
import threading
from collections.abc import Awaitable, Callable
from contextlib import aclosing
from contextvars import Context
from dataclasses import dataclass, fields
from typing import Any

from plume.live import TooManyConnections
from plume.output import check_links
from plume.types import ListOf, RecordRef, check_value


@dataclass(frozen=True, slots=True)
class BurrowSource:
    """Open one host-owned Burrow watch per active topic and serving loop.

    The factory receives a resolved, authorized topic. It must map that topic
    to a fixed projection shared by every permitted viewer. Never derive a
    projection from the first viewer's session. The host owns the database.
    """

    open_watch: Callable[[str], Awaitable[Any]]
    interval: float = 0.5

    def __post_init__(self):
        if (not callable(self.open_watch) or type(self.interval) not in (int, float)
                or not math.isfinite(self.interval) or self.interval <= 0):
            raise ValueError("Supply a watch factory and a finite positive poll interval.")


class Revoked(Exception):
    """Stop every source on this connection without emitting pending updates."""


def _row_source(page, sub, names):
    """Prove the live block is one independent row per record.

    Read the compiled Plume template. Only regenerate escaped field reads
    and plain markup for Chirp's isolated renderer. Never pass user-written
    expressions, helpers or template tags to a less restrictive environment.
    """
    from kida import nodes

    if page.loads or page.interactions or page.islands or sub.block == "plume_cell":
        return None
    ast = page.render_template.optimized_ast
    if ast is None:
        return None
    blocks = [n for n in ast.body if isinstance(n, nodes.Block) and n.name == sub.block]
    if len(blocks) != 1 or getattr(blocks[0], "condition", None) is not None:
        return None
    body = [n for n in blocks[0].body if not (isinstance(n, nodes.Data) and not n.value.strip())]
    if len(body) != 1 or not isinstance(body[0], nodes.For):
        return None
    loop = body[0]
    if (loop.recursive or loop.empty or loop.test is not None
            or not isinstance(loop.iter, nodes.Name) or loop.iter.name != sub.data
            or not isinstance(loop.target, nodes.Name)):
        return None
    parts = []
    for node in loop.body:
        if isinstance(node, nodes.Data):
            if "{" in node.value or "}" in node.value:
                return None
            parts.append(node.value)
        elif isinstance(node, nodes.Output) and node.escape:
            field = node.expr
            if not (isinstance(field, nodes.Getattr) and isinstance(field.obj, nodes.Name)
                    and field.obj.name == loop.target.name and field.attr in names
                    and re.fullmatch(r"[a-z][a-z0-9_]*", field.attr)):
                return None
            parts.append("{{ plume_item." + field.attr + " }}")
        else:
            return None
    markup = "".join(parts).strip()
    if not re.fullmatch(r"<li>(?:[^<]|</?(?:strong|em|span|b|i|code|small)>)*</li>", markup):
        return None
    return "{% block plume_cell %}" + markup + "{% end %}"


class _View:
    def __init__(self, page, sub):
        kind = page.document.data_by_name()[sub.data].type
        if sub.mode != "replace" or not isinstance(kind, ListOf) or not isinstance(kind.item, RecordRef):
            raise ValueError(f"Burrow topic {sub.topic!r} requires a replacement list of records.")
        self.records = page.document.record_map()
        self.kind = kind.item
        self.names = tuple(self.records[self.kind.name])
        self.source = _row_source(page, sub, self.names)

    def project(self, row):
        columns = {field.name for field in fields(row)}
        if not columns.issuperset(self.names):
            raise ValueError("The Burrow projection must include every declared record field.")
        value = {name: getattr(row, name) for name in self.names}
        if any(type(v) not in (str, int, float, bool, type(None)) for v in value.values()):
            raise TypeError("Burrow records must contain plain scalar values.")
        problems = check_value(value, self.kind, self.records, "live row")
        if problems:
            raise ValueError(problems[0])
        return value


class _Feed:
    """Only the watch and pure render artifacts live across requests."""

    def __init__(self):
        self.users = 0
        self.lock = asyncio.Lock()
        self.watch = None
        self.presentations = {}


class _Presentation:
    def __init__(self, watch, plan, view):
        from chirp.data._burrow import RowBlock
        from chirp.pages.reactive import BlockRef, DependencyIndex

        self.view = view
        self.index = DependencyIndex()
        self.index.register("plume_rows", BlockRef(plan.file, plan.sub.block, plan.sub.element))
        self.rows = None
        self.last = None
        if view.source:
            self.rows = watch.share_rows(
                RowBlock("plume_cell", "plume_item", "row-"),
                template_name=plan.file, source=view.source, delivery="direct",
            )

    def patch(self, delta, name, frame, positions):
        # The Burrow frame identifies this exact revision AND ordered edit
        # subset. A lagging connection may need a different set of rows.
        if self.last and self.last[0] is delta.frame:
            return self.last[1]
        edits = []
        for edit in delta.edits:
            row = edit.context["plume_item"]
            self.view.project(row)
            edits.append((positions[row.id], check_links(delta.render(edit))))
        event = frame({"m": "rows", "s": name, "edits": edits}, None)
        if delta.frame is not None:
            self.last = (delta.frame, event)
        return event


class Bindings:
    """Per-mount watch registry. Keep each event loop and resolved topic separate."""

    def __init__(self, tree, sources, authorize):
        if not callable(authorize):
            raise ValueError("Burrow live pages require live_authorize(request, topics).")
        self.sources = dict(sources)
        self.tree = tree
        self.views = {}
        patterns = set()
        for file, sub in tree.live_entries():
            if sub.topic in self.sources:
                patterns.add(sub.topic)
                self.views[file, sub.name] = _View(tree.page(file), sub)
        if patterns != self.sources.keys() or not all(isinstance(s, BurrowSource) for s in self.sources.values()):
            raise ValueError("Bind BurrowSource objects to exact declared @live topic patterns.")
        self._guard = threading.Lock()
        self._feeds = {}

    def bound(self, plan):
        return (plan.file, plan.sub.name) in self.views

    @staticmethod
    def _key(plan):
        return asyncio.get_running_loop(), plan.sub.topic, plan.topic

    def can_connect(self, hub, topics):
        with self._guard:
            active = {key[2] for key in self._feeds}
            return hub.can_connect(active.union(topics))

    def connect(self, hub, watched, published, since):
        # Reserve capacity before the first yield, but don't subscribe a
        # watch to published events or advance a replay cursor for it.
        keys = {self._key(p) for p in watched}
        with self._guard:
            active = {key[2] for key in keys.union(self._feeds)}
            if not hub.can_connect(active.union(published)):
                raise TooManyConnections("live connection or active topic limit reached")
            conn = hub.connect(tuple(published), since)
            for key in keys:
                if key not in self._feeds:
                    self._feeds[key] = _Feed()
                self._feeds[key].users += 1
            return conn

    def disconnect(self, conn, watched):
        with self._guard:
            for key in {self._key(p) for p in watched}:
                feed = self._feeds[key]
                feed.users -= 1
                if not feed.users:
                    del self._feeds[key]
            conn.close()

    async def _open(self, plan):
        with self._guard:
            feed = self._feeds[self._key(plan)]
        async with feed.lock:
            if feed.watch is None:
                factory = self.sources[plan.sub.topic].open_watch
                topic = plan.topic

                async def open_watch():
                    return await factory(topic)

                # A shared factory must never inherit the first request.
                feed.watch = await asyncio.create_task(open_watch(), context=Context())
            identity = (plan.file, plan.sub.name)
            if identity not in feed.presentations:
                feed.presentations[identity] = _Presentation(feed.watch, plan, self.views[identity])
            return feed.watch, feed.presentations[identity]

    async def events(self, plan, request, authorize, frame, patches):
        from chirp.realtime.events import FragmentDelta

        async def allowed(tenant, partition):
            if not await authorize():
                raise Revoked
            return True

        sub = plan.sub
        if not await authorize():
            raise Revoked
        watch, presentation = await self._open(plan)
        stream = watch.stream(
            presentation.index, "plume_rows", authorize=allowed,
            interval=self.sources[sub.topic].interval,
            row=presentation.rows if patches else None,
        )
        # Burrow emits a full snapshot whenever membership or ordering
        # changes. Keep keys server-side, including IDs omitted by @data.
        positions = {}
        async with aclosing(stream.generator) as generator:
            async for result in generator:
                if isinstance(result, FragmentDelta):
                    yield presentation.patch(result, sub.name, frame, positions)
                    continue
                rows = result.context["plume_rows"]
                payload = [presentation.view.project(row) for row in rows]
                values = {}
                if self.tree.page(plan.file).loads:
                    values = await self.tree.aresolve(plan.url, request=request)
                html = self.tree.render_live(plan, payload, loaded=values.get(plan.file))
                message = {"m": "replace", "s": sub.name, "html": html}
                if patches and presentation.rows is not None:
                    positions = {row.id: i for i, row in enumerate(rows) if type(row.id) is int}
                    message["count"] = len(rows)
                yield frame(message, None)


async def multiplex(streams, lifetime):
    """At most one pending item per source. Never queue changes for a stalled writer."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + lifetime
    pending = {}
    try:
        if len(streams) == 1:
            stream = streams[0]
            while loop.time() < deadline:
                timer = asyncio.timeout_at(deadline)
                try:
                    async with timer:
                        item = await anext(stream)
                except StopAsyncIteration:
                    return
                except TimeoutError:
                    if timer.expired():
                        return
                    raise
                yield item
            return
        for stream in streams:
            pending[asyncio.create_task(anext(stream))] = stream
        while pending:
            done, _ = await asyncio.wait(pending, timeout=deadline - loop.time(),
                                         return_when=asyncio.FIRST_COMPLETED)
            if not done:
                return
            for task in done:
                stream = pending.pop(task)
                try:
                    item = task.result()
                except StopAsyncIteration:
                    return
                yield item
                pending[asyncio.create_task(anext(stream))] = stream
    finally:
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        for stream in streams:
            await stream.aclose()

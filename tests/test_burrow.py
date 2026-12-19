"""The same typed list can use ordinary SSE or opt-in SQLite snapshots."""

import asyncio
import json
import sqlite3
from contextlib import AsyncExitStack, aclosing
from contextvars import ContextVar
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

pytest.importorskip("chirp")
from chirp.data import Database, shape
from chirp.data._burrow import Burrow, SharedRows, Window
from chirp.testing import TestClient

from plume.burrow import BurrowSource
from plume.chirp_plugin import PlumeRoutes, _live_stream, route_app
from plume.live import LiveHub

TOPIC = "notes/{tenant}"
PAGE = """@plume 1
title = "Notes"

@data
[types.Note]
id = "int"
body = "str"

[tenant]
type = "str"
input = true

[notes]
type = "list[Note]"
value = []

@layout
<main>
<ul id="notes">{% block feed %}{% for note in notes %}<li><b>{{ note.id }}</b> {{ note.body }}</li>{% end %}{% end %}</ul>
</main>

@live
[updates]
topic = "notes/{tenant}"
block = "feed"
element = "notes"
data = "notes"
"""
WINDOW = Window("notes", "tenant", "room", ("id", "body"), 5)
DDL = """CREATE TABLE notes (
 id INTEGER PRIMARY KEY, tenant INTEGER NOT NULL, room INTEGER NOT NULL, body TEXT NOT NULL
);
INSERT INTO notes VALUES (1,1,1,'one'),(2,1,1,'two'),(3,2,1,'other tenant');
"""


@shape(WINDOW.sql, scope=WINDOW.tenant)
@dataclass(frozen=True, slots=True)
class Note:
    id: int
    body: str


def setup(tmp_path, source=PAGE, *, window=WINDOW):
    root = tmp_path / "pages"
    page = root / "{tenant}" / "page.plume"
    page.parent.mkdir(parents=True)
    page.write_text(source)
    path = tmp_path / "notes.db"
    with sqlite3.connect(path) as db:
        db.executescript(DDL + window.migration())
    db.close()
    return root, path


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 10))


class Host:
    def __init__(self, path, *, window=WINDOW, model=Note):
        self.window = window
        self.model = model
        self.db = Database(f"sqlite:///{path}")
        self.opened = []
        self.denied = set()
        self.context = ContextVar("viewer", default=None)

    async def watch(self, topic):
        assert self.context.get() is None
        self.opened.append(topic)
        tenant = {"notes/a": 1, "notes/b": 2}[topic]
        return await Burrow.open(self.db, self.window, self.model, tenant=tenant, partition=1)

    async def authorize(self, request, topics):
        await asyncio.sleep(0)
        return request.headers.get("viewer") not in self.denied

    def options(self):
        return dict(burrow={TOPIC: BurrowSource(self.watch, interval=0.03)}, live_authorize=self.authorize)


async def subscribe(stack, routes, viewer, path="/a", version="2"):
    request = SimpleNamespace(headers={"viewer": viewer}, query={"plume-live": version})
    stream = await _live_stream(routes, request, path, "")
    gen = await stack.enter_async_context(aclosing(stream.generator))
    assert json.loads((await anext(gen)).data) == {"m": "hello"}
    return gen


async def message(gen):
    return json.loads((await anext(gen)).data)


def test_sharing_is_per_projection_and_baselines_remain_private(tmp_path, monkeypatch):
    root, path = setup(tmp_path)
    host = Host(path)
    routes = PlumeRoutes(root, **host.options())
    calls = []
    render = SharedRows._render_cell

    def counted(self, row):
        calls.append(row.id)
        return render(self, row)

    monkeypatch.setattr(SharedRows, "_render_cell", counted)

    async def go():
        host.context.set("viewer")
        async with AsyncExitStack() as stack:
            stack.push_async_callback(host.db.disconnect)
            streams = [await subscribe(stack, routes, v) for v in ("fast", "peer", "lag", "revoked")]
            fast, peer, lag, revoked = streams
            other = await subscribe(stack, routes, "other", "/b")
            first = await asyncio.gather(*(message(s) for s in (*streams, other)))
            assert all(m["count"] == 2 and "other tenant" not in m["html"] for m in first[:-1])
            assert first[-1]["count"] == 1
            assert sorted(host.opened) == ["notes/a", "notes/b"]
            host.denied.add("revoked")
            await host.db.execute("UPDATE notes SET body='<changed>' WHERE id=1")
            a, b = await asyncio.gather(anext(fast), anext(peer))
            assert a is b
            assert json.loads(a.data)["edits"] == [[1, "<li><b>1</b> &lt;changed&gt;</li>"]]
            assert calls == [1]
            assert await message(revoked) == {"m": "replace", "s": "updates", "html": ""}
            assert await message(revoked) == {"m": "revoked"}
            with pytest.raises(StopAsyncIteration):
                await anext(revoked)
            await host.db.execute("UPDATE notes SET body='new' WHERE id=2")
            assert [k for k, _ in (await message(fast))["edits"]] == [0]
            assert [k for k, _ in (await message(lag))["edits"]] == [0, 1]
            await host.db.execute("DELETE FROM notes WHERE id=1")
            assert (await message(fast))["count"] == 1
            await host.db.execute("UPDATE notes SET body='unrelated' WHERE id=3")
            assert (await message(other))["edits"] == [[0, "<li><b>3</b> unrelated</li>"]]
        assert not routes.burrow._feeds and not routes.live.connection_count

    run(go())


def test_denied_requests_open_nothing_and_reconnect_always_gets_snapshot(tmp_path):
    root, path = setup(tmp_path)
    host = Host(path)
    host.denied.add("denied")
    app = route_app(root, **host.options())

    async def go():
        async with TestClient(app) as client:
            url = "/a?plume-live=2&since=999"
            r = await client.sse(url, headers={"viewer": "denied"}, max_events=1, timeout=2)
            assert r.status == 403 and host.opened == []
            r = await client.sse(url, headers={"last-event-id": "999"}, max_events=2, timeout=2)
            assert json.loads(r.events[-1].data)["count"] == 2
            assert host.opened == ["notes/a"]
        await host.db.disconnect()

    run(go())


@pytest.mark.parametrize("version,expression", [
    ("1", "{{ note.body }}"), ("2", "{{ tenant }} {{ note.body }}"),
    ("2", "{{ note.body | upper }}"),
])
def test_old_clients_and_contextual_blocks_use_private_replacements(tmp_path, version, expression):
    root, path = setup(tmp_path, PAGE.replace("{{ note.body }}", expression))
    host = Host(path)
    routes = PlumeRoutes(root, **host.options())

    async def go():
        async with AsyncExitStack() as stack:
            stack.push_async_callback(host.db.disconnect)
            gen = await subscribe(stack, routes, "viewer", version=version)
            assert "count" not in await message(gen)
            await host.db.execute("UPDATE notes SET body='update' WHERE id=1")
            change = await message(gen)
            assert change["m"] == "replace" and "update" in change["html"].lower()
            if "tenant" in expression:
                assert "a update" in change["html"]

    run(go())


def test_mixed_stream_keeps_replay_ids_and_drops_pending_work_on_close(tmp_path):
    source = PAGE.replace("</main>", '<ol id="log">{% block log %}{% for n in notes %}<li>{{ n.body }}</li>{% end %}{% end %}</ol>\n</main>')
    source += """
[log]
topic = "log/{tenant}"
block = "log"
element = "log"
data = "notes"
mode = "append"
keep = 5
"""
    root, path = setup(tmp_path, source)
    host = Host(path)
    hub = LiveHub()
    routes = PlumeRoutes(root, live=hub, **host.options())

    async def go():
        async with AsyncExitStack() as stack:
            stack.push_async_callback(host.db.disconnect)
            stream = await subscribe(stack, routes, "viewer")
            assert (await message(stream))["m"] == "replace"
            cursor = hub.publish("log/a", [{"id": 1, "body": "log line"}])
            event = await anext(stream)
            assert event.id == str(cursor) and json.loads(event.data)["m"] == "append"
            host.denied.add("viewer")
            hub.publish("log/a", [{"id": 2, "body": "secret"}])
            assert (await message(stream))["html"] == ""
        assert not hub.connection_count and not routes.burrow._feeds

    run(go())


def test_watch_requires_explicit_binding_and_current_authorization(tmp_path):
    root, path = setup(tmp_path)
    host = Host(path)
    with pytest.raises(ValueError, match="live_authorize"):
        route_app(root, burrow={TOPIC: BurrowSource(host.watch)})
    with pytest.raises(ValueError, match="exact"):
        route_app(root, burrow={"other": BurrowSource(host.watch)}, live_authorize=host.authorize)
    with pytest.raises(ValueError, match="positive"):
        BurrowSource(host.watch, interval=0)
    page = root / "{tenant}" / "page.plume"
    page.write_text(PAGE + 'mode = "append"\n')
    with pytest.raises(ValueError, match="replacement"):
        route_app(root, **host.options())


def test_disconnect_cancels_only_one_reader_and_permission_is_checked_after_read(tmp_path, monkeypatch):
    root, path = setup(tmp_path)
    host = Host(path)
    routes = PlumeRoutes(root, **host.options())
    original = Burrow.refresh

    async def revoke_after_read(self, **kw):
        result = await original(self, **kw)
        host.denied.add("lost")
        return result

    monkeypatch.setattr(Burrow, "refresh", revoke_after_read)

    async def go():
        async with AsyncExitStack() as stack:
            stack.push_async_callback(host.db.disconnect)
            lost = await subscribe(stack, routes, "lost")
            assert (await message(lost))["html"] == ""
            await lost.aclose()
            a = await subscribe(stack, routes, "a")
            b = await subscribe(stack, routes, "b")
            await asyncio.gather(message(a), message(b))
            pending = asyncio.create_task(anext(a))
            await asyncio.sleep(0.015)
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
            assert routes.live.connection_count == 1
            await host.db.execute("UPDATE notes SET body='survived' WHERE id=1")
            assert "survived" in (await message(b))["edits"][0][1]
        assert not routes.burrow._feeds and not routes.live.connection_count

    run(go())


def test_real_eventsource_updates_one_node_and_revokes_only_one_viewer(tmp_path, monkeypatch):
    from pounce.testing import TestServer

    playwright = pytest.importorskip("playwright.sync_api")
    root, path = setup(tmp_path)
    host = Host(path)
    calls = []
    original = SharedRows._render_cell

    def count(self, row):
        calls.append(row.id)
        return original(self, row)

    monkeypatch.setattr(SharedRows, "_render_cell", count)
    app = route_app(root, managed_assets="bundle", **host.options())
    with playwright.sync_playwright() as runtime, runtime.chromium.launch() as browser:
        with TestServer(app, worker_mode="async", shutdown_timeout=2) as server:
            viewers = [browser.new_page(extra_http_headers={"viewer": name}) for name in ("a", "b")]
            try:
                for tab in viewers:
                    tab.set_default_timeout(8000)
                    tab.goto(server.url + "/a")
                    tab.wait_for_function("document.querySelector('#notes li:last-child')?.textContent.endsWith('one')")
                    tab.evaluate("window.first = document.querySelector('#notes li')")
                with sqlite3.connect(path) as conn:
                    conn.execute("UPDATE notes SET body='<changed>' WHERE id=1")
                for tab in viewers:
                    tab.wait_for_function("document.querySelector('#notes li:last-child').textContent.endsWith('<changed>')")
                    assert tab.evaluate("window.first === document.querySelector('#notes li')")
                    assert not tab.locator("#notes changed").count()
                assert calls == [1]
                host.denied.add("a")
                viewers[0].wait_for_function("!window.PlumeLive.connected && !document.querySelector('#notes li')")
                with conn:
                    conn.execute("UPDATE notes SET body='still allowed' WHERE id=2")
                viewers[1].wait_for_function("document.querySelector('#notes li').textContent.includes('still allowed')")
                assert viewers[0].locator("#notes").inner_text() == ""
                # Reconnect for a private snapshot if external code removed a target.
                viewers[1].evaluate("document.querySelector('#notes li').remove()")
                with conn:
                    conn.execute("UPDATE notes SET body='recovered' WHERE id=2")
                viewers[1].wait_for_function("document.querySelector('#notes li')?.textContent.includes('recovered')")
                conn.close()
            finally:
                for tab in viewers:
                    tab.close()
    run(host.db.disconnect())


def test_projection_keeps_undeclared_database_keys_off_the_wire(tmp_path):
    source = PAGE.replace('id = "int"\n', "").replace("<b>{{ note.id }}</b> ", "")
    root, path = setup(tmp_path, source)
    host = Host(path)
    routes = PlumeRoutes(root, **host.options())

    async def go():
        async with AsyncExitStack() as stack:
            stack.push_async_callback(host.db.disconnect)
            await host.db.execute("UPDATE notes SET id=987654321 WHERE id=1")
            stream = await subscribe(stack, routes, "viewer")
            initial = await anext(stream)
            assert "987654321" not in initial.data
            await host.db.execute("UPDATE notes SET body='updated' WHERE id=987654321")
            update = await anext(stream)
            assert "987654321" not in update.data
            assert json.loads(update.data)["edits"] == [[0, "<li>updated</li>"]]

    run(go())


def test_no_change_still_rechecks_current_access_and_releases_capacity(tmp_path):
    root, path = setup(tmp_path)
    host = Host(path)
    hub = LiveHub(max_connections=1)
    routes = PlumeRoutes(root, live=hub, **host.options())

    async def go():
        async with AsyncExitStack() as stack:
            stack.push_async_callback(host.db.disconnect)
            stream = await subscribe(stack, routes, "viewer")
            await message(stream)
            request = SimpleNamespace(headers={}, query={})
            assert (await _live_stream(routes, request, "/a", "")).status == 503
            pending = asyncio.create_task(message(stream))
            await asyncio.sleep(0.01)
            host.denied.add("viewer")
            assert (await pending)["html"] == ""
            assert await message(stream) == {"m": "revoked"}
        assert not routes.burrow._feeds and hub.connection_count == 0

    run(go())


def test_topic_capacity_is_reserved_before_open_and_freed_on_close(tmp_path):
    root, path = setup(tmp_path)
    host = Host(path)
    routes = PlumeRoutes(root, live=LiveHub(max_topics=1), **host.options())

    async def go():
        async with AsyncExitStack() as stack:
            stack.push_async_callback(host.db.disconnect)
            first = await subscribe(stack, routes, "a")
            second = await subscribe(stack, routes, "second")
            await first.aclose()
            request = SimpleNamespace(headers={}, query={})
            assert (await _live_stream(routes, request, "/b", "")).status == 503
            assert not host.opened
            await second.aclose()
            other = await subscribe(stack, routes, "b", "/b")
            assert (await message(other))["count"] == 1
        assert not routes.burrow._feeds

    run(go())


def test_access_error_clears_private_data_and_ends_the_stream(tmp_path):
    root, path = setup(tmp_path)
    host = Host(path)
    routes = PlumeRoutes(root, **host.options())

    def failed_policy(request, topics):
        raise RuntimeError("policy unavailable")

    async def go():
        async with AsyncExitStack() as stack:
            stack.push_async_callback(host.db.disconnect)
            stream = await subscribe(stack, routes, "a")
            assert (await message(stream))["count"] == 2
            routes.live_authorize = failed_policy
            await host.db.execute("UPDATE notes SET body='secret' WHERE id=1")
            assert (await message(stream))["html"] == ""
            assert await message(stream) == {"m": "revoked"}
            with pytest.raises(StopAsyncIteration):
                await anext(stream)

    run(go())


def test_request_loaders_are_private_and_rechecked_before_delivery(tmp_path):
    from plume.loaders import Loaders

    source = PAGE.replace("@layout", '[label]\ntype = "str"\nload = "label"\n\n@layout')
    source = source.replace("{{ note.body }}", "{{ label }} {{ note.body }}")
    root, path = setup(tmp_path, source)
    host = Host(path)
    loaders = Loaders()
    revoke_during_load = set()

    @loaders.get("label")
    async def label(ctx):
        name = ctx.request.headers["viewer"]
        await asyncio.sleep(0)
        if name in revoke_during_load:
            host.denied.add(name)
        return name

    routes = PlumeRoutes(root, loaders=loaders, **host.options())

    async def go():
        async with AsyncExitStack() as stack:
            stack.push_async_callback(host.db.disconnect)
            a = await subscribe(stack, routes, "Alice")
            b = await subscribe(stack, routes, "Bob")
            left, right = await asyncio.gather(message(a), message(b))
            assert "Alice one" in left["html"] and "Bob" not in left["html"]
            assert "Bob one" in right["html"] and "Alice" not in right["html"]
            assert host.opened == ["notes/a"]
            revoke_during_load.add("Alice")
            await host.db.execute("UPDATE notes SET body='changed' WHERE id=1")
            left, right = await asyncio.gather(message(a), message(b))
            assert left["html"] == ""
            assert "Bob changed" in right["html"] and "Alice" not in right["html"]
            assert await message(a) == {"m": "revoked"}

    run(go())

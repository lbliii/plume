"""Live data for Plume pages: the app publishes to topics, subscribed blocks update in the browser.

Pure asyncio and stdlib. Nothing here imports Chirp; plume.chirp_plugin streams it over SSE.

Memory is bounded everywhere a long-lived stream could grow:

* connections: at most max_connections open at once (TooManyConnections past that);
* per connection: a queue of at most queue_size events; past that the connection is
  marked overflowed, its queue is dropped, and it resynchronises from the replay rings;
* per topic: a replay ring of at most replay events;
* topics: at most max_topics remembered; idle topics (no subscribers) are evicted
  oldest-first;
* payloads: at most max_payload_bytes of JSON each;
* stream lifetime: hosts close a stream after stream_lifetime seconds; the browser
  reconnects with Last-Event-ID and misses nothing that is still in the ring.
"""

from __future__ import annotations

import asyncio
import heapq
import json
import re
import secrets
from collections import OrderedDict, deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace

TOPIC_SEGMENT = re.compile(r"^(?:[a-z0-9][a-z0-9_-]*|\{[a-z][a-z0-9_]*\})$")
CONCRETE_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_PLACEHOLDER = re.compile(r"^\{([a-z][a-z0-9_]*)\}$")


class LiveError(Exception):
    """Base class for live-data errors raised to the publisher or host."""


class UnknownTopic(LiveError, ValueError):
    """publish() named a topic that no declared subscription pattern matches."""


class PayloadRejected(LiveError, ValueError):
    """A payload is too large, not JSON, or does not match the subscribed data type."""


class TooManyConnections(LiveError):
    """No connection or active topic capacity remains. The host answers 503."""


def topic_problem(pattern: str) -> str | None:
    """Why a topic pattern from a .plume file is malformed, or None."""
    if not pattern or pattern.startswith("/") or pattern.endswith("/"):
        return "a topic is segments separated by /, with no leading or trailing /"
    for seg in pattern.split("/"):
        if not TOPIC_SEGMENT.match(seg):
            return f"segment {seg!r} must be lowercase letters, digits, - and _, or a {{name}} placeholder"
    return None


def placeholders(pattern: str) -> tuple[str, ...]:
    return tuple(m.group(1) for s in pattern.split("/") if (m := _PLACEHOLDER.match(s)))


def resolve_topic(pattern: str, values: dict[str, object]) -> str:
    """Fill {name} placeholders. A value that is not a safe single segment raises LiveError."""
    out = []
    for seg in pattern.split("/"):
        m = _PLACEHOLDER.match(seg)
        if not m:
            out.append(seg)
            continue
        v = values.get(m.group(1))
        if isinstance(v, bool) or not isinstance(v, (str, int)):
            raise LiveError(f"topic {pattern!r}: {m.group(1)!r} has no str or int value")
        s = str(v)
        if not CONCRETE_SEGMENT.match(s):
            raise LiveError(f"topic {pattern!r}: value {s!r} for {m.group(1)!r} is not one safe segment")
        out.append(s)
    return "/".join(out)


def matches(pattern: str, topic: str) -> bool:
    ps, ts = pattern.split("/"), topic.split("/")
    if len(ps) != len(ts):
        return False
    return all((_PLACEHOLDER.match(p) and CONCRETE_SEGMENT.match(t)) or p == t for p, t in zip(ps, ts))


@dataclass(frozen=True, slots=True)
class LiveEvent:
    seq: int
    topic: str
    payload: object
    checkpoint: bool = field(default=True, kw_only=True)  # safe to resume after this event
    kind: str = "event"  # "event" | "reset" (payload is the ring's replay for that topic)


@dataclass(slots=True)
class _Topic:
    ring: deque[tuple[int, object]]
    subscribers: set["Connection"] = field(default_factory=set)
    evicted_upto: int = 0  # highest seq that fell out of the ring


def _snapshots(topics: Iterable[str], history: Mapping[str, _Topic], head: int) -> deque[LiveEvent]:
    events = []
    for name in topics:
        ring = history[name].ring
        seq = ring[-1][0] if ring else head
        events.append(LiveEvent(seq, name, [p for _, p in ring], kind="reset", checkpoint=False))
    events.sort(key=lambda event: event.seq)
    if events:
        events[-1] = replace(events[-1], checkpoint=True)
    return deque(events)


def _after(name: str, state: _Topic, since: int) -> Iterable[LiveEvent]:
    for seq, payload in state.ring:
        if seq > since:
            yield LiveEvent(seq, name, payload)


class Connection:
    """One open stream. Read with get() and close it, or use async with."""

    def __init__(self, hub: "LiveHub", topics: tuple[str, ...], queue_size: int) -> None:
        self.hub = hub
        self.topics = topics
        self._queue: deque[LiveEvent] = deque()
        self._queue_size = queue_size
        self._snapshots: deque[LiveEvent] = deque()
        self._wake = asyncio.Event()
        self.overflowed = False
        self.overflows = 0
        self.closed = False

    def _push(self, event: LiveEvent) -> None:
        if self.closed:
            return
        if len(self._queue) >= self._queue_size:
            # slow consumer: drop everything queued and resync from the rings on next read
            self._queue.clear()
            self._snapshots.clear()
            self.overflowed = True
            self.overflows += 1
        elif not self.overflowed:
            self._queue.append(event)
        self._wake.set()

    def _replay(self, history: Mapping[str, _Topic], since: int, head: int) -> None:
        """Fill an empty connection from one consistent view of its topics."""
        if since == head:
            return
        if since > head:
            self._snapshots = _snapshots(self.topics, history, head)
        else:
            missed = tuple(
                name for name in self.topics
                if history[name].evicted_upto > since
                or (history[name].ring and history[name].ring[-1][0] > since)
            )
            if not missed:
                return
            # A gap requires a consistent reset. Only its final frame commits.
            if any(history[name].evicted_upto > since for name in missed):
                self._snapshots = _snapshots(missed, history, head)
            else:
                streams = (_after(name, history[name], since) for name in missed)
                for event in heapq.merge(*streams, key=lambda event: event.seq):
                    self._push(event)
                    if self.overflowed:
                        self.overflowed = False
                        self._snapshots = _snapshots(missed, history, head)
                        break
        self._wake.set()

    @property
    def queued(self) -> int:
        return len(self._queue)

    async def get(self, timeout: float | None = None) -> LiveEvent | None:
        """The next event, or None when timeout passes or the connection closes."""
        while True:
            if self.closed:
                return None
            if self.overflowed:
                self.overflowed = False
                self._snapshots = _snapshots(self.topics, self.hub._topics, self.hub.seq)
            if self._snapshots:
                return self._snapshots.popleft()
            if self._queue:
                return self._queue.popleft()
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), timeout)
            except TimeoutError:
                return None

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        self._snapshots.clear()
        self._queue.clear()
        self._wake.set()
        self.hub._disconnect(self)

    async def __aenter__(self) -> "Connection":
        return self

    async def __aexit__(self, *exc: object) -> None:
        self.close()


class LiveHub:
    """Where an app publishes live data for Plume pages.

        hub = LiveHub()
        app = route_app("runs", live=hub)
        hub.publish("runs/42/status", {"id": "42", "status": "running"})

    publish() is synchronous and must be called on the event loop's thread
    (use loop.call_soon_threadsafe(hub.publish, ...) from a worker thread).
    """

    def __init__(
        self,
        *,
        max_connections: int = 200,
        queue_size: int = 256,
        replay: int = 64,
        max_topics: int = 4096,
        max_payload_bytes: int = 256_000,
        stream_lifetime: float = 900.0,
        retry_ms: int = 3000,
        strict_topics: bool = True,
    ) -> None:
        for name, v in (("max_connections", max_connections), ("queue_size", queue_size), ("replay", replay), ("max_topics", max_topics), ("max_payload_bytes", max_payload_bytes)):
            if not isinstance(v, int) or v < 1:
                raise ValueError(f"{name} must be a positive int")
        self.max_connections = max_connections
        self.queue_size = queue_size
        self.replay = replay
        self.max_topics = max_topics
        self.max_payload_bytes = max_payload_bytes
        self.stream_lifetime = stream_lifetime
        self.retry_ms = retry_ms
        self.strict_topics = strict_topics
        self.generation = secrets.token_hex(16)
        self._seq = 0
        self._forgotten_upto = 0
        self._topics: OrderedDict[str, _Topic] = OrderedDict()
        self._connections: set[Connection] = set()
        self._patterns: dict[str, list[Callable[[object], list[str]]]] = {}

    # -- declaring -------------------------------------------------------

    def declare(self, pattern: str, check: Callable[[object], list[str]] | None = None) -> None:
        """Register a topic pattern a page subscribes to, with an optional payload check."""
        problem = topic_problem(pattern)
        if problem:
            raise ValueError(f"bad topic pattern {pattern!r}: {problem}")
        checks = self._patterns.setdefault(pattern, [])
        if check is not None:
            checks.append(check)

    @property
    def patterns(self) -> tuple[str, ...]:
        return tuple(self._patterns)

    # -- publishing ------------------------------------------------------

    @property
    def seq(self) -> int:
        """The id of the last published event. Pages render with this as their since."""
        return self._seq

    async def current_seq(self) -> int:
        """Read a pre-render cursor without blocking the serving loop."""
        return self.seq

    def _validate(self, topic: str, payload: object) -> tuple[str, object]:
        if not isinstance(topic, str) or not all(CONCRETE_SEGMENT.match(s) for s in topic.split("/")):
            raise UnknownTopic(f"topic {topic!r} is not a valid concrete topic")
        matched = [p for p in self._patterns if matches(p, topic)]
        if self.strict_topics and self._patterns and not matched:
            raise UnknownTopic(f"no page subscribes to a topic like {topic!r}; declared: {', '.join(sorted(self._patterns))}")
        try:
            text = json.dumps(payload, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as e:
            raise PayloadRejected(f"payload for {topic!r} is not JSON: {e}") from None
        if len(text.encode()) > self.max_payload_bytes:
            raise PayloadRejected(f"payload for {topic!r} is over {self.max_payload_bytes} bytes")
        frozen = json.loads(text)  # a private copy: later mutation by the app cannot leak in
        for p in matched:
            for check in self._patterns[p]:
                problems = check(frozen)
                if problems:
                    raise PayloadRejected(f"payload for {topic!r}: " + "; ".join(problems[:3]))
        return text, frozen

    def publish(self, topic: str, payload: object) -> int:
        """Send payload to every connection subscribed to topic. Returns the event id."""
        _, frozen = self._validate(topic, payload)
        self._seq += 1
        event = LiveEvent(self._seq, topic, frozen)
        state = self._topic(topic)
        if len(state.ring) == state.ring.maxlen:
            state.evicted_upto = state.ring[0][0]
        state.ring.append((event.seq, frozen))
        self._evict()
        for conn in tuple(state.subscribers):
            conn._push(event)
        return event.seq

    async def publish_async(self, topic: str, payload: object) -> int:
        """Publish through either in-memory or shared storage from an async handler."""
        return self.publish(topic, payload)

    def _topic(self, topic: str) -> _Topic:
        state = self._topics.get(topic)
        if state is None:
            # a topic forgotten earlier may have had events this subscriber missed
            state = self._topics[topic] = _Topic(deque(maxlen=self.replay), evicted_upto=self._forgotten_upto)
        else:
            self._topics.move_to_end(topic)
        return state

    def _evict(self) -> None:
        if len(self._topics) <= self.max_topics:
            return
        for name in list(self._topics):
            if len(self._topics) <= self.max_topics:
                break
            if not self._topics[name].subscribers:
                gone = self._topics.pop(name)
                if gone.ring:
                    self._forgotten_upto = max(self._forgotten_upto, gone.ring[-1][0])

    # -- connecting ------------------------------------------------------

    @property
    def connection_count(self) -> int:
        return len(self._connections)

    @property
    def topic_count(self) -> int:
        return len(self._topics)

    def can_connect(self, topics: Iterable[str]) -> bool:
        """Check capacity before the host commits its streaming response."""
        if len(self._connections) >= self.max_connections:
            return False
        wanted = set(topics)
        if len(self._topics) + len(wanted) <= self.max_topics:
            return True
        # Idle rings are evictable. Never evict a topic a reader depends on.
        active = sum(bool(state.subscribers) for name, state in self._topics.items() if name not in wanted)
        return active + len(wanted) <= self.max_topics

    def connect(self, topics: Iterable[str], since: int | None = None) -> Connection:
        """Replay in publish order. Resume only at events with checkpoint=True."""
        names = tuple(dict.fromkeys(topics))
        if not self.can_connect(names):
            raise TooManyConnections("live connection or active topic limit reached")
        conn = Connection(self, names, self.queue_size)
        self._connections.add(conn)
        for name in names:
            self._topic(name).subscribers.add(conn)
        # Pin all subscriptions before evicting idle topics, including when
        # every existing topic is already active.
        self._evict()
        if since is not None:
            conn._replay(self._topics, since, self._seq)
        return conn

    def _disconnect(self, conn: Connection) -> None:
        self._connections.discard(conn)
        for name in conn.topics:
            state = self._topics.get(name)
            if state is not None:
                state.subscribers.discard(conn)
        self._evict()

    def close_all(self) -> None:
        for conn in tuple(self._connections):
            conn.close()

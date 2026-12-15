"""A bounded, single-host event log for Plume pages served by multiple workers."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import sqlite3
import threading
from collections import deque
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import Context
from pathlib import Path
from typing import Any

from plume.live import Connection, LiveError, LiveEvent, LiveHub, TooManyConnections, _Topic


# Let adjacent commits share a query. After four consecutive local wakeups,
# return to the default polling cadence until the next quiet interval.
_BATCH_WINDOW = 0.003
_DEFAULT_POLL = 0.05


class SQLiteLiveHub(LiveHub):
    """Share a dedicated local file between Pounce threads and processes.

    Declare topics before starting workers. Use await hub.publish_async(...) in
    handlers. Synchronous publish() also works in a separate producer process.
    Each event loop owns its connections and one reader while subscribed.
    """

    def __init__(self, path: str | Path, *, poll_interval: float = _DEFAULT_POLL, **options: Any) -> None:
        super().__init__(**options)
        if str(path) in ("", ":memory:"):
            raise ValueError("SQLiteLiveHub needs a local file path")
        if not math.isfinite(poll_interval) or poll_interval <= 0:
            raise ValueError("poll_interval must be finite and positive")
        self.path = Path(path).resolve()
        self.poll_interval = poll_interval
        self._lock = threading.Lock()
        self._readers: dict[asyncio.AbstractEventLoop, _Reader] = {}
        self._armed: dict[asyncio.AbstractEventLoop, asyncio.Event] = {}
        self._initialize()

    @contextmanager
    def _transaction(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        # No handle crosses a fork, a thread boundary or an await. Reserve
        # the writer before reading the head so concurrent publishers serialize.
        db = sqlite3.connect(self.path, timeout=5)
        try:
            with db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
        finally:
            db.close()

    def _initialize(self) -> None:
        with self._transaction(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS plume_meta (
                id INTEGER PRIMARY KEY CHECK (id = 1), generation TEXT NOT NULL,
                head INTEGER NOT NULL, forgotten INTEGER NOT NULL,
                replay INTEGER NOT NULL, topics INTEGER NOT NULL, payload_bytes INTEGER NOT NULL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS plume_topics (
                topic TEXT PRIMARY KEY, latest INTEGER NOT NULL, lost INTEGER NOT NULL
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS plume_latest ON plume_topics(latest)")
            db.execute("""CREATE TABLE IF NOT EXISTS plume_events (
                seq INTEGER PRIMARY KEY, topic TEXT NOT NULL, payload TEXT NOT NULL
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS plume_history ON plume_events(topic, seq)")
            limits = (self.replay, self.max_topics, self.max_payload_bytes)
            db.execute("INSERT OR IGNORE INTO plume_meta VALUES (1, ?, 0, 0, ?, ?, ?)", (self.generation, *limits))
            generation, *stored = db.execute(
                "SELECT generation, replay, topics, payload_bytes FROM plume_meta WHERE id=1"
            ).fetchone()
            if tuple(stored) != limits:
                raise ValueError("all workers must agree on replay, max_topics and max_payload_bytes")
            self.generation = generation

    def _head(self, db: sqlite3.Connection) -> tuple[int, int]:
        generation, head, forgotten = db.execute(
            "SELECT generation, head, forgotten FROM plume_meta WHERE id=1"
        ).fetchone()
        if generation != self.generation:
            raise LiveError("live database replaced; restart the worker")
        return head, forgotten

    @property
    def seq(self) -> int:
        with self._transaction() as db:
            return self._head(db)[0]

    async def current_seq(self) -> int:
        return await asyncio.to_thread(lambda: self.seq)

    @property
    def topic_count(self) -> int:
        with self._transaction() as db:
            return db.execute("SELECT count(*) FROM plume_topics").fetchone()[0]

    def publish(self, topic: str, payload: object) -> int:
        text, _ = self._validate(topic, payload)
        return self._append(topic, text)

    async def publish_async(self, topic: str, payload: object) -> int:
        text, _ = self._validate(topic, payload)
        return await asyncio.to_thread(self._append, topic, text)

    def _append(self, topic: str, text: str) -> int:
        with self._transaction(write=True) as db:
            head, forgotten = self._head(db)
            seq = head + 1
            db.execute("INSERT INTO plume_events VALUES (?, ?, ?)", (seq, topic, text))
            row = db.execute(
                "SELECT seq FROM plume_events WHERE topic=? ORDER BY seq DESC LIMIT 1 OFFSET ?",
                (topic, self.replay),
            ).fetchone()
            lost = row[0] if row else 0
            if row:
                db.execute("DELETE FROM plume_events WHERE topic=? AND seq<=?", (topic, lost))
            # A previously evicted topic inherits the conservative watermark.
            db.execute(
                """INSERT INTO plume_topics VALUES (?, ?, ?)
                   ON CONFLICT(topic) DO UPDATE SET latest=excluded.latest, lost=max(lost, ?)""",
                (topic, seq, max(forgotten, lost), lost),
            )
            if db.execute("SELECT count(*) FROM plume_topics").fetchone()[0] > self.max_topics:
                oldest, forgotten = db.execute(
                    "SELECT topic, latest FROM plume_topics ORDER BY latest LIMIT 1"
                ).fetchone()
                db.execute("DELETE FROM plume_events WHERE topic=?", (oldest,))
                db.execute("DELETE FROM plume_topics WHERE topic=?", (oldest,))
            db.execute("UPDATE plume_meta SET head=?, forgotten=? WHERE id=1", (seq, forgotten))
        # Commit first. One pending callback per loop is enough for a burst.
        with self._lock:
            armed, self._armed = self._armed, {}
        for loop, changed in armed.items():
            try:
                loop.call_soon_threadsafe(changed.set, context=Context())
            except RuntimeError:
                if not loop.is_closed():
                    raise
        return seq

    def _read(self, requests: list[tuple[tuple[str, ...], int]]) -> tuple[int, dict[str, _Topic]]:
        """Read each changed topic once per poll, even with many subscribers."""
        pending = {}
        with self._transaction() as db:
            head, forgotten = self._head(db)
            cursors: dict[str, int] = {}
            for names, since in requests:
                if since == head:
                    continue
                # A future cursor needs an entire snapshot even when another
                # subscriber to the same topic is already caught up.
                cursor = since if 0 <= since <= head else -1
                for name in names:
                    cursors[name] = min(cursor, cursors.get(name, cursor))

            changed = {}
            full = False
            for name, since in cursors.items():
                row = db.execute("SELECT latest, lost FROM plume_topics WHERE topic=?", (name,)).fetchone()
                latest, lost = row if row else (0, forgotten)
                if latest > since or lost > since:
                    changed[name] = lost
                    # Gaps and potential queue overflow require replacement
                    # snapshots. The common case reads only newly appended rows.
                    if lost > since or head - since > self.queue_size:
                        full = True
            for name, lost in changed.items():
                rows = db.execute(
                    "SELECT seq, payload FROM plume_events WHERE topic=? AND seq>? ORDER BY seq",
                    (name, -1 if full else cursors[name]),
                ).fetchall()
                pending[name] = (lost, rows)
        # Release the SQLite read lock before decoding and rendering.
        history = {name: _Topic(deque()) for name in cursors}
        for name, (lost, rows) in pending.items():
            history[name].evicted_upto = lost
            history[name].ring.extend((seq, json.loads(payload)) for seq, payload in rows)
        return head, history

    @property
    def connection_count(self) -> int:
        with self._lock:
            return len(self._connections)

    def can_connect(self, topics: Iterable[str]) -> bool:
        return self.connection_count < self.max_connections and len(set(topics)) <= self.max_topics

    def connect(self, topics: Iterable[str], since: int | None = None) -> Connection:
        loop = asyncio.get_running_loop()
        names = tuple(dict.fromkeys(topics))
        cursor = self.seq if since is None else since
        with self._lock:
            if len(self._connections) >= self.max_connections or len(names) > self.max_topics:
                raise TooManyConnections("live connection or topic limit reached")
            reader = self._readers.get(loop)
            if reader is None:
                reader = self._readers[loop] = _Reader(self)
            conn = _SQLiteConnection(self, names, self.queue_size, reader)
            reader.cursors[conn] = cursor
            self._connections.add(conn)
        reader.start()
        return conn

    def _disconnect(self, conn: Connection) -> None:
        loop = asyncio.get_running_loop()
        with self._lock:
            self._connections.remove(conn)
            reader = self._readers[loop]
            reader.skipped.discard(conn)
            del reader.cursors[conn]
            if reader.cursors:
                return
            self._armed.pop(loop, None)
            del self._readers[loop]
        reader.stop()

    def close_all(self) -> None:
        with self._lock:
            readers = list(self._readers.items())
        for loop, reader in readers:
            loop.call_soon_threadsafe(reader.close)


class _SQLiteConnection(Connection):
    """Resume a skipped read when this consumer finishes its pending batch."""

    def __init__(self, hub: SQLiteLiveHub, names: tuple[str, ...], size: int, reader: _Reader) -> None:
        super().__init__(hub, names, size)
        self._reader = reader

    async def get(self, timeout: float | None = None) -> LiveEvent | None:
        event = await super().get(timeout)
        if event and not self.queued and not self._snapshots and self in self._reader.skipped:
            self._reader.skipped.remove(self)
            self._reader.draining = True
            self._reader.changed.set()
        return event


class _Reader:
    """Loop-local subscription state. No background work without consumers."""

    def __init__(self, hub: SQLiteLiveHub) -> None:
        self.hub = hub
        self.cursors: dict[Connection, int] = {}
        self.skipped: set[Connection] = set()
        self.changed = asyncio.Event()
        self.draining = False
        self.task: asyncio.Task | None = None

    def start(self) -> None:
        if self.task is None:
            # The first subscriber's request context must not live as long as
            # unrelated subscribers or propagate into the shared polling task.
            self.task = asyncio.create_task(self.run(), name="plume-sqlite-live", context=Context())

    def close(self) -> None:
        for conn in tuple(self.cursors):
            conn.close()

    def stop(self) -> None:
        if self.task is not None and self.task is not asyncio.current_task():
            self.task.cancel()

    async def run(self) -> None:
        try:
            loop = asyncio.get_running_loop()
            interval = self.hub.poll_interval
            earliest = 0.0
            spacing = 0.0
            while self.cursors:
                # Arm before the read so a commit racing the query cannot go unnoticed.
                self.changed.clear()
                self.draining = False
                with self.hub._lock:
                    self.hub._armed[loop] = self.changed
                # Slow readers drain their local batch before fetching another.
                waiting = {c: n for c, n in self.cursors.items() if not c.queued and not c._snapshots}
                self.skipped = self.cursors.keys() - waiting.keys()
                if waiting:
                    requests = [(conn.topics, since) for conn, since in waiting.items()]
                    head, history = await asyncio.to_thread(self.hub._read, requests)
                    for conn, since in waiting.items():
                        if not conn.closed and since != head:
                            conn._replay(history, since, head)
                            self.cursors[conn] = head
                    del history
                deadline = loop.time() + interval
                try:
                    await asyncio.wait_for(self.changed.wait(), interval)
                except TimeoutError:
                    spacing = 0.0
                    continue
                if self.draining:
                    continue
                # Batch adjacent commits without postponing the periodic poll.
                now = loop.time()
                target = min(deadline, max(now + _BATCH_WINDOW, earliest))
                await asyncio.sleep(max(0.0, target - now))
                spacing = min(interval, _DEFAULT_POLL, spacing + _DEFAULT_POLL / 4)
                earliest = loop.time() + spacing
        except sqlite3.Error, LiveError, json.JSONDecodeError:
            logging.getLogger("plume.live").exception("shared live reader failed; disconnecting subscribers")
        finally:
            # Database errors terminate streams so EventSource retries from the
            # browser's last committed cursor. Never fall back to local events.
            self.close()

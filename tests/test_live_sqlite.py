"""Publication order, retention and lifecycle for the shared Plume hub."""

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from plume.live import LiveError, PayloadRejected, TooManyConnections, UnknownTopic
from plume.live_sqlite import SQLiteLiveHub


def test_concurrent_publishers_and_interrupted_replay(tmp_path):
    path = tmp_path / "live.db"
    with ThreadPoolExecutor(max_workers=4) as pool:
        hubs = list(pool.map(SQLiteLiveHub, [path] * 4))
        assert len({h.generation for h in hubs}) == 1

        def write(i):
            return hubs[i % 4].publish(f"t/{i % 2}", i), i

        published = sorted(pool.map(write, range(48)))
    assert [seq for seq, _ in published] == list(range(1, 49))

    async def read():
        resumed = SQLiteLiveHub(path)
        events = []
        for hub, size in ((hubs[1], 13), (resumed, 35)):
            async with hub.connect(["t/1", "t/0"], since=len(events)) as stream:
                for _ in range(size):
                    event = await stream.get(timeout=2)
                    events.append((event.seq, event.payload))
        assert events == published
        assert resumed.generation == hubs[0].generation
        assert resumed.seq == 48

    asyncio.run(read())


def test_validation_and_storage_settings(tmp_path):
    path = tmp_path / "live.db"
    hub = SQLiteLiveHub(path, max_payload_bytes=20)
    hub.declare("a/{id}", lambda p: [] if isinstance(p, list) else ["expected list"])
    with pytest.raises(UnknownTopic):
        hub.publish("b/1", [])
    with pytest.raises(PayloadRejected):
        hub.publish("a/1", {})
    with pytest.raises(PayloadRejected):
        hub.publish("a/1", ["x" * 20])
    with pytest.raises(ValueError, match="agree"):
        SQLiteLiveHub(path)
    assert hub.seq == 0
    with pytest.raises(ValueError):
        SQLiteLiveHub(":memory:")
    with pytest.raises(ValueError):
        SQLiteLiveHub(path, poll_interval=0)


def test_fanout_isolation_and_close(tmp_path):
    path = tmp_path / "live.db"
    hub = SQLiteLiveHub(path, max_connections=3, poll_interval=0.01)
    writer = SQLiteLiveHub(path)

    async def run():
        async with hub.connect(["a"]) as first, hub.connect(["a"]) as second, hub.connect(["b"]) as third:
            with pytest.raises(TooManyConnections):
                hub.connect(["c"])
            await writer.publish_async("a", ["one"])
            assert (await first.get(timeout=1)).payload == ["one"]
            assert (await second.get(timeout=1)).payload == ["one"]
            assert await third.get(timeout=0.05) is None
            first.close()
            await writer.publish_async("a", ["two"])
            assert (await second.get(timeout=1)).payload == ["two"]
            hub.close_all()
            assert await third.get(timeout=1) is None
        await asyncio.sleep(0)
        assert hub.connection_count == 0
        assert not any(task.get_name() == "plume-sqlite-live" for task in asyncio.all_tasks())

    asyncio.run(run())


def test_gaps_and_slow_readers_reset_before_new_events(tmp_path):
    path = tmp_path / "live.db"
    writer = SQLiteLiveHub(path, replay=2, max_topics=2)
    hub = SQLiteLiveHub(path, replay=2, max_topics=2, queue_size=1, poll_interval=0.01)
    for name in ["old", "a", "b", "b", "b"]:
        writer.publish(name, writer.seq + 1)
    assert hub.topic_count == 2

    async def run():
        async with hub.connect(["old"], since=0) as forgotten:
            event = await forgotten.get(timeout=1)
            assert event.kind == "reset" and event.payload == []
        async with hub.connect(["b", "a"], since=0) as stream:
            a = await stream.get(timeout=1)
            assert (a.topic, a.payload, a.checkpoint) == ("a", [2], False)
            await writer.publish_async("a", 6)
            b = await stream.get(timeout=1)
            assert (b.topic, b.payload, b.checkpoint) == ("b", [4, 5], True)
            assert (await stream.get(timeout=1)).payload == 6
        async with hub.connect(["b", "a"], since=4) as slow:
            assert (await slow.get(timeout=1)).kind == "reset"
            assert slow.overflows == 1
            assert slow.queued <= 1

    asyncio.run(run())


def test_shared_reader_handles_mixed_cursors(tmp_path):
    hub = SQLiteLiveHub(tmp_path / "live.db")
    hub.publish("a", "current")

    async def run():
        async with hub.connect(["a"], since=1) as current, hub.connect(["a"], since=100) as stale:
            event = await stale.get(timeout=1)
            assert event.kind == "reset" and event.payload == ["current"]
            await hub.publish_async("a", "next")
            for stream in (current, stale):
                assert (await stream.get(timeout=1)).payload == "next"

    asyncio.run(run())


def test_replaced_file_never_accepts_an_old_writer(tmp_path):
    path = tmp_path / "live.db"
    old = SQLiteLiveHub(path)
    new = SQLiteLiveHub(tmp_path / "new.db")
    new.path.replace(path)
    with pytest.raises(LiveError, match="replaced"):
        old.publish("a", 1)
    assert SQLiteLiveHub(path).seq == 0


def test_reader_failure_closes_stream_and_does_not_switch_databases(tmp_path, caplog):
    path = tmp_path / "live.db"
    old = SQLiteLiveHub(path, poll_interval=0.01)
    new = SQLiteLiveHub(tmp_path / "fresh.db")
    new.publish("a", "different app")

    async def run():
        async with old.connect(["a"]) as stream:
            new.path.replace(path)
            assert await stream.get(timeout=1) is None
            assert stream.closed
        assert old.connection_count == 0
        assert "shared live reader failed" in caplog.text

    asyncio.run(run())



def test_local_commit_during_read_wakes_every_worker_loop(tmp_path):
    # Force the first snapshot to finish just before a commit. A lost wake would
    # leave both readers waiting for the 30 second fallback.
    hub = SQLiteLiveHub(tmp_path / "live.db", poll_interval=30)
    snapshot = threading.Barrier(3, timeout=5)
    release = threading.Event()
    read = hub._read

    def delayed(requests):
        result = read(requests)
        if result[0] == 0:
            snapshot.wait()
            assert release.wait(5)
        return result

    hub._read = delayed

    async def consume():
        async with hub.connect(["a"], since=0) as stream:
            event = await stream.get(timeout=2)
            assert (event.seq, event.payload) == (2, "visible")

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(asyncio.run, consume()) for _ in range(2)]
        try:
            snapshot.wait()
            hub.publish("other", "unrelated")
            hub.publish("a", "visible")
        finally:
            release.set()
        for future in futures:
            future.result(timeout=5)
    assert not hub._armed and not hub._readers


def test_slow_subscriber_catches_up_after_a_skipped_read(tmp_path):
    hub = SQLiteLiveHub(tmp_path / "live.db", poll_interval=30)

    async def run():
        async with hub.connect(["a"]) as fast, hub.connect(["a"]) as slow:
            await hub.publish_async("a", "first")
            assert (await fast.get(timeout=2)).payload == "first"
            await hub.publish_async("a", "next")
            assert (await fast.get(timeout=2)).payload == "next"
            assert (await slow.get(timeout=2)).payload == "first"
            assert (await slow.get(timeout=2)).payload == "next"
        assert not hub._armed

    asyncio.run(run())

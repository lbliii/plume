"""Live data subscriptions: the @live block, the hub's bounds, and rendering one block per event."""

import asyncio
from pathlib import Path

import pytest

from plume import analyze
from plume.live import (
    LiveError,
    LiveHub,
    PayloadRejected,
    TooManyConnections,
    UnknownTopic,
    matches,
    resolve_topic,
    topic_problem,
)
from plume.page import Page
from plume.routes import RouteTree

APP = Path(__file__).resolve().parent.parent / "examples" / "live" / "runs"

PAGE = """@plume 1
title = "Run"

@data
[types.Run]
status = "str"

[run_id]
type = "str"
input = true

[run]
type = "Run"
value = {status = "queued"}

[lines]
type = "list[str]"
value = []

@layout
<p id="status">{% block status %}{{ run.status }}{% end %}</p>
<div id="log">{% block log %}{% for l in lines %}<div>{{ l }}</div>{% end %}{% end %}</div>

@live
"""


def codes(text: str) -> list[str]:
    return [d.code for d in analyze(text).report.diagnostics if d.severity == "error"]


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 10))


# --- the @live block ------------------------------------------------------

GOOD = PAGE + """[status_feed]
topic = "runs/{run_id}/status"
block = "status"
element = "status"
data = "run"

[log_feed]
topic = "runs/{run_id}/log"
block = "log"
element = "log"
data = "lines"
mode = "append"
"""


def test_good_live_block_parses():
    result = analyze(GOOD)
    assert result.report.ok, [d.format() for d in result.report.diagnostics]
    live = result.document.live
    assert [s.name for s in live] == ["status_feed", "log_feed"]
    assert live[1].keep == 500  # append defaults to a bounded keep
    assert live[0].keep is None


@pytest.mark.parametrize(
    "entry, code",
    [
        ('x = 1', "BNG-601"),
        ('[a]\ntopic = "t"\nblock = "status"\nelement = "status"\ndata = "run"\ncolour = "red"', "BNG-602"),
        ('[a]\ntopic = "t"\nblock = "status"', "BNG-603"),
        ('[a]\ntopic = "t"\nblock = "status"\nelement = "status"\ndata = "run"\nmode = "prepend"', "BNG-604"),
        ('[a]\ntopic = "t"\nblock = "log"\nelement = "log"\ndata = "lines"\nmode = "append"\nkeep = 0', "BNG-605"),
        ('[a]\ntopic = "t"\nblock = "log"\nelement = "log"\ndata = "lines"\nmode = "append"\nkeep = 99999', "BNG-605"),
        ('[a]\ntopic = "t"\nblock = "status"\nelement = "status"\ndata = "run"\nkeep = 5', "BNG-605"),
        ('[Bad]\ntopic = "t"\nblock = "status"\nelement = "status"\ndata = "run"', "BNG-606"),
        ('[a]\ntopic = "/runs/x"\nblock = "status"\nelement = "status"\ndata = "run"', "BNG-607"),
        ('[a]\ntopic = "Runs/x"\nblock = "status"\nelement = "status"\ndata = "run"', "BNG-607"),
        ('[a]\ntopic = "runs/{nope}"\nblock = "status"\nelement = "status"\ndata = "run"', "BNG-608"),
        ('[a]\ntopic = "runs/{lines}"\nblock = "status"\nelement = "status"\ndata = "run"', "BNG-608"),
        ('[a]\ntopic = "t"\nblock = "stats"\nelement = "status"\ndata = "run"', "BNG-609"),
        ('[a]\ntopic = "t"\nblock = "status"\nelement = "nowhere"\ndata = "run"', "BNG-610"),
        ('[a]\ntopic = "t"\nblock = "status"\nelement = "status"\ndata = "runz"', "BNG-611"),
        ('[a]\ntopic = "t"\nblock = "status"\nelement = "status"\ndata = "run"\nmode = "append"', "BNG-612"),
        ('[a]\ntopic = "t"\nblock = "status"\nelement = "status"\ndata = "run"\n[b]\ntopic = "u"\nblock = "status"\nelement = "status"\ndata = "run"', "BNG-613"),
    ],
)
def test_live_errors(entry, code):
    assert code in codes(PAGE + entry + "\n")


def test_live_must_come_last():
    text = GOOD.replace("@layout", "@live\n[x]\n\n@layout", 1)
    assert "BNG-104" in codes(text) or "BNG-108" in codes(text)


def test_render_live_uses_payload_and_escapes():
    page = Page.from_string(GOOD)
    assert page.live_topics({"run_id": "42"}) == {"status_feed": "runs/42/status", "log_feed": "runs/42/log"}
    assert page.render_live("status_feed", {"status": "running"}, {"run_id": "42"}) == "running"
    assert page.render_live("log_feed", ["<b>x</b>"], {"run_id": "42"}) == "<div>&lt;b&gt;x&lt;/b&gt;</div>"
    assert page.live_check("status_feed")({"status": 3})
    assert page.live_check("status_feed")({"status": "ok"}) == []


def test_route_tree_topics_only_use_route_params(tmp_path):
    (tmp_path / "page.plume").write_text(GOOD.replace("[run_id]\ntype = \"str\"\ninput = true", "[run_id]\ntype = \"str\"\ninput = true\ndefault = \"x\""))
    tree = RouteTree.load(tmp_path)
    assert "BNG-614" in [i.code for i in tree.issues]


def test_sample_app_checks_clean():
    tree = RouteTree.load(APP)
    assert tree.ok, [i.format() for i in tree.issues]
    assert tree.check() == [] or all(i.severity != "error" for i in tree.check())
    assert [p.topic for p in tree.live_plan("/runs/r1")] == ["runs/r1/status", "runs/r1/log"]
    assert [p.topic for p in tree.live_plan("/t/acme")] == ["tenants/acme/feed"]
    assert tree.live_plan("/") == []


# --- topics -----------------------------------------------------------------


def test_topics():
    assert topic_problem("runs/{run_id}/log") is None
    assert topic_problem("runs//log")
    assert matches("runs/{id}/log", "runs/42/log")
    assert not matches("runs/{id}/log", "runs/42/status")
    assert not matches("runs/{id}/log", "runs/42/x/log")
    assert resolve_topic("t/{tenant}/feed", {"tenant": "acme"}) == "t/acme/feed"
    for bad in ("../x", "a/b", "", "a b", True, None, 1.5):
        with pytest.raises(LiveError):
            resolve_topic("t/{tenant}", {"tenant": bad})


# --- the hub ------------------------------------------------------------------


def test_publish_reaches_subscribers_only():
    async def go():
        hub = LiveHub()
        a = hub.connect(["t/a"])
        b = hub.connect(["t/b"])
        hub.publish("t/a", {"x": 1})
        ev = await a.get(timeout=1)
        assert (ev.topic, ev.payload) == ("t/a", {"x": 1})
        assert await b.get(timeout=0.05) is None
        a.close()
        b.close()
        assert hub.connection_count == 0

    run(go())


def test_payload_is_copied_and_checked():
    async def go():
        hub = LiveHub(max_payload_bytes=100)
        hub.declare("t/{id}", lambda p: [] if isinstance(p, dict) else ["must be an object"])
        conn = hub.connect(["t/1"])
        payload = {"x": [1]}
        hub.publish("t/1", payload)
        payload["x"].append(2)
        assert (await conn.get(timeout=1)).payload == {"x": [1]}
        with pytest.raises(PayloadRejected):
            hub.publish("t/1", [1])
        with pytest.raises(PayloadRejected):
            hub.publish("t/1", {"x": "y" * 200})
        with pytest.raises(PayloadRejected):
            hub.publish("t/1", {"x": object()})
        with pytest.raises(UnknownTopic):
            hub.publish("other/1", {})
        with pytest.raises(UnknownTopic):
            hub.publish("t/../x", {})
        conn.close()

    run(go())


def test_slow_consumer_is_bounded_and_resyncs():
    async def go():
        hub = LiveHub(queue_size=4, replay=3)
        conn = hub.connect(["t/a"])
        for i in range(1000):
            hub.publish("t/a", i)
            assert conn.queued <= 4
        assert conn.overflows >= 1
        ev = await conn.get(timeout=1)
        assert ev.kind == "reset" and ev.payload == [997, 998, 999]
        assert await conn.get(timeout=0.05) is None
        conn.close()

    run(go())


def test_reconnect_replays_or_resets():
    async def go():
        hub = LiveHub(replay=3)
        for i in range(2):
            hub.publish("t/a", i)
        since = hub.seq
        hub.publish("t/a", 2)
        hub.publish("t/a", 3)
        conn = hub.connect(["t/a"], since=since)
        assert [(await conn.get(timeout=1)).payload for _ in range(2)] == [2, 3]
        conn.close()
        for i in range(4, 10):
            hub.publish("t/a", i)
        old = hub.connect(["t/a"], since=since)
        ev = await old.get(timeout=1)
        assert ev.kind == "reset" and ev.payload == [7, 8, 9]
        old.close()

    run(go())


def test_connection_cap():
    hub = LiveHub(max_connections=2)
    a, b = hub.connect(["t"]), hub.connect(["t"])
    with pytest.raises(TooManyConnections):
        hub.connect(["t"])
    a.close()
    c = hub.connect(["t"])
    b.close()
    c.close()
    assert hub.connection_count == 0


def test_topics_are_bounded_and_forgotten_topics_reset():
    async def go():
        hub = LiveHub(max_topics=10, replay=2)
        since = hub.seq
        for i in range(500):
            hub.publish(f"t/{i}", i)
        assert hub.topic_count <= 10
        conn = hub.connect(["t/0"], since=since)
        ev = await conn.get(timeout=1)
        assert ev.kind == "reset" and ev.payload == []  # nothing left: the browser refetches the region
        conn.close()

    run(go())


def test_close_wakes_a_waiting_reader():
    async def go():
        hub = LiveHub()
        conn = hub.connect(["t"])
        task = asyncio.create_task(conn.get(timeout=5))
        await asyncio.sleep(0.01)
        conn.close()
        assert await task is None

    run(go())


def test_every_interrupted_replay_resumes_in_publish_order():
    async def go():
        hub = LiveHub()
        topics = ("t/status", "t/log", "t/log")
        for topic in ("log", "private", "status", "log", "status"):
            hub.publish(f"t/{topic}", topic)
        expected = [1, 3, 4, 5]
        for cut in range(len(expected) + 1):
            async with hub.connect(topics, since=0) as first:
                received = [(await first.get(timeout=1)).seq for _ in range(cut)]
            async with hub.connect(topics, since=received[-1] if received else 0) as second:
                received.extend([(await second.get(timeout=1)).seq for _ in expected[cut:]])
                assert second.queued == 0
            assert received == expected
        assert hub.connection_count == 0

    run(go())


def test_overflow_snapshots_commit_only_after_the_last_topic():
    async def go():
        hub = LiveHub(queue_size=1, replay=2)
        async with hub.connect(["t/a", "t/b", "t/c"]) as conn:
            for name in ("b", "a", "c", "b"):
                hub.publish("t/" + name, hub.seq)
            first = await conn.get(timeout=1)
            assert conn.queued <= 1
            hub.publish("t/b", 4)
            rest = [await conn.get(timeout=1) for _ in range(3)]
            assert [event.checkpoint for event in [first, *rest]] == [False, False, True, True]
            assert [event.seq for event in [first, *rest]] == [2, 3, 4, 5]
            assert rest[-1].payload == 4

    run(go())


def test_full_topic_table_preserves_subscribers_and_releases_capacity():
    async def go():
        hub = LiveHub(max_topics=1)
        async with hub.connect(["a"]) as first:
            with pytest.raises(TooManyConnections):
                hub.connect(["b"])
            hub.publish("b", 1)
            hub.publish("a", 2)
            assert (await first.get(timeout=1)).payload == 2
            assert hub.topic_count == hub.connection_count == 1
        async with hub.connect(["b"], since=0) as second:
            assert (await second.get(timeout=1)).kind == "reset"
            hub.publish("b", 3)
            assert (await second.get(timeout=1)).payload == 3

    run(go())


def test_async_handler_can_use_in_memory_hub():
    async def go():
        hub = LiveHub()
        async with hub.connect(["a"]) as stream:
            seq = await hub.publish_async("a", "posted")
            assert (await stream.get(timeout=1)).seq == seq == await hub.current_seq()

    run(go())

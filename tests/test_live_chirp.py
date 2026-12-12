"""Live data through Chirp: the manifest in each render, the runtime script, and the SSE stream on the page's URL."""

import asyncio
import json
from pathlib import Path

import pytest

pytest.importorskip("chirp")
pytest.importorskip("itsdangerous")

from chirp.testing import TestClient  # noqa: E402

from plume.chirp_plugin import route_app  # noqa: E402
from plume.live import LiveHub  # noqa: E402

APP = Path(__file__).resolve().parent.parent / "examples" / "live" / "runs"
SWAP = {"HX-Request": "true", "HX-Boosted": "true", "HX-Target": "plume-slot-0"}


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 20))


def manifest(html: str) -> dict:
    start = html.index("data-plume-live>") + len("data-plume-live>")
    return json.loads(html[start : html.index("</script>", start)])


def plume_events(result) -> list[dict]:
    return [json.loads(e.data) for e in result.events if e.event == "plume"]


async def stream_while(client, path, publish, *, max_events, headers=None, delay=0.05):
    task = asyncio.create_task(client.sse(path, max_events=max_events, headers=headers, timeout=3))
    await asyncio.sleep(delay)
    publish()
    return await task


def test_full_page_has_manifest_and_script():
    hub = LiveHub()
    app = route_app(APP, live=hub)

    async def go():
        async with TestClient(app) as client:
            hub.publish("runs/r1/status", {"id": "r1", "status": "running"})
            r = await client.get("/runs/r1")
            assert r.status == 200
            m = manifest(r.text)
            assert m["url"] == "/runs/r1" and m["since"] == hub.seq
            assert m["subs"] == {
                "status_feed": {"el": "run-status", "mode": "replace", "keep": None},
                "terminal_feed": {"el": "terminal", "mode": "append", "keep": 200},
            }
            assert '<script src="/_plume/live.js" defer></script>' in r.text
            js = await client.get("/_plume/live.js")
            assert js.status == 200 and "PlumeLive" in js.text
            home = await client.get("/")
            assert manifest(home.text)["subs"] == {}  # tells the runtime to close any open stream

    run(go())


def test_partial_swap_carries_a_fresh_manifest():
    app = route_app(APP, live=LiveHub())

    async def go():
        async with TestClient(app) as client:
            r = await client.get("/t/acme", headers={**SWAP, "HX-Current-URL": "http://test/"})
            assert r.status == 200
            assert manifest(r.text)["subs"]["tenant_feed"]["el"] == "feed"
            assert "/_plume/live.js" not in r.text

    run(go())


def test_stream_renders_blocks_for_this_url():
    hub = LiveHub()
    app = route_app(APP, live=hub)

    async def go():
        async with TestClient(app) as client:
            def publish():
                hub.publish("runs/r1/status", {"id": "r1", "status": "running"})
                hub.publish("runs/r2/status", {"id": "r2", "status": "failed"})  # another run: not on this page
                hub.publish("runs/r1/log", [{"n": 1, "text": "<boot>"}, {"n": 2, "text": "ok"}])

            result = await stream_while(client, "/runs/r1?plume-live=1", publish, max_events=3)
            assert result.status == 200
            events = plume_events(result)
            assert events[0] == {"m": "hello"}
            assert events[1] == {"m": "replace", "s": "status_feed", "html": '<span class="status status-running">running</span>'}
            assert events[2]["m"] == "append" and events[2]["s"] == "terminal_feed"
            assert "&lt;boot&gt;" in events[2]["html"] and "failed" not in json.dumps(events)
            assert [e.id for e in result.events if e.event == "plume"][1:] == ["1", "3"]
        assert hub.connection_count == 0  # the stream closed its connection

    run(go())


def test_tenants_never_see_each_other():
    hub = LiveHub()
    app = route_app(APP, live=hub)

    async def go():
        async with TestClient(app) as client:
            def publish():
                hub.publish("tenants/beta/feed", [{"text": "beta secret"}])
                hub.publish("tenants/acme/feed", [{"text": "acme news"}])

            result = await stream_while(client, "/t/acme?plume-live=1", publish, max_events=2)
            text = json.dumps(plume_events(result))
            assert "acme news" in text and "beta secret" not in text

    run(go())


def test_authorize_hook_gates_the_stream():
    hub = LiveHub()
    seen = []

    def authorize(request, topics):
        seen.append(topics)
        return "acme" in topics[0]

    app = route_app(APP, live=hub, live_authorize=authorize)

    async def go():
        async with TestClient(app) as client:
            denied = await client.sse("/t/beta?plume-live=1", max_events=1, timeout=1)
            assert denied.status == 403
            assert seen[-1] == ("tenants/beta/feed",)

    run(go())


def test_reconnect_with_last_event_id_replays_missed_events():
    hub = LiveHub()
    app = route_app(APP, live=hub)

    async def go():
        async with TestClient(app) as client:
            first = hub.publish("runs/r1/log", [{"n": 1, "text": "a"}])
            hub.publish("runs/r1/log", [{"n": 2, "text": "b"}])
            result = await client.sse("/runs/r1?plume-live=1", headers={"Last-Event-ID": str(first)}, max_events=2, timeout=2)
            events = plume_events(result)
            assert events[1]["m"] == "append" and ">b<" in events[1]["html"] and ">a<" not in events[1]["html"]

    run(go())


def test_full_hub_answers_503_and_bad_paths_404():
    hub = LiveHub(max_connections=1)
    app = route_app(APP, live=hub)

    async def go():
        async with TestClient(app) as client:
            hold = hub.connect(["x"])
            try:
                busy = await client.sse("/runs/r1?plume-live=1", max_events=1, timeout=1)
                assert busy.status == 503
            finally:
                hold.close()
            none = await client.sse("/?plume-live=1", max_events=1, timeout=1)
            assert none.status == 404
            missing = await client.sse("/runs/zzz?plume-live=1", max_events=1, timeout=1)
            assert missing.status == 404

    run(go())


def test_bad_payload_is_rejected_at_publish():
    hub = LiveHub()
    route_app(APP, live=hub)
    with pytest.raises(ValueError):
        hub.publish("runs/r1/status", {"id": "r1"})  # missing status
    with pytest.raises(ValueError):
        hub.publish("runs/r1/nope", {})  # no page subscribes


def test_without_a_hub_nothing_changes():
    app = route_app(APP)

    async def go():
        async with TestClient(app) as client:
            r = await client.get("/runs/r1")
            assert "data-plume-live" not in r.text and "live.js" not in r.text
            js = await client.get("/_plume/live.js")
            assert js.status == 404

    run(go())


def test_many_short_streams_leave_nothing_behind():
    hub = LiveHub(max_topics=8)
    app = route_app(APP, live=hub)

    async def go():
        async with TestClient(app) as client:
            for i in range(30):
                await client.sse(f"/runs/r{1 + i % 2}?plume-live=1", max_events=1, timeout=0.05)
            assert hub.connection_count == 0
            assert hub.topic_count <= 8

    run(go())


def test_disconnect_mid_replay_does_not_skip_an_earlier_topic():
    hub = LiveHub()
    app = route_app(APP, live=hub)

    async def go():
        async with TestClient(app) as client:
            hub.publish("runs/r1/log", [{"n": 1, "text": "one"}])
            hub.publish("runs/r1/status", {"id": "r1", "status": "running"})
            path = "/runs/r1?plume-live=1&since=0"
            first = await client.sse(path, max_events=2, timeout=2)
            assert plume_events(first)[1]["s"] == "terminal_feed"
            hub.publish("runs/r1/log", [{"n": 2, "text": "two"}])
            resumed = await client.sse(path, headers={"Last-Event-ID": first.events[-1].id}, max_events=3, timeout=2)
            assert [e["s"] for e in plume_events(resumed)[1:]] == ["status_feed", "terminal_feed"]
            assert [e.id for e in resumed.events[1:]] == ["2", "3"]
        assert hub.connection_count == 0

    run(go())


def test_eviction_replaces_all_missed_topics_before_committing_the_cursor():
    hub = LiveHub(replay=1)
    app = route_app(APP, live=hub)

    async def go():
        async with TestClient(app) as client:
            hub.publish("runs/r1/log", [{"n": 1, "text": "old"}])
            hub.publish("runs/r1/status", {"id": "r1", "status": "running"})
            hub.publish("runs/r1/log", [{"n": 2, "text": "fresh"}])
            result = await client.sse("/runs/r1?plume-live=1&since=0", max_events=3, timeout=2)
            assert [m["m"] for m in plume_events(result)] == ["hello", "replace", "replace"]
            assert not result.events[1].id
            assert result.events[2].id == "3"
            assert "fresh" in result.events[2].data

    run(go())


def test_stream_rechecks_authorization_before_generation_recovery():
    hub = LiveHub()

    async def authorize(request, topics):
        return request.headers.get("x-account") == "acme" and topics == ("tenants/acme/feed",)

    app = route_app(APP, live=hub, live_authorize=authorize)

    async def go():
        async with TestClient(app) as client:
            hub.publish("tenants/acme/feed", [{"text": "private"}])
            path = "/t/acme?plume-live=1&generation=previous&since=0"
            denied = await client.sse(path, max_events=1, timeout=1)
            assert denied.status == 403
            restart = await client.sse(path, headers={"x-account": "acme"}, max_events=1, timeout=1)
            assert plume_events(restart) == [{"m": "restart"}]
            assert hub.connection_count == 0

    run(go())

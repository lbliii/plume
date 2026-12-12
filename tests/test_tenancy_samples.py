"""Tenancy, media and dynamic sample apps, plus the cross-tenant leak checks from tests/leak_harness.py."""

import asyncio
import re
import sys
from pathlib import Path

import pytest

from plume.routes import RouteTree

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
APPS = ["tenancy/community", "tenancy/alpha", "tenancy/beta", "media/video", "media/stream", "dynamic"]
HREF = re.compile(r'href="(/[^"#?]*)')
sys.path.insert(0, str(Path(__file__).resolve().parent))


@pytest.mark.parametrize("name", APPS)
def test_app_checks_clean_with_unique_routes(name):
    tree = RouteTree.load(EXAMPLES / name)
    assert [i.format() for i in tree.check()] == []
    assert len({r.pattern for r in tree.routes}) == len(tree.routes)
    urls, _ = tree.urls()
    assert urls and len(urls) == len(set(urls))


@pytest.mark.parametrize("name", APPS)
def test_every_url_serves_and_every_link_answers(name):
    pytest.importorskip("chirp")
    pytest.importorskip("itsdangerous")
    from chirp.testing import TestClient

    from plume.chirp_plugin import route_app

    app = route_app(EXAMPLES / name)
    urls, _ = RouteTree.load(EXAMPLES / name).urls()

    async def run():
        failures, links = [], set()
        async with TestClient(app) as client:
            for url in urls:
                page = await client.get(url)
                if page.status != 200:
                    failures.append((url, page.status))
                links.update(HREF.findall(page.text))
            for href in sorted(links):
                answer = await client.get(href)
                if answer.status != 200:
                    failures.append(("link " + href, answer.status))
        return failures

    assert asyncio.run(run()) == []


def test_each_tenant_thread_shows_only_its_own_data():
    tree = RouteTree.load(EXAMPLES / "tenancy/community")
    for forum in ["lampwork", "synths", "darkroom", "staff"]:
        html = tree.render(f"/f/{forum}/t/welcome")
        found = set(re.findall(r"TENANT-[A-Z]+-SECRET", html))
        assert found == {f"TENANT-{forum.upper()}-SECRET"}


def test_shared_trees_match_isolated_renders_interleaved_and_threaded():
    import leak_harness

    _, _, local = leak_harness.run_local()
    assert local["interleaved_mismatches"] == [] and local["threaded_mismatches"] == []


def test_three_trees_in_one_chirp_app_never_mix():
    pytest.importorskip("chirp")
    pytest.importorskip("itsdangerous")
    import leak_harness

    _, base, _ = leak_harness.run_local()
    result = leak_harness.run_chirp(base)
    assert result.get("mismatch_count") == 0, result


def test_swap_between_tenants_resends_the_tenant_layout():
    pytest.importorskip("chirp")
    pytest.importorskip("itsdangerous")
    import leak_harness

    cases = leak_harness.cross_swaps()
    assert cases and all(c["status"] == 200 and not c["chrome_left_from_previous_tenant"] for c in cases)


def test_tenant_harness_fails_on_incomplete_execution():
    import leak_harness

    ok = {
        "local": {"interleaved_mismatches": [], "threaded_mismatches": []},
        "chirp_in_process": {"mismatch_count": 0},
        "cross_tenant_swaps": [{"status": 200, "chrome_left_from_previous_tenant": []}],
    }
    assert not leak_harness.failed(ok)
    assert leak_harness.failed(dict(ok, chirp_in_process={"mount_error": "missing app"}))
    assert leak_harness.failed(dict(ok, server={"errors": 1, "mismatch_count": 0}))
    assert leak_harness.failed(dict(ok, cross_tenant_swaps=[{"status": 503}]))

"""The social and gap sample apps: each checks clean, lists unique routes, builds, and serves through Chirp."""

import asyncio
import re
from pathlib import Path

import pytest

from plume.routes import RouteTree

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
APPS = ["social/dash", "social/feed", "social/grid", "social/sub", "social/forum", "gaps/mail", "gaps/calendar", "gaps/wiki"]
HREF = re.compile(r'href="(/[^"#?]*)')


@pytest.mark.parametrize("name", APPS)
def test_app_checks_clean_with_unique_routes(name):
    tree = RouteTree.load(EXAMPLES / name)
    issues = tree.check()
    assert [i.format() for i in issues] == []
    assert len({r.pattern for r in tree.routes}) == len(tree.routes)
    urls, _ = tree.urls()
    assert len(urls) == len(set(urls)) and urls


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
            missing = await client.get("/no-such-route")
            failures += [] if missing.status == 404 else [("/no-such-route", missing.status)]
        return failures

    assert asyncio.run(run()) == []

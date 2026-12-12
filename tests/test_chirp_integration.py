"""Runs only where Chirp is installed. Proves a Bangle route is an ordinary Chirp route."""

import asyncio

import pytest

pytest.importorskip("chirp")
pytest.importorskip("itsdangerous")

from chirp import App, AppConfig, Template  # noqa: E402
from chirp.testing import TestClient  # noqa: E402

from bangle.chirp_plugin import BanglePlugin  # noqa: E402


def make_app(examples, tmp_path):
    app = App(AppConfig(template_dir=str(tmp_path)))
    app.mount("/", BanglePlugin(examples))

    @app.route("/subscribe", methods=["POST"])
    async def subscribe():
        return Template("signup.bangle.html", message="Thanks!")

    return app


def test_pages_are_served_through_plain_chirp_routes(examples, tmp_path):
    async def run():
        async with TestClient(make_app(examples, tmp_path)) as client:
            tasks = await client.get("/tasks")
            home = await client.get("/")
            signup = await client.get("/signup")
        return tasks, home, signup

    tasks, home, signup = asyncio.run(run())
    assert tasks.status == 200 and "3 open of 4" in tasks.text and "<!doctype html>" in tasks.text.lower()
    assert home.status == 200 and "Studio notes" in home.text
    assert signup.status == 200 and 'id="status"' in signup.text

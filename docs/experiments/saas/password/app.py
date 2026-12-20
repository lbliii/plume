"""A localhost demonstration. No fixture, scanner or upstream process at runtime."""

import asyncio
from pathlib import Path
from secrets import compare_digest, token_urlsafe
import sqlite3
from urllib.parse import parse_qsl

from chirp import App, AppConfig, Request, Response
from plume import Page

from .contract import load
from .store import LIFETIME, Store

HERE = Path(__file__).resolve().parent
SESSION = "plume_demo"
LOGIN = "plume_start"
MESSAGES = {
    "invalid": "Check each field and its length.",
    "wrong-password": "The current password is incorrect.",
    "reuse": "Choose a password different from your current one.",
    "mismatch": "The two new passwords don’t match.",
    "stale": "Your session changed. Sign in before trying again.",
    "forbidden": "The form expired. Open a fresh form and try again.",
    "unavailable": "The update could not be saved. Please try again.",
    "unauthenticated": "Sign in to manage your password.",
}


async def submitted(request, expected):
    if (
        not expected
        or (request.content_type or "").split(";")[0]
        != "application/x-www-form-urlencoded"
    ):
        return None
    try:
        pairs = parse_qsl(
            (await request.body()).decode("ascii"),
            keep_blank_values=True,
            strict_parsing=True,
            errors="strict",
            max_num_fields=4,
        )
    except ValueError:
        return None
    fields = dict(pairs)
    if len(fields) != len(pairs) or not compare_digest(
        fields.pop("csrf", "").encode(), expected.encode()
    ):
        return None
    return fields


def create(store: Store, snapshot: Path):
    contract = load(snapshot)
    page = Page.load(HERE / "security.plume")
    controls = [f.control() for f in contract.fields]
    login_controls = [c for c in controls if c["name"] == "currentPassword"]
    app = App(
        AppConfig(
            host="127.0.0.1",
            allowed_hosts=("127.0.0.1", "localhost"),
            template_dir=str(HERE),
            max_request_body_size=8192,
            debug=False,
            rate_limit_enabled=True,
            rate_limit_requests_per_second=3,
            rate_limit_burst=20,
        )
    )
    slots = asyncio.Semaphore(2)

    def render(mode, result, status, csrf=""):
        html = page.render_document(
            dict(
                controls=login_controls if mode == "login" else controls,
                csrf=csrf,
                mode=mode,
                message=MESSAGES.get(result, ""),
            )
        )
        return Response(
            html,
            status=status,
            headers=(
                ("Cache-Control", "no-store"),
                ("Referrer-Policy", "no-referrer"),
                (
                    "Content-Security-Policy",
                    "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
                ),
                ("X-Demo-Outcome", result),
            ),
        )

    @app.route("/", methods=["GET", "POST"])
    async def sign_in(request: Request):
        # Single-user demo only. A host would provide its own session issuer.
        if request.method == "GET":
            csrf = token_urlsafe(32)
            return render("login", "login", 200, csrf).with_cookie(
                LOGIN, csrf, samesite="strict", max_age=300
            )
        fields = await submitted(request, request.cookies.get(LOGIN))
        if fields is None or set(fields) != {"currentPassword"}:
            return render("restart", "forbidden", 403)
        async with slots:
            token = await asyncio.to_thread(store.login, 1, fields["currentPassword"])
        if not token:
            return render("restart", "wrong-password", 401)
        return (
            Response(status=303)
            .with_header("Location", contract.path)
            .with_header("Cache-Control", "no-store")
            .without_cookie(LOGIN)
            .with_cookie(SESSION, token, samesite="strict", max_age=LIFETIME)
        )

    @app.route(contract.path, methods=["GET", "POST"])
    async def security(request: Request):
        try:
            viewer = await asyncio.to_thread(store.viewer, request.cookies.get(SESSION))
            if viewer is None:
                return render("restart", "unauthenticated", 401)
            if request.method == "GET":
                return render("change", "ready", 200, viewer.csrf)
            fields = await submitted(request, viewer.csrf)
            if fields is None:
                return render("restart", "forbidden", 403)
            async with slots:
                result = await asyncio.to_thread(store.change, contract, viewer, fields)
        except sqlite3.Error:
            return render("restart", "unavailable", 503)
        if result == "updated":
            return render("done", result, 200).without_cookie(SESSION)
        if result == "stale":
            return render("restart", result, 409).without_cookie(SESSION)
        return render("change", result, 422, viewer.csrf)

    return app

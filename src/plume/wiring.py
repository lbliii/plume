"""Desktop wiring glue: keyboard shortcuts, listbox keys and flush-on-close.

See docs/design/desktop-interactive-wiring.md. The browser half is plume/runtime/wiring.js.
Everything else a desktop surface needs (posting, live updates, kept state, islands,
regions) comes from the sibling gaps; this module only adds what none of them covers.

    from plume import wiring
    wiring.register(app)                          # serves /_plume/wiring.js
    wiring.flush_route(app, "/_flush/draft", save) # save(form: dict[str, str], page: str) -> None
"""

import hashlib
import html
import inspect
from collections.abc import Callable
from importlib.resources import files
from typing import Any
from urllib.parse import parse_qsl, urlsplit

try:  # chirp reads the handler's annotation at registration time
    from chirp import Request
except ImportError:  # pragma: no cover - chirp is optional for the pure helpers
    Request = Any  # type: ignore[misc,assignment]

WIRING_PATH = "/_plume/wiring.js"
MAX_FLUSH_BYTES = 64 * 1024  # same bound as one @keep entry
_RESERVED = ("_plume_flush", "_plume_page")


def runtime_source() -> str:
    return files("plume").joinpath("runtime/wiring.js").read_text(encoding="utf-8")


def runtime_version() -> str:
    return hashlib.sha256(runtime_source().encode()).hexdigest()[:12]


def script_tag(prefix: str = "/", nonce: str | None = None) -> str:
    base = prefix.rstrip("/")
    n = f' nonce="{html.escape(nonce)}"' if nonce else ""
    return f'<script src="{html.escape(base + WIRING_PATH)}?v={runtime_version()}" defer{n}></script>'


def register(app: Any, prefix: str = "/") -> None:
    """Serve the wiring runtime at <prefix>/_plume/wiring.js with an immutable cache header."""
    from chirp import Response

    source = runtime_source()

    async def runtime() -> Any:
        return Response(source, content_type="text/javascript; charset=utf-8").with_header("Cache-Control", "public, max-age=31536000, immutable")

    app.route(prefix.rstrip("/") + WIRING_PATH, name="plume.wiring")(runtime)


def same_origin(headers: Any) -> bool:
    """The forms gate: refuse cross-site and same-site fetches and foreign Origins."""
    get = (lambda k: headers.get(k)) if hasattr(headers, "get") else (lambda k: dict(headers).get(k))
    site = (get("sec-fetch-site") or "").lower()
    if site in ("cross-site", "same-site"):
        return False
    origin = get("origin")
    if origin and origin != "null":
        host = get("host") or ""
        if urlsplit(origin).netloc != host:
            return False
    return True


def parse_flush(body: bytes) -> tuple[dict[str, str], str, str] | None:
    """(fields, page, reason) from a beacon body, or None when it is too big or not form data."""
    if len(body) > MAX_FLUSH_BYTES:
        return None
    try:
        pairs = parse_qsl(body.decode("utf-8"), keep_blank_values=True, strict_parsing=False)
    except UnicodeDecodeError:
        return None
    form = {k: v for k, v in pairs}
    page = form.get("_plume_page", "")
    reason = form.get("_plume_flush", "")
    if not page.startswith("/") or page.startswith("//") or reason not in ("close", "hidden", "manual"):
        return None
    return {k: v for k, v in form.items() if k not in _RESERVED}, page, reason


def flush_route(app: Any, path: str, save: Callable[[dict[str, str], str], Any]) -> None:
    """A POST route for wiring.js beacons. save(form, page) may be sync or async.

    Answers 204 on success, 403 cross-site, 400 malformed or oversized, 500 when save raises
    (the beacon is fire-and-forget, so the answer is for logs and tests only).
    """
    from chirp import Request, Response

    if not path.startswith("/") or path.startswith("//"):
        raise ValueError("flush path must be a same-site path")

    async def handler(request: Request) -> Any:
        if not same_origin(request.headers):
            return Response("cross-site flush refused", status=403)
        parsed = parse_flush(await request.body())
        if parsed is None:
            return Response("bad flush", status=400)
        form, page, _ = parsed
        try:
            out = save(form, page)
            if inspect.isawaitable(out):
                await out
        except Exception:
            return Response("flush failed", status=500)
        return Response("", status=204)

    app.route(path, methods=["POST"], name="plume.flush" + path.replace("/", "."))(handler)

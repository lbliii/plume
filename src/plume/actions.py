"""Server side of post interactions: register handlers by path, get back a fragment or a page.

    actions = Actions()

    @actions.post("/chat/c/{thread}/send")
    def send(form, ctx):
        if not form.get("text"):
            return Invalid(error="Write something first")
        return Render(sent=form["text"])

Hosts (plume.chirp_plugin) call the handler and turn the result into a response:
the replaced block for the runtime, the whole page with no JavaScript.
See docs/design/form-submissions.md.
"""

import inspect
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from plume.enhance import PLACEHOLDER


class Render:
    """Re-render the declaring file with these inputs; the runtime gets the replaced block."""

    status = 200

    def __init__(self, **inputs: object) -> None:
        self.inputs = inputs

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.inputs!r})"


class Invalid(Render):
    """Like Render, with status 422: the block shows validation errors."""

    status = 422


@dataclass(frozen=True, slots=True)
class Redirect:
    url: str

    def __post_init__(self) -> None:
        if not safe_path(self.url):
            raise ValueError(f"redirects must be same-site paths starting with one /, got {self.url!r}")


type Result = Render | Redirect | None


@dataclass(frozen=True, slots=True)
class ActionContext:
    path: str  # the posted path
    params: dict[str, str]  # placeholders of the post path
    page: str | None  # the URL the form was on, when known
    interaction: str
    js: bool  # True when the runtime sent it
    form_all: dict[str, list[str]] = field(default_factory=dict)
    request: Any = None


Handler = Callable[[Mapping[str, str], ActionContext], Any]


class Actions:
    """Handlers for post interactions, keyed by the interaction's path."""

    def __init__(self) -> None:
        self._handlers: dict[str, Handler] = {}

    def post(self, path: str) -> Callable[[Handler], Handler]:
        if not safe_path(path.replace("{", "x").replace("}", "x")):
            raise ValueError(f"path {path!r} must be a site path starting with one /")
        if path in self._handlers:
            raise ValueError(f"a handler for {path} is already registered")

        def register(fn: Handler) -> Handler:
            self._handlers[path] = fn
            return fn

        return register

    def get(self, path: str) -> Handler | None:
        return self._handlers.get(path)

    def __contains__(self, path: object) -> bool:
        return path in self._handlers

    def paths(self) -> list[str]:
        return sorted(self._handlers)


def safe_path(url: str) -> bool:
    return url.startswith("/") and not url.startswith("//") and not re.search(r"[\s\\]", url)


def match_path(pattern: str, path: str) -> dict[str, str] | None:
    """/chat/c/{thread}/send against /chat/c/ana/send -> {"thread": "ana"}."""
    regex = "^" + PLACEHOLDER.sub(lambda m: f"(?P<{m.group(1)}>[^/]+)", re.escape(pattern).replace(r"\{", "{").replace(r"\}", "}")) + "$"
    m = re.match(regex, path)
    return dict(m.groupdict()) if m else None


async def call(handler: Handler, form: Mapping[str, str], ctx: ActionContext) -> Render | Redirect:
    out = handler(form, ctx)
    if inspect.isawaitable(out):
        out = await out
    if out is None:
        return Render()
    if not isinstance(out, (Render, Redirect)):
        raise TypeError(f"action handler for {ctx.path} returned {type(out).__name__}; return Render, Invalid, Redirect or None")
    return out


def cross_origin(headers: Mapping[str, str]) -> bool:
    """True when the browser says the post came from another site."""
    site = (headers.get("sec-fetch-site") or "").lower()
    if site in ("cross-site", "same-site"):
        return True
    origin = headers.get("origin")
    host = headers.get("host")
    if origin and origin != "null" and host:
        return urlsplit(origin).netloc.lower() != host.lower()
    return origin == "null"


__all__ = ["ActionContext", "Actions", "Invalid", "Redirect", "Render", "call", "cross_origin", "match_path", "safe_path"]

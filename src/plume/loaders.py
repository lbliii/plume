"""Python data loaders: the read side of a live app. Plume 0.3 preview.

A page names a loader; the app registers it in Python; the route tree calls it on
every GET render and hands the value to the template, checked against the declared type.

    # page.plume
    [run]
    type = "Run"
    load = "run"
    args = ["run"]          # inputs of this file, passed as keyword arguments

    # loaders.py at the app root
    from plume.loaders import Loaders
    loaders = Loaders()

    @loaders.get("run")
    def run(run: str, ctx):  # sync or async; ctx is optional
        return ctx.services.runs[run]

    app = route_app("myapp", loaders=loaders, services=db)

Plume never imports Python it finds in a route tree by itself. A host passes the
registry; the CLI requires --trust-loaders for offline commands to import the app root's loaders.py (the same rule as forms'
actions.py), and nothing below the root.
"""

import asyncio
import dataclasses
import importlib.util
import inspect
import re
import sys
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from plume.diagnostics import PlumeNotFound

LOADERS_FILE = "loaders.py"
NAME = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")
CTX = "ctx"


class PlumeLoaderError(RuntimeError):
    """A loader raised, or returned a value that does not fit its declared type. Hosts answer 500."""

    def __init__(self, loader: str, message: str) -> None:
        self.loader = loader
        super().__init__(f"loader {loader!r}: {message}")


@dataclass(frozen=True, slots=True)
class LoadContext:
    """What a loader may read besides its declared args.

    request is the host's request object, or None when the tree renders without one
    (plume check, plume build, tests). services is whatever the app passed in.
    """

    path: str
    params: Mapping[str, str]
    services: Any = None
    request: Any = None


@dataclass(frozen=True, slots=True)
class Loader:
    name: str
    fn: Callable[..., Any]
    takes_ctx: bool
    params: tuple[str, ...]  # keyword parameters other than ctx
    required: tuple[str, ...]  # of those, the ones with no default
    any_kwargs: bool
    is_async: bool

    def arg_problem(self, args: tuple[str, ...]) -> str | None:
        """Why this loader cannot be called with exactly these args, or None."""
        extra = [a for a in args if a not in self.params and not self.any_kwargs]
        if extra:
            return f"{_where(self.fn)} has no parameter {extra[0]!r}"
        missing = [p for p in self.required if p not in args]
        if missing:
            return f"{_where(self.fn)} needs {missing[0]!r}, which the page does not pass in args"
        return None


class Loaders:
    """A registry of named loaders and of parameter key listers."""

    def __init__(self) -> None:
        self._loaders: dict[str, Loader] = {}
        self._keys: dict[str, Callable[..., Any]] = {}

    def get(self, name: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Register fn as the loader called name. Returns fn unchanged."""

        def register(fn: Callable[..., Any]) -> Callable[..., Any]:
            self.add(name, fn)
            return fn

        return register

    def add(self, name: str, fn: Callable[..., Any]) -> Loader:
        if not isinstance(name, str) or not NAME.match(name):
            raise ValueError(f"loader name {name!r} must be lower_snake_case, optionally dotted (runs, chat.messages)")
        if name in self._loaders:
            raise ValueError(f"loader {name!r} is registered twice ({_where(self._loaders[name].fn)} and {_where(fn)})")
        loader = _describe(name, fn)
        self._loaders[name] = loader
        return loader

    def keys(self, param: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Register a function that lists every value of a route parameter, for plume check and plume build."""

        def register(fn: Callable[..., Any]) -> Callable[..., Any]:
            if param in self._keys:
                raise ValueError(f"keys for {param!r} are registered twice")
            self._keys[param] = fn
            return fn

        return register

    def __contains__(self, name: object) -> bool:
        return name in self._loaders

    def __getitem__(self, name: str) -> Loader:
        return self._loaders[name]

    @property
    def names(self) -> list[str]:
        return sorted(self._loaders)

    def has_keys(self, param: str) -> bool:
        return param in self._keys

    def list_keys(self, param: str, ctx: LoadContext) -> list[str]:
        fn = self._keys[param]
        takes_ctx = CTX in inspect.signature(fn).parameters
        out = fn(ctx) if takes_ctx else fn()
        if inspect.isawaitable(out):
            out = _run_sync(out, f"keys for {param!r}")
        return [str(v) for v in out]

    # -- calling ---------------------------------------------------------

    def call(self, name: str, args: Mapping[str, object], ctx: LoadContext) -> object:
        """Call a loader from synchronous code. An async loader runs to completion here."""
        loader = self._loaders[name]
        try:
            out = loader.fn(**_kwargs(loader, args, ctx))
            if inspect.isawaitable(out):
                out = _run_sync(out, name)
        except (PlumeNotFound, PlumeLoaderError):
            raise
        except Exception as e:  # noqa: BLE001 - a loader's failure is reported as the loader's
            raise PlumeLoaderError(name, f"raised {type(e).__name__}: {e}") from e
        return plain(out)

    async def acall(self, name: str, args: Mapping[str, object], ctx: LoadContext) -> object:
        """Call a loader from async code. A sync loader runs in a worker thread, so it never blocks the loop."""
        loader = self._loaders[name]
        try:
            if loader.is_async:
                out = await loader.fn(**_kwargs(loader, args, ctx))
            else:
                out = await asyncio.to_thread(loader.fn, **_kwargs(loader, args, ctx))
                if inspect.isawaitable(out):
                    out = await out
        except (PlumeNotFound, PlumeLoaderError):
            raise
        except Exception as e:  # noqa: BLE001
            raise PlumeLoaderError(name, f"raised {type(e).__name__}: {e}") from e
        return plain(out)


def plain(value: object) -> object:
    """Dataclasses become dicts and tuples become lists, so Python objects fit Plume types."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: plain(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Mapping):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [plain(v) for v in value]
    return value


def _kwargs(loader: Loader, args: Mapping[str, object], ctx: LoadContext) -> dict[str, object]:
    kw = dict(args)
    if loader.takes_ctx:
        kw[CTX] = ctx
    return kw


def _run_sync(awaitable: Any, name: str) -> object:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        async def wait() -> object:
            return await awaitable

        return asyncio.run(wait())
    if inspect.iscoroutine(awaitable):
        awaitable.close()
    raise PlumeLoaderError(name, "is async and the tree was rendered synchronously inside an event loop; use RouteTree.arender")


def _describe(name: str, fn: Callable[..., Any]) -> Loader:
    if not callable(fn):
        raise ValueError(f"loader {name!r} must be a function")
    sig = inspect.signature(fn)
    params: list[str] = []
    required: list[str] = []
    takes_ctx = False
    any_kwargs = False
    for p in sig.parameters.values():
        if p.kind is p.VAR_KEYWORD:
            any_kwargs = True
            continue
        if p.kind in (p.POSITIONAL_ONLY, p.VAR_POSITIONAL):
            raise ValueError(f"loader {name!r} ({_where(fn)}): parameter {p.name!r} must be passable by name")
        if p.name == CTX:
            takes_ctx = True
            continue
        params.append(p.name)
        if p.default is p.empty:
            required.append(p.name)
    is_async = inspect.iscoroutinefunction(fn)
    return Loader(name, fn, takes_ctx, tuple(params), tuple(required), any_kwargs, is_async)


def _where(fn: Callable[..., Any]) -> str:
    return getattr(fn, "__qualname__", None) or repr(fn)


# -- the app root's loaders.py ---------------------------------------------


@dataclass(frozen=True, slots=True)
class AppModule:
    loaders: Loaders | None = None
    services: Any = None
    error: tuple[str, str] | None = None  # (code, message) when loaders.py exists but cannot be used


def load_app_module(root: str | Path) -> AppModule:
    """Import ROOT/loaders.py, if it exists, and read its loaders and services.

    This runs the app's own Python. Only the CLI calls it, and only for the app root.
    """
    path = Path(root) / LOADERS_FILE
    if not path.is_file():
        return AppModule()
    if path.is_symlink():
        return AppModule(error=("BNG-765", f"{LOADERS_FILE} is a symlink; Plume only runs a real file at the app root"))
    modname = f"_plume_app_loaders_{abs(hash(str(path.resolve())))}"
    spec = importlib.util.spec_from_file_location(modname, path)
    if spec is None or spec.loader is None:
        return AppModule(error=("BNG-765", f"cannot import {LOADERS_FILE}"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[modname] = module
    try:
        spec.loader.exec_module(module)
    except Exception as e:  # noqa: BLE001 - any import failure is a check failure
        sys.modules.pop(modname, None)
        return AppModule(error=("BNG-765", f"{LOADERS_FILE} failed to import: {type(e).__name__}: {e}"))
    registry = getattr(module, "loaders", None)
    if not isinstance(registry, Loaders):
        return AppModule(error=("BNG-766", f"{LOADERS_FILE} must define loaders = Loaders()"))
    return AppModule(registry, getattr(module, "services", None))


def key_combos(names: Iterable[str], loaders: Loaders, ctx: LoadContext) -> list[dict[str, str]]:
    combos: list[dict[str, str]] = [{}]
    for n in names:
        combos = [{**c, n: v} for c in combos for v in loaders.list_keys(n, ctx)]
    return combos


__all__ = ["AppModule", "LoadContext", "Loader", "Loaders", "PlumeLoaderError", "load_app_module", "plain"]

"""Read registered host facts without opening a watch or invoking application callbacks."""

from __future__ import annotations

import ast
from contextlib import redirect_stdout
import inspect
from pathlib import Path
import runpy
import sys
import textwrap


def load_host(spec: str):
    """Explicit opt-in only. Importing a host runs arbitrary application code."""
    file, _, name = spec.rpartition(":")
    if not name.isidentifier() or not file.endswith(".py"):
        raise ValueError("--trust-host requires FILE.py:APP")
    path = Path(file).resolve()
    original = sys.path.copy()
    sys.path.insert(0, str(path.parent))
    try:
        with redirect_stdout(sys.stderr):
            values = runpy.run_path(str(path), run_name="_plume_graph_host")
    except Exception as exc:
        raise ValueError(f"Host loading failed ({type(exc).__name__})") from None
    finally:
        sys.path[:] = original
    if name not in values:
        raise ValueError("Missing application variable in host file")
    return values[name]


def mount_info(app, prefix):
    """Read Chirp's pending route compatibility surface, without freezing the app."""
    from plume.chirp_plugin import PlumeRoutes

    if isinstance(app, PlumeRoutes):
        return app, "", ()
    registrations = getattr(app, "_pending_routes", ())
    mounts = {}
    for entry in registrations:
        mount = getattr(entry.handler, "__plume_mount__", None)
        if mount:
            routes, base = mount
            mounts[base] = routes
    if prefix is None:
        if not mounts and hasattr(app, "_pending_routes"):
            return None, "", registrations
        if len(mounts) != 1:
            raise ValueError("Expected one Plume mount. Select one with --mount /prefix")
        prefix = next(iter(mounts))
    prefix = prefix.rstrip("/")
    if prefix not in mounts:
        raise ValueError("No Plume mount at that prefix")
    return mounts[prefix], prefix, registrations


def location(fn, root):
    """Only name code in the application. Never include values or absolute paths."""
    code = getattr(fn, "__code__", None)
    if code is None:
        return {}
    path = Path(code.co_filename).resolve()
    root = root.resolve()
    if path.is_relative_to(root):
        return {"file": path.relative_to(root).as_posix(), "line": code.co_firstlineno}
    return {"external": path.name, "line": code.co_firstlineno}


def window_hint(factory):
    """Recognize one direct return of Burrow.open with statically bound arguments.

    A factory is arbitrary Python. Only inspect objects already bound by the
    host, never evaluate an expression or use a live tenant as a probe.
    """
    from chirp.data._burrow import Burrow, Window
    from chirp.data.shapes import _ShapeMeta

    if not (inspect.isfunction(factory) or inspect.ismethod(factory)):
        return None
    try:
        source = ast.parse(textwrap.dedent(inspect.getsource(factory)))
    except (TypeError, OSError, SyntaxError):
        return None
    if len(source.body) != 1 or not isinstance(source.body[0], ast.AsyncFunctionDef):
        return None
    fn = source.body[0]
    returns = [node for node in ast.walk(fn) if isinstance(node, ast.Return)]
    if len(returns) != 1 or returns[0] is not fn.body[-1]:
        return None
    value = returns[0].value
    if not isinstance(value, ast.Await) or not isinstance(value.value, ast.Call):
        return None
    call = value.value
    try:
        closure = inspect.getclosurevars(factory)
    except ValueError:  # empty closure cell
        return None
    refs = closure.globals | closure.nonlocals
    if inspect.ismethod(factory):
        refs[factory.__func__.__code__.co_varnames[0]] = factory.__self__

    def resolve(node):
        if isinstance(node, ast.Name):
            return refs.get(node.id)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            return inspect.getattr_static(refs.get(node.value.id), node.attr, None)
        return None

    if not (isinstance(call.func, ast.Attribute) and call.func.attr == "open"
            and resolve(call.func.value) is Burrow):
        return None
    kw = {item.arg: item.value for item in call.keywords}
    window = resolve(call.args[1] if len(call.args) > 1 else kw.get("window"))
    model = resolve(call.args[2] if len(call.args) > 2 else kw.get("model"))
    if type(window) is not Window or not isinstance(model, type):
        return None
    shape = inspect.getattr_static(model, "__chirp_shape__", None)
    if not isinstance(shape, _ShapeMeta):
        return None
    if shape.sql != window.sql or shape.scope != window.tenant or shape.columns != window.columns:
        return None
    return window, model


def add_live(graph, routes, rel, sub, live):
    """Connect a binding to its policy, proven row eligibility and inferred schema."""
    from plume.graph import key

    if routes is None:
        graph.gap(live, "host binding and policy unknown")
        return
    if routes.live is None:
        graph.gap(live, "live delivery disabled")
        return
    if routes.live_authorize is not None:
        policy = graph.node("policy", "live_authorize", **location(routes.live_authorize, graph.root))
        graph.edge(policy, "gates", live)
        graph.gap(policy, "authorization outcome depends on the viewer")
    else:
        graph.gap(live, "no extra live gate registered")
    binding = routes.burrow
    if not binding or (rel, sub.name) not in binding.views:
        graph.nodes[live]["delivery"] = "hub"
        return

    view = binding.views[rel, sub.name]
    graph.nodes[live]["delivery"] = "burrow"
    graph.nodes[live]["updates"] = "row-eligible" if view.source else "private-block"
    factory = binding.sources[sub.topic].open_watch
    watch = graph.node("watch", sub.topic, **location(factory, graph.root))
    graph.edge(watch, "supplies", live)
    graph.gap(watch, "tenant and partition mapping requires host review")
    hint = window_hint(factory)
    if hint is None:
        graph.gap(watch, "window unresolved")
        return
    window, model = hint
    graph.nodes[watch].update(table=window.table, model=model.__name__, limit=window.limit,
                              tenant=window.tenant, partition=window.partition,
                              visible=window.visible, evidence="inferred")
    for name in (window.tenant, window.partition, window.visible):
        if name:
            control = graph.node("column", f"{window.table}.{name}", scope=sub.topic)
            graph.edge(control, "filters", watch, evidence="inferred")
    for name in window.columns:
        column = graph.node("column", f"{window.table}.{name}", scope=sub.topic)
        graph.edge(column, "projected_by", watch, evidence="inferred")
        if name in view.names:
            graph.edge(column, "maps_to", key("field", f"{view.kind.name}.{name}", rel),
                       evidence="inferred")
    if set(view.names) - set(window.columns):
        graph.gap(watch, "projected columns do not cover the Plume record")

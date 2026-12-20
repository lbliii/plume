"""Static Express-style and Next.js JavaScript and TypeScript, using a trusted syntax parser."""

from __future__ import annotations
import ast
from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256
import json
import os
from pathlib import Path
import posixpath
import re
import shutil
import subprocess
from threading import Lock

from plume import _graph_columns as columns, _graph_sql as sql, _graph_next

SUFFIXES = (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx")
_current = ContextVar("plume_script_parser", default=None)


def _compiler():
    configured = os.environ.get("PLUME_TYPESCRIPT")
    if configured:
        compiler = Path(configured)
        if not compiler.is_absolute():
            raise ValueError("PLUME_TYPESCRIPT requires an absolute compiler path")
    else:
        exe = shutil.which("tsc")
        compiler = Path(exe).resolve().parents[1] / "lib/typescript.js" if exe else None
    if not compiler or not compiler.is_file() or not shutil.which("node"):
        raise ValueError(
            "Script graphs require Node and a trusted TypeScript installation. Set PLUME_TYPESCRIPT to lib/typescript.js"
        )
    return compiler.resolve()


@contextmanager
def parser_session(*,portable=False):
    """Keep a compiler warm for a batch of builds. No project modules are loaded."""
    parser = Path(__file__).with_name("_graph_ecma.cjs")
    compiler = _compiler()
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "SystemRoot", "LANG")}
    with subprocess.Popen(
        [shutil.which("node"), str(parser), str(compiler), *(["portable"] if portable else [])],
        cwd=parser.parent,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=env,
    ) as child:
        lock = Lock()

        def parse(project, files, *, next_project=False):
            if compiler.is_relative_to(project.resolve()):
                raise ValueError(
                    "Use a compiler installed outside the inspected application"
                )
            with lock:
                if child.poll() is not None:
                    raise ValueError("Script parser stopped")
                child.stdin.write(json.dumps([(name, text, next_project) for name, text in files.items()]) + "\n")
                child.stdin.flush()
                line = child.stdout.readline()
            rows = json.loads(line)
            if not isinstance(rows, list) or len(rows) != len(files):
                raise ValueError("Script source could not be parsed")
            return dict(zip(files, rows, strict=True))

        token = _current.set(parse)
        try:
            yield parse
        finally:
            _current.reset(token)
            child.stdin.close()
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def _resolve(files, rel, spec):
    if spec and spec.startswith("@/"):
        # Conventional root or src alias. Never guess between competing matches.
        targets = {
            dest
            for prefix in ("./", "./src/")
            if (dest := _resolve(files, "", prefix + spec[2:]))
        }
        return targets.pop() if len(targets) == 1 else None
    if not spec or not spec.startswith(("./", "../")):
        return None
    candidate = posixpath.normpath(posixpath.join(posixpath.dirname(rel), spec))
    if candidate in files:
        return candidate
    stem, ext = posixpath.splitext(candidate)
    if ext in (".js", ".mjs", ".cjs"):
        return next(
            (stem + e for e in (ext.replace("js", "ts"), ".tsx") if stem + e in files),
            None,
        )
    options = [
        base + e
        for base in (candidate, candidate + "/index")
        for e in SUFFIXES
        if base + e in files
    ]
    return options[0] if len(options) == 1 else None


def _path(prefix, path):
    if (
        not isinstance(path, str)
        or not path.startswith("/")
        or not re.fullmatch(r"[/\w.:\-]+", path)
    ):
        return None
    route = re.sub(r"(?<=/):(\w+)(?=/|$)", r"{\1}", prefix.rstrip("/") + path)
    if ":" in route:
        return None
    return route.rstrip("/") or "/"


def discover(graph, names, read, resolve, *, entry=None):
    scripts = [
        s
        for s in names
        if s.endswith(SUFFIXES)
        and not s.endswith((".d.ts", ".min.js"))
        and not s.startswith(("static/", "public/"))
    ]
    if not scripts:
        return
    files = {}
    for name in scripts:
        raw = read(name)
        if raw is not None:
            files[name] = raw
    next_project = entry is None and any(
        (match := _graph_next.candidate(s)) and match[1] != "layout" for s in files
    )
    if (
        entry is None
        and not next_project
        and not any(
            re.search(
                r"\b(?:express|fastify|Router)\b|\b(?:app|router|server)\s*\.\s*(?:get|post|put|patch|delete|use|route)\s*\(",
                s,
            )
            for s in files.values()
        )
    ):
        return
    if entry is None and not (
        os.environ.get("PLUME_TYPESCRIPT") or shutil.which("tsc")
    ):
        graph.gap(
            graph.node("application", "scripts"),
            "JavaScript/TypeScript requires a trusted TypeScript compiler",
        )
        return
    compiler = _compiler()
    if compiler.is_relative_to(graph.root.resolve()):
        raise ValueError("Select a trusted compiler outside the inspected app")
    if parse := _current.get():
        rows = parse(graph.root, files, next_project=next_project)
    else:
        with parser_session() as parse:
            rows = parse(graph.root, files, next_project=next_project)
    if entry:
        reachable = set()
        stack = [entry]
        while stack:
            name = stack.pop()
            if name in reachable or name not in rows:
                continue
            reachable.add(name)
            for _, spec, _ in rows[name].get("imports", ()):
                if dest := _resolve(files, name, spec):
                    stack.append(dest)
        rows = {k: v for k, v in rows.items() if k in reachable}
    if next_project and any("portable" in row for row in rows.values()):
        from plume._graph_portable import collect

        graph.portable=collect(rows)
    hashes = {name: sha256(files[name].encode()).hexdigest() for name in rows}
    defs, imports, exports = {}, {}, {}
    parents = defaultdict(list)
    unknown_mounts = set()
    schema_text = []

    def problem(rel, message):
        graph.gap(graph.node("application", rel, file=rel), message)

    for rel, row in rows.items():
        if row.get("error"):
            problem(rel, "script syntax error")
            continue
        schema_text.extend(row["schema"])
        for key, name in row["exports"]:
            exports[rel, key] = name
        for alias, spec, key in row["imports"]:
            alias_path = next_project and spec and spec.startswith(("@/", "~/"))
            if spec and (spec.startswith(".") or alias_path):
                if next_project and spec.endswith(".css"):
                    asset = posixpath.normpath(
                        posixpath.join(posixpath.dirname(rel), spec)
                    )
                    if asset in names:
                        graph.edge(
                            graph.node("asset", asset, file=asset),
                            "used_by",
                            graph.node("module", rel, file=rel),
                            evidence="inferred",
                        )
                    else:
                        problem(rel, "unresolved stylesheet")
                    continue
                if not alias and not next_project:
                    continue
                target = _resolve(files, rel, spec)
                if not target:
                    problem(
                        rel,
                        "unresolved script alias"
                        if alias_path
                        else "unresolved local import",
                    )
                else:
                    imports[rel, alias] = (target, key)
                    if next_project:
                        graph.edge(
                            graph.node("module", target, file=target),
                            "imported_by",
                            graph.node("module", rel, file=rel),
                            evidence="inferred",
                        )
        for d in row["defs"]:
            key = rel, d["name"]
            if key in defs:
                problem(rel, "ambiguous script binding")
            defs[key] = d
        for line, reason in row["issues"]:
            problem(rel, f"{reason} at line {line}")
    schema = columns.schema(
        {
            "ddl": ast.Module(
                body=[ast.Expr(value=ast.Constant(value=x)) for x in schema_text],
                type_ignores=[],
            )
        },
        {},
        sql._TOKEN,
    )

    def binding(rel, name):
        f, n = imports.get((rel, name), (rel, name))
        return f, exports.get((f, n), n)

    for rel, row in rows.items():
        for host, base, target, line in row.get("mounts", ()):
            dest = binding(rel, target)
            if base is None:
                problem(rel, f"dynamic router mount at line {line}")
                unknown_mounts.add(dest)
            elif dest[0] in rows and any(
                r[0] == dest[1]
                for r in rows[dest[0]].get("routes", ())
                + rows[dest[0]].get("mounts", ())
            ):
                parents[dest].append(((rel, host), base))

    def prefixes(site, seen):
        if site in unknown_mounts:
            return
        if site in seen or len(seen) > 32:
            problem(site[0], "ambiguous router cycle")
            return
        if site not in parents:
            yield ""
        for parent, base in parents.get(site, ()):
            for pre in prefixes(parent, seen | {site}):
                yield pre + base.rstrip("/")

    from plume._graph_drizzle import Drizzle
    from plume._graph_actions import Actions

    orm = Drizzle(graph, rows, binding)
    actions = Actions(graph, rows, defs, binding, orm) if next_project else None

    def trace(site, owner, seen):
        if site in seen:
            return
        seen.add(site)
        rel, _ = site
        d = defs[site]
        orm.record(site, owner, d["orm"])
        for value, line in d["sql"]:
            if value is None:
                graph.gap(owner, f"dynamic SQL at line {line}")
            elif not re.match(r"\s*(?:CREATE|PRAGMA)\b", value, re.I):
                sql.record(graph, owner, sql.analyze(value, line, schema))
        for name, line in d["renders"]:
            found = resolve(name) if name else None
            if not found and name and "." not in name:
                options = [resolve(base + name + ".html") for base in ("", "views/")]
                candidates = {v for v in options if v}
                if len(candidates) == 1:
                    found = candidates.pop()
            if found:
                graph.edge(
                    graph.node("template", found, file=found),
                    "renders",
                    owner,
                    line,
                    "inferred",
                )
            else:
                graph.gap(owner, f"unresolved render at line {line}")
        for name, line in d["calls"]:
            other = binding(rel, name)
            if (
                actions
                and other in actions.nodes
                and graph.nodes[owner]["kind"] != "server_action"
            ):
                graph.edge(
                    owner,
                    "calls_action",
                    actions.nodes[other],
                    line,
                    "inferred",
                    reference=True,
                )
                continue
            if other in defs and other not in seen:
                file, fn = other
                helper = graph.node(
                    "helper", fn, scope=file, file=file, line=defs[other]["line"]
                )
                graph.edge(helper, "called_by", owner, line, "inferred")
                trace(other, helper, seen)

    if next_project:
        _graph_next.discover(
            graph,
            rows,
            defs,
            exports,
            binding,
            trace,
            hashes,
            problem,
            set(names),
            actions,
        )

    for rel, row in rows.items():
        for host, verb, path, name, line in row.get("routes", ()):
            for base in prefixes((rel, host), set()):
                url = _path(base, path)
                if not url:
                    problem(rel, f"dynamic or unsupported route at line {line}")
                    continue
                label = f"{verb} {url}"
                if "route:" + label in graph.nodes:
                    problem(rel, f"duplicate route at line {line}")
                route = graph.endpoint(verb, url)
                site = binding(rel, name)
                if site not in defs:
                    graph.gap(route, f"unresolved handler at line {line}")
                    continue
                file, fn = site
                body = defs[site]
                handler = graph.node(
                    "handler", fn, scope=file, file=file, line=body["line"]
                )
                graph.edge(handler, "handles", route, line, "inferred")
                graph.edge(
                    graph.node("registrar", host, scope=rel, file=rel),
                    "registers",
                    handler,
                    line,
                    "inferred",
                )
                trace(site, handler, set())
                graph._script_spans[handler] = (
                    body["start"],
                    body["end"],
                    hashes[file],
                )

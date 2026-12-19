"""Application source inventory. Python is parsed, never imported, in project mode."""

import os
from functools import partial
from pathlib import Path

from kida.exceptions import TemplateNotFoundError
from kida.utils.template_keys import resolve_template_name

from plume import _graph_ecma, _graph_apps, _graph_catalog, _graph_pages, _graph_store, _graph_theme
from plume._graph_host import location
from plume._graph_kida import SUFFIXES, safe_name, template
from plume._graph_python import (
    module,
    mount_prefix,
    parse_module,
    registered,
    test_calls,
)
from plume.graph import ApplicationGraph, _standalone, _tree
from plume.page import analyze
from plume.routes import RouteTree

_IGNORE = {
    "__pycache__",
    "node_modules",
    "venv",
    "build",
    "dist",
    "target",
    "site-packages",
}


def _inventory(root):
    host = root / "app/site_templates/host.toml"
    hosted = (
        not any(path.is_symlink() for path in (root / "app", host.parent, host))
        and host.is_file()
    )
    for folder, dirs, files in os.walk(root):
        here = Path(folder)
        if hosted and here in (root, root / "app"):
            skip = {"pdf-proof"} if here == root else {"public", "frozen"}
            dirs[:] = [d for d in dirs if d not in skip]
        dirs[:] = sorted(
            d
            for d in dirs
            if d not in _IGNORE
            and not d.startswith(".")
            and not (here / d).is_symlink()
        )
        for name in sorted(files):
            if (
                name.startswith(".")
                or name
                not in {
                    "host.toml",
                    "docs.yaml",
                    "mounts.yaml",
                    "presentation-pack.json",
                }
                and not name.endswith(
                    (*SUFFIXES, *_graph_ecma.SUFFIXES, ".plume", ".py", ".css", ".svg", ".png", ".webp")
                )
            ):
                continue
            path = here / name
            if path.is_symlink() and name.endswith(".plume"):
                raise ValueError("Symlinked Plume source")
            if not path.is_symlink() and path.is_file():
                yield path.relative_to(root).as_posix()


def _text(graph, path, rel):
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeError, OSError:
        graph.diagnostics.append(
            dict(file=rel, code="unreadable", line=None, severity="error")
        )
        return None


def _templates(
    graph, root, inventory, prefix="", entry=None, theme=None, *, exact=False
):
    templates = {name: prefix + name for name in inventory if safe_name(name)}

    # A file query parses only its transitive imports, including cycles.
    pending = [entry] if entry else sorted(templates, reverse=True)
    seen = set()

    def resolve(name, *, caller=None):
        if caller and isinstance(name, str) and name.startswith(("./", "../")):
            try:
                name = resolve_template_name(name, caller)
            except TemplateNotFoundError:
                return None
            return lookup(name)
        if safe_name(name):
            if theme and name in theme.active:
                return theme.active[name]
            return lookup(
                "templates/" + name
                if not exact and "templates/" + name in templates
                else name
            )
        return None

    def lookup(name):
        if name in templates:
            if entry and name not in seen:
                pending.append(name)
            return templates[name]
        return None

    while pending:
        name = pending.pop()
        if name in seen or name not in templates:
            continue
        seen.add(name)
        rel = templates[name]
        source = _text(graph, root / name, rel)
        if source is not None:
            template(graph, rel, source, partial(resolve, caller=name))
    return resolve


def _rebase(graph, root):
    """Keep page identities mount-local but make every file anchor project-relative."""
    prefix = graph.root.relative_to(root).as_posix() + "/"
    for key, node in graph.nodes.items():
        if "file" in node:
            graph.symbols[node["file"]].discard(key)
            node["file"] = prefix + node["file"]
            graph.symbols[node["file"]].add(key)
    for diagnostic in graph.diagnostics:
        diagnostic["file"] = prefix + diagnostic["file"]
    graph.root = root


def project(path):
    single = path.is_file()
    if not single and not path.is_dir():
        raise ValueError("Expected an application folder or source file")
    if single and path.suffix not in (*SUFFIXES, *_graph_ecma.SUFFIXES, ".py"):
        raise ValueError("Expected a Plume, Python, JavaScript, TypeScript or Kida source file")
    root = path.parent if single else path
    if single and path.suffix in SUFFIXES:
        names = [name for name in _inventory(root) if name.endswith(SUFFIXES)]
    else:
        names = list(_inventory(root))
    tests = [
        name
        for name in names
        if name.endswith(".py")
        and (Path(name).name.startswith("test_") or name.endswith("_test.py"))
    ]
    names = [
        name for name in names if "tests" not in Path(name).parts and name not in tests
    ]
    graph = ApplicationGraph(root, "static")
    sources = {}
    mount_sources = {}
    storage = {}
    for rel in names:
        if not rel.endswith(".py") or Path(rel).name.startswith("test_"):
            continue
        if single and rel != path.name:
            continue
        text = _text(graph, root / rel, rel)
        if text is not None and (
            single
            or "chirp" in text
            or "plume" in text
            or "@app.route" in text
            or "mount_pages" in text
        ):
            if parsed := parse_module(graph, rel, text):
                sources[rel] = parsed
                if "mount_pages" in text:
                    mount_sources[rel] = parsed
        elif text and (
            ".execute" in text or "sqlite3" in text or "CREATE TABLE" in text
        ):
            storage[rel] = text
    prefix = ""
    pages = [
        name
        for name in names
        if name.endswith(".plume") and "_components" not in Path(name).parts
    ]
    theme = (
        _graph_theme.discover(
            graph, names, sources, lambda rel: _text(graph, root / rel, rel)
        )
        if not single
        else None
    )
    if not theme and any(Path(name).name == "page.plume" for name in pages):
        # A conventional pages/ tree next to its Python host is a single mount.
        nested = all(name.startswith("pages/") for name in pages) and any(
            name.endswith(".py") for name in names
        )
        tree_root = root / "pages" if nested else root
        if any((tree_root / rel).is_symlink() for rel in ("_components", "_data")):
            raise ValueError("Symlinked component or data folder")
        tree = RouteTree.load(tree_root)
        prefix = mount_prefix(sources.values())
        diagnostics = graph.diagnostics
        graph = _tree(tree, base=prefix or "")
        if prefix is None:
            for key, node in graph.nodes.items():
                if node["kind"] == "route":
                    graph.gap(key, "ambiguous mount prefix, showing local pattern")
        if nested:
            _rebase(graph, root)
        graph.diagnostics.extend(diagnostics)
    else:
        for rel in pages:
            text = _text(graph, root / rel, rel)
            if text is not None:
                if theme and rel.startswith(theme.base):
                    theme.compile(rel, text)
                else:
                    _standalone(graph, rel, analyze(text, root / rel))

    for name in names:
        if name.startswith("static/") and name.endswith(
            (".css", ".js", ".svg", ".png", ".webp")
        ):
            graph.assets["/" + name] = graph.node("asset", "/" + name, file=name)
    # A mounted pages directory is a logical Kida template root. Keep
    # physical file IDs project-relative and resolve imports inside that root.
    page_entries = {}
    page_resolvers = {}
    mounted_files = set()
    for directory, owner in _graph_pages.mounts(graph, mount_sources, names).items():
        base = str(directory) + "/"
        members = {n for n in names if n.startswith(base)}
        mounted_files.update(members)
        for rel in sorted(members):
            if rel.endswith(".py") and rel not in sources:
                text = _text(graph, root / rel, rel)
                if text is not None and (parsed := parse_module(graph, rel, text)):
                    sources[rel] = parsed
        resolve_page = _templates(
            graph, root / directory, (n[len(base) :] for n in sorted(members)), base
        )
        page_resolvers.update(dict.fromkeys(members, resolve_page))
        page_entries.update(
            _graph_pages.discover(graph, directory, owner, sources, members)
        )

    applications = (
        {}
        if theme or single
        else _graph_apps.discover(graph, sources, names, mounted_files, _templates)
    )
    # A project's generated HTML and static assets are not template sources.
    has_templates = any("templates" in Path(n).parts for n in names)
    templates = [
        name
        for name in names
        if name not in mounted_files
        and name.endswith(SUFFIXES)
        and (
            name.endswith(".kida")
            or "templates" in Path(name).parts
            or (single and name == path.name)
            or root.name == "templates"
            or (not pages and not has_templates and not name.endswith((".md", ".txt")))
        )
    ]
    entry = path.name if single and path.suffix in SUFFIXES else None
    if theme:
        templates = sorted(
            (set(templates) - theme.members) | set(theme.active.values())
        )
    resolve = _templates(graph, root, templates, entry=entry, theme=theme)
    if theme:
        theme.finish()
    for rel, source in sources.items():
        module(
            graph,
            rel,
            source,
            page_resolvers.get(rel, resolve),
            names,
            prefix or "",
            page_entries.get(rel, ()),
            _graph_pages.sibling_constants(rel, source, sources)
            if rel in page_entries
            else None,
            theme,
            applications.get(rel),
        )
    if not single or path.suffix in _graph_ecma.SUFFIXES:
        _graph_ecma.discover(graph, names, lambda rel: _text(graph, root / rel, rel),
                             resolve, entry=path.name if single else None)
    from plume._graph_review import python as review_python

    trees = (
        _graph_store.discover(graph, applications, sources, storage)
        if applications
        else sources
    )
    review_python(graph, trees)
    if theme:
        _graph_catalog.discover(graph, theme, sources)
    for rel in tests if graph.paths and not single else ():
        text = _text(graph, root / rel, rel)
        if text:
            test_calls(graph, rel, text)
    if not graph.nodes and not graph.diagnostics:
        raise ValueError("No Plume pages, Chirp routes or Kida templates found")
    return graph


def host(app, routes, base, entries, mount):
    root = Path(
        getattr(getattr(app, "config", None), "template_dir", None) or "templates"
    )
    graph = (
        _tree(routes.tree, routes, base, entries)
        if routes
        else ApplicationGraph(root.parent, "host")
    )
    if mount is not None:
        entries = [
            e for e in entries if e.path == base or e.path.startswith(base + "/")
        ]
    ordinary = [
        e
        for e in entries
        if not getattr(e.handler, "__plume_mount__", None)
        and getattr(e.handler, "__module__", "") != "plume.chirp_plugin"
    ]
    if ordinary:
        resolve = (
            _templates(graph, root, _inventory(root), root.name + "/")
            if (
                root.is_dir()
                and not root.is_symlink()
                and root.resolve().is_relative_to(graph.root.resolve())
            )
            else lambda _: None
        )
        registered(graph, ordinary, resolve, location)
        # An already frozen Chirp application can contribute verified
        # template contracts. Never freeze an application to obtain them.
        program = getattr(
            getattr(app, "_runtime_state", None), "hypermedia_program", None
        )
        if program:
            templates = {item.id: resolve(item.name) for item in program.templates}
            for route in program.routes:
                key = f"route:{route.method} {route.path}"
                if key not in graph.nodes:
                    continue
                for identity in route.template_ids:
                    if rel := templates.get(identity):
                        graph.edge(
                            graph.node("template", rel, file=rel),
                            "renders",
                            key,
                            evidence="chirp",
                        )
                    else:
                        graph.gap(key, "compiled template outside inventory")
    return graph

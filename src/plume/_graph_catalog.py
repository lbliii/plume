"""Furatena source catalog. Record dependency and policy facts, never authorize a user."""

import ast
import posixpath
import re
from collections import Counter
from pathlib import PurePosixPath

from plume._graph_python import _arg, _name, parse_module
from plume.graph import key

_ACTIONS = {"read", "search", "retrieve", "export"}
_ROLES = ("anonymous", "reader", "contributor", "publisher", "admin")


def _policy_tables(module):
    """Read literal enum maps without importing the policy implementation."""
    tables = {}
    for stmt in module.body if module else ():
        if not isinstance(stmt, ast.Assign) or not isinstance(stmt.value, ast.Dict):
            continue
        name = _name(stmt.targets[0])
        if name not in {
            "_ROLE_RANK",
            "_PERMISSION_MIN_ROLE",
            "_VISIBILITY_READ_MIN_ROLE",
        }:
            continue
        table = {}
        for k, v in zip(stmt.value.keys, stmt.value.values, strict=True):
            label = k.value if isinstance(k, ast.Constant) else (_name(k) or "").lower()
            value = v.value if isinstance(v, ast.Constant) else (_name(v) or "").lower()
            if not isinstance(label, str) or not isinstance(value, (str, int)):
                return None
            table[label] = value
        tables[name] = table
    ranks = tables.get("_ROLE_RANK", {})
    permissions = tables.get("_PERMISSION_MIN_ROLE", {})
    visibility = tables.get("_VISIBILITY_READ_MIN_ROLE", {})
    if (
        ranks != {role: i for i, role in enumerate(_ROLES)}
        or not _ACTIONS <= permissions.keys()
        or "public" not in visibility
        or not (set(permissions.values()) | set(visibility.values())) <= ranks.keys()
    ):
        return None
    return ranks, permissions, visibility


def _flag(value):
    if isinstance(value, (str, bool, int)):
        token = str(value).strip().lower()
        if token in {"true", "yes", "on", "1"}:
            return True
        if token in {"false", "no", "off", "0"}:
            return False
    raise ValueError("unsupported flag")


def _names(value):
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, (list, tuple)) or not all(
        isinstance(n, str) and n.strip() for n in value
    ):
        raise ValueError("invalid names")
    return {n.strip().lower() for n in value}


def requirements(tables, *layers):
    """Combine mount and document constraints. Do not retain team identifiers."""
    if tables is None or not layers:
        return None
    ranks, permissions, visibility = tables
    floor = access = teams = 0
    try:
        for meta in layers:
            rule = meta.get("access", {})
            if not isinstance(rule, dict) or rule.keys() - {
                "roles",
                "teams",
                "visibility",
                "admin_only",
            }:
                return None
            roles = _names(rule.get("roles", ()))
            if roles:
                floor = max(floor, min(ranks[r] for r in roles))
            teams += bool(_names(rule.get("teams", ())))
            for data in (meta, rule):
                if _flag(data.get("admin_only", False)):
                    floor = ranks["admin"]
                level = data.get("visibility", "public")
                if not isinstance(level, str):
                    return None
                access = max(access, ranks[visibility[level.strip().lower()]])
            if _flag(meta.get("draft", False)):
                access = max(access, ranks[visibility["draft"]])
            # Mount checks and public source inclusion are different stages.
            # Furatena's scanner filters the page metadata alone (last layer).
            public_source = (
                not roles
                and not rule.get("teams")
                and not _flag(meta.get("admin_only", False))
                and not _flag(rule.get("admin_only", False))
                and not _flag(meta.get("draft", False))
                and not meta.get("archived_at")
                and all(
                    visibility[d.get("visibility", "public").strip().lower()]
                    == "anonymous"
                    for d in (meta, rule)
                )
            )
            if meta.get("archived_at"):
                access = max(access, ranks[visibility["archived"]])
    except KeyError, ValueError:
        return None
    return {
        "minimum_roles": {
            p: _ROLES[max(ranks[role], floor, access if p in _ACTIONS else 0)]
            for p, role in permissions.items()
        },
        "team_conditions": teams,
        "public_source": public_source,
    }


def _gates(graph, rel, source):
    """Identify call sites separately from whether a request passes them."""
    if not source:
        return {}
    functions = {
        fn.name: fn for fn in ast.walk(source) if isinstance(fn, ast.FunctionDef)
    }
    dispatcher = functions.get("_render_catalog_page_in_generation")
    if not dispatcher:
        return {}
    gates = {}

    def calls(method):
        fn = functions.get(method)
        return (
            {_name(node.func) for node in ast.walk(fn) if isinstance(node, ast.Call)}
            if fn
            else set()
        )

    if not (
        {"_is_author_mode", "_browser_author_subject", "anonymous"}
        <= calls("_browser_page_subject")
        and {"_include_private_output", "_browser_author_subject", "anonymous"}
        <= calls("_output_access_subject")
        and "_prefers_markdown" in calls("_render_negotiated_node")
    ):
        return {}
    # A permission query used for logging does not guard a response.
    for guard in ast.walk(dispatcher):
        if not (
            isinstance(guard, ast.If)
            and isinstance(guard.test, ast.UnaryOp)
            and isinstance(guard.test.op, ast.Not)
            and guard.body
            and isinstance(guard.body[0], ast.Raise)
        ):
            continue
        call = guard.test.operand
        if not isinstance(call, ast.Call) or _name(call.func) != "can_access_node":
            continue
        subject = _arg(call, 1, "subject")
        if (
            not isinstance(subject, ast.Call)
            or _name(_arg(call, 2, "permission")) != "READ"
        ):
            continue
        helper = _name(subject.func)
        if (
            helper not in {"_browser_page_subject", "_output_access_subject"}
            or helper not in functions
        ):
            continue
        surface = "browser" if helper == "_browser_page_subject" else "output"
        gate = graph.node(
            "request_gate",
            surface,
            file=rel,
            line=functions[helper].lineno,
            subject=helper,
            representations=["html", "negotiated_markdown"]
            if surface == "browser"
            else ["markdown", "plain_text"],
            author_subject="session"
            if surface == "browser"
            else "session_if_include_private",
            otherwise="anonymous",
            permission="read",
            mode="author",
            outcome="runtime",
        )
        caller = graph.node(
            "access_check", f"read@{call.lineno}", file=rel, line=call.lineno
        )
        graph.edge(caller, "checks", gate, call.lineno, "inferred")
        gates[surface] = gate
    return gates


def _frontmatter(path, yaml):
    """Stop at the closing marker. Do not parse body examples as policy."""
    with path.open(encoding="utf-8") as stream:
        if stream.readline(65537).strip() != "---":
            return {}
        lines = []
        size = 0
        for line in stream:
            if line.strip() == "---":
                data = yaml.safe_load("".join(lines))
                if data is None:
                    return {}
                if isinstance(data, dict):
                    return data
                break
            size += len(line)
            if size > 65536:
                break
            lines.append(line)
    raise ValueError("invalid front matter")


def _select(slug, meta, section, children, views, overrides, parents):
    explicit = meta.get("view") or meta.get("template")
    if explicit:
        if not isinstance(explicit, str):
            return None, None, "invalid"
        name = explicit if explicit in views else explicit.removesuffix(".html")
        if name in views:
            return key("view", name), views[name], "explicit"
        return None, explicit, "explicit"
    if slug in {"", "index"} and "home" in views:
        return key("view", "home"), views["home"], "home"
    if slug in overrides:
        return key("override", slug), overrides[slug], "override"
    kind = meta.get("layout") or meta.get("kind") or meta.get("type") or "doc"
    if not isinstance(kind, str):
        return None, None, "invalid"
    reason = "layout"
    reference = meta.get("reference_layout")
    if reference is None and kind == "doc":
        parent = slug
        while "/" in parent:
            parent = parent.rsplit("/", 1)[0]
            if parent in parents:
                reference = parents[parent]
                break
    if kind in ("doc", "api_reference") and reference in (
        "api",
        "cli",
        "python",
        "article",
    ):
        kind = "api_reference" if reference == "api" else "doc"
        reason = "reference"
    elif kind == "doc" and section and children and "doc_list" in views:
        kind, reason = "doc_list", "section"
    if kind not in views:
        kind, reason = "default", "fallback"
    return (
        key("view", kind) if kind in views else None,
        views.get(kind, "views/doc.html"),
        reason,
    )


def _routes(graph, app, source, mount, prefix, entries):
    """Expand just the registrar's literal prefix and section substitutions."""
    if not source or not (prefix or mount.get("default")):
        return {}
    handler, variable = (
        ("prefixed_mount", "mount_prefix")
        if prefix
        else ("default_mount_section", "section_name")
    )
    values = (
        {prefix} if prefix else {slug.split("/", 1)[0] for slug, *_ in entries if slug}
    )
    patterns = {}
    registrar = next(
        (
            n
            for n in ast.walk(source)
            if isinstance(n, ast.FunctionDef) and n.name == "_register_mount_routes"
        ),
        None,
    )
    if not registrar:
        return {}
    for fn in ast.walk(registrar):
        if not isinstance(fn, ast.FunctionDef) or fn.name != handler:
            continue
        binding = key("handler", handler, f"{app}:{fn.lineno}")
        if binding not in graph.nodes:
            continue
        for deco in fn.decorator_list:
            if not isinstance(deco, ast.Call) or _name(deco.func) != "route":
                continue
            path = _arg(deco, 0)
            if any(kw.arg in {"methods", None} for kw in deco.keywords):
                continue
            if not isinstance(path, ast.JoinedStr) or not values:
                continue
            if not all(
                (isinstance(x, ast.Constant) and isinstance(x.value, str))
                or (
                    isinstance(x, ast.FormattedValue)
                    and isinstance(x.value, ast.Name)
                    and x.value.id == variable
                    and x.conversion == -1
                    and x.format_spec is None
                )
                for x in path.values
            ):
                continue
            for part in sorted(values):
                url = "".join(
                    x.value if isinstance(x, ast.Constant) else part
                    for x in path.values
                )
                if "route:GET " + url in graph.nodes:
                    graph.gap(binding, "catalog pattern collides with another route")
                    continue
                endpoint = graph.endpoint("GET", url)
                graph.nodes[endpoint].update(
                    discovery="catalog_mount", mount=mount["id"]
                )
                graph.edge(binding, "handles", endpoint, deco.lineno, "inferred")
                patterns[url] = endpoint
            graph.gaps.discard(
                (binding, f"dynamic route or methods at line {deco.lineno}")
            )
    return patterns


def discover(graph, theme, sources):
    config = theme.directory.parent / "docs.yaml"
    legacy = theme.directory.parent / "mounts.yaml"
    text = theme.read(str(config)) if str(config) in theme.files else None
    # Only inspect a literal top-level declaration. Other site configurations
    # don't require PyYAML for catalog discovery.
    inline = text and re.search(
        r"""^(?:mounts|'mounts'|"mounts")[ \t]*:(?=\s|$)""", text, re.MULTILINE
    )
    path = config if inline else legacy
    if str(path) not in theme.files:
        return
    try:
        import yaml
    except ImportError:
        owner = graph.node("file", str(path), file=str(path))
        graph.gap(owner, "catalog metadata requires PyYAML")
        return
    try:
        settings = yaml.safe_load(text) if inline else None
        # Older hosts point explicitly at the sibling file. Never resolve
        # arbitrary paths or revive stale files after an invalid inline edit.
        if not inline or (
            isinstance(settings, dict) and settings.get("mounts") == "mounts.yaml"
        ):
            if str(legacy) in theme.files:
                path = legacy
                settings = yaml.safe_load(theme.read(str(path)) or "")
    except yaml.YAMLError, RecursionError:
        settings = None
    owner = graph.node("file", str(path), file=str(path))
    if not isinstance(settings, dict) or not isinstance(settings.get("mounts"), list):
        graph.gap(owner, "invalid catalog mounts")
        return
    package = theme.pack.parents[1] / "catalog"
    access = str(package / "access.py")
    app = str(package / "docs_app.py")
    policy = sources.get(access)
    if not policy and access in theme.files:
        policy = parse_module(graph, access, theme.read(access) or "")
    tables = _policy_tables(policy)
    gates = _gates(graph, app, sources.get(app))
    overrides = {
        n["name"]: n["template"]
        for n in graph.nodes.values()
        if n["kind"] == "override"
    }
    for mount in settings["mounts"]:
        if (
            not isinstance(mount, dict)
            or not isinstance(mount.get("content_root"), str)
            or not isinstance(mount.get("id"), str)
        ):
            graph.gap(owner, "unsupported or remote catalog mount")
            continue
        if (
            not mount["content_root"]
            or not re.fullmatch(r"[\w-]+", mount["id"])
            or "git" in mount
        ):
            graph.gap(owner, "unsupported or remote catalog mount")
            continue
        root = posixpath.normpath(str(path.parent / mount["content_root"]))
        prefix = mount.get("url_prefix", "")
        if (
            root in {".", ".."}
            or root.startswith(("../", "/"))
            or not isinstance(prefix, str)
            or not re.fullmatch(r"(?:/[\w-]+)*/?", prefix)
        ):
            graph.gap(owner, "catalog mount outside inventory")
            continue
        suffixes = mount.get("extensions", [".md"])
        indexes = mount.get("index_files", ["_index.md", "index.html"])
        if not (
            isinstance(suffixes, list)
            and isinstance(indexes, list)
            and all(isinstance(v, str) for v in suffixes + indexes)
        ):
            graph.gap(owner, "invalid mount format")
            continue
        prefix = prefix.rstrip("/")
        entries = []
        parents = {}
        for file in sorted(theme.files):
            if not file.startswith(root + "/"):
                continue
            local = PurePosixPath(file[len(root) + 1 :])
            if local.suffix not in suffixes:
                continue
            index = local.name in indexes
            slug = "/".join((local.parent if index else local.with_suffix("")).parts)
            try:
                meta = _frontmatter(graph.root / file, yaml)
            except OSError, ValueError, yaml.YAMLError, RecursionError:
                graph.gap(
                    graph.node("file", file, file=file), "unreadable catalog metadata"
                )
                continue
            section = index or bool(meta.get("section_root"))
            cascade = meta.get("cascade")
            if section and isinstance(cascade, dict) and "reference_layout" in cascade:
                parents[slug] = cascade["reference_layout"]
            entries.append((slug, meta, section, file))
        if not entries:
            graph.gap(owner, "no local sources for catalog mount")
        children = Counter(
            slug.rpartition("/")[0] for slug, *_ in entries if "/" in slug
        )
        patterns = _routes(graph, app, sources.get(app), mount, prefix, entries)
        for slug, meta, section, file in entries:
            url = prefix + ("/" + slug if slug else "") + "/"
            selector, logical, reason = _select(
                slug, meta, section, children[slug], theme.views, overrides, parents
            )
            template = theme.active.get(logical)
            doc = graph.node(
                "document",
                url,
                scope=mount["id"],
                file=file,
                mount=mount["id"],
                selection=reason,
                template=logical if template else None,
                selected_file=template,
            )
            graph.edge(owner, "mounts", doc, evidence="inferred")
            graph.symbols["GET " + url].add(doc)
            base = prefix or "/" + slug.split("/", 1)[0]
            endpoint = patterns.get(url) or patterns.get(base + "/{slug:path}")
            if url == "/":
                endpoint = "route:GET /" if "route:GET /" in graph.nodes else None
            if endpoint:
                graph.edge(doc, "html_candidate", endpoint, evidence="inferred")
                graph.nodes[doc]["pattern"] = graph.nodes[endpoint]["name"]
                if url not in patterns and url != "/":
                    graph.paths["GET", len(url.split("/"))].add((url, doc))
            else:
                graph.gap(doc, "no matching catalog registration")
            if template:
                graph.edge(
                    selector or theme.resolve(logical),
                    "selects_view",
                    doc,
                    evidence="inferred",
                )
            else:
                graph.gap(doc, "unresolved catalog view")
            facts = requirements(tables, mount, meta)
            if facts is not None:
                rule = graph.node(
                    "catalog_policy", url, scope=mount["id"], file=access, **facts
                )
                graph.edge(rule, "constrains", doc, evidence="inferred")
                if facts["team_conditions"]:
                    graph.gap(rule, "team memberships must be checked at runtime")
                direct = (
                    patterns.get(url.rstrip("/") + ".md")
                    if url != "/"
                    else "route:GET /index.md"
                )
                if direct in graph.nodes:
                    graph.edge(rule, "constrains", direct, evidence="inferred")
                    graph.edge(
                        graph.node("file", file, file=file),
                        "markdown_source",
                        direct,
                        evidence="inferred",
                    )
                    if "output" in gates:
                        graph.edge(
                            gates["output"], "checks_read", direct, evidence="inferred"
                        )
            else:
                graph.gap(doc, "unknown catalog policy")
            if url == "/":
                graph.gap(doc, "homepage has a separate handler, review request checks")
            elif len(gates) == 2:
                for gate in gates.values():
                    graph.edge(gate, "checks_read", doc, evidence="inferred")
            else:
                graph.gap(doc, "request checks unresolved")

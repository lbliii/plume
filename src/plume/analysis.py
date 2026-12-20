"""Deterministic analysis of Plume static output. Never import app handlers or run a browser."""

import json
import platform
import tomllib
from collections import defaultdict, deque
from dataclasses import replace
from html.parser import HTMLParser
from importlib.resources import files
from pathlib import Path
from urllib.parse import urlsplit

import kida
import tinycss2

from plume import __version__, enhance, validate
from plume.delivery import digest, encoded, plan_tree
from plume.diagnostics import PlumeError
from plume.model import FileSource, SharedSource
from plume.modules import component_graph
from plume.roundtrip import snapshot
from plume.routes import PlumeRenderError, RouteTree
from plume.site import MIME, PUBLIC, SITE


class References(HTMLParser):
    """Only report resources that the host explicitly published, never arbitrary attribute values."""

    def __init__(self, text, public):
        super().__init__(convert_charrefs=False)
        self.text = text
        self.offsets = [0]
        for line in text.split("\n"):
            self.offsets.append(self.offsets[-1] + len(line) + 1)
        self.public = public
        self.direct = set()
        self.links = set()
        self.templates = []
        self.depth = 0
        self.feed(text)
        self.close()

    def offset_in_document(self):
        row, col = self.getpos()
        return self.offsets[row - 1] + col

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "template":
            if self.depth == 0:
                self.start = self.offset_in_document()
            self.depth += 1
        if self.depth:
            return
        value = a.get("href" if tag in ("a", "link") else "src") or ""
        if not value.startswith("/") or value.startswith("//"):
            return
        path = urlsplit(value).path
        if path in self.public:
            if tag == "a":
                self.links.add(path)
            elif tag in ("script", "img", "iframe", "video", "audio", "source") or (
                tag == "link" and a.get("rel") in ("stylesheet", "preload", "modulepreload", "icon")
            ):
                self.direct.add(path)

    def handle_endtag(self, tag):
        if tag == "template" and self.depth:
            self.depth -= 1
            if self.depth == 0:
                end = self.text.index(">", self.offset_in_document()) + 1
                raw = self.text[self.start : end].encode()
                self.templates.append((digest(raw), len(raw)))


def _measure(tree, public, bodies=None):
    result = {}
    fragments = defaultdict(list)
    head = enhance.script_tag() + "\n" if tree.has_posts else ""
    urls, issues = tree.urls()
    if issues:
        raise ValueError("Some routes cannot be enumerated. Resolve plume check diagnostics first.")
    for url in sorted(urls):
        text = tree.render(url, head=head)
        raw = text.encode()
        if bodies is not None:
            bodies[url] = raw
        refs = References(text, public)
        for key, size in refs.templates:
            fragments[key].append((url, size))
        result[url] = {
            "html_bytes": len(raw),
            "html_encoded": encoded(url, raw),
            "direct": sorted(refs.direct),
            "links": sorted(refs.links),
            "chain": list(tree.chain(url)),
        }
    return result, fragments


def _inventory(assets):
    return {
        k: {
            "bytes": len(v),
            "encoded": encoded(k, v),
            "sha256": digest(v),
            "mime": "font/woff2" if k.endswith(".woff2") else MIME[Path(k).suffix],
        }
        for k, v in sorted(assets.items())
    }


def _totals(routes, resources, styles):
    html = sum(r["html_bytes"] for r in routes.values())
    html_gzip = sum(r["html_encoded"] for r in routes.values())
    return {
        "html_bytes": html,
        "html_encoded": html_gzip,
        "build_bytes": html + sum(r["bytes"] for r in resources.values()),
        "build_encoded": html_gzip + sum(r["encoded"] for r in resources.values()),
        "style_encoded": sum(resources[u]["encoded"] for u in styles),
        "max_html_encoded": max((r["html_encoded"] for r in routes.values()), default=0),
    }


def _graph(tree, routes, assets, refs):
    nodes = {}
    edges = set()

    def node(key, kind):
        nodes[key] = kind

    def edge(a, b, kind):
        edges.add((a, b, kind))

    deps = component_graph(tree)
    for f, children in deps.items():
        node(f, "component")
        for child in children:
            edge(f, child, "component reference")
    if tree.site.document:
        node(SITE, "manifest")
    for url in assets:
        node(url, "resource")
        if tree.site.document:
            edge(SITE, url, "published")
    for name in tree.site.styles:
        edge(SITE, PUBLIC + name, "stylesheet")
    for name in tree.site.scripts:
        edge(SITE, PUBLIC + name, "script")
    for css, urls in refs.items():
        for url in urls:
            edge(css, url, "conditional CSS reference")
    for f, page in sorted(tree._pages.items()):
        node(f, "layout" if f.endswith("_layout.plume") else "page")
        doc = page.document
        for name in tree.catalog.referenced(doc.layout.source):
            edge(f, tree.catalog.components[name].file, "component reference")
        for d in doc.data:
            if isinstance(d.source, FileSource):
                owner = (Path(f).parent / d.source.path).as_posix()
            elif isinstance(d.source, SharedSource):
                owner = tree.shared.files[d.source.name]
            else:
                continue
            node(owner, "data")
            edge(f, owner, "binding " + d.name)
    for u, row in routes.items():
        node(u, "route")
        for owner in row["chain"]:
            edge(u, owner, "renders")
        if tree.site.document:
            edge(u, SITE, "site")
        for path in row["direct"]:
            edge(u, path, "markup reference")
        for path in row["links"]:
            edge(u, path, "navigation only")
    return [{"id": key, "kind": nodes[key]} for key in sorted(nodes)], [
        {"from": a, "to": b, "kind": kind} for a, b, kind in sorted(edges)
    ]


def _reachable(edges, route):
    adj = defaultdict(list)
    for e in edges:
        if e["kind"] != "published":
            adj[e["from"]].append(e)
    pending = deque([route])
    paths = {route: []}
    while pending:
        owner = pending.popleft()
        for e in adj[owner]:
            if e["to"] not in paths:
                paths[e["to"]] = paths[owner] + [e]
                pending.append(e["to"])
    return paths


@validate.json_snapshot()
def analyze_app(root: Path, route=None, why=None, *, browser=False, mobile=False, samples=1):
    root = Path(root)
    if not root.is_dir():
        raise ValueError("Expected a Plume route folder")
    if not browser and (mobile or samples != 1):
        raise ValueError("Use --browser with viewport or sample options")
    before = snapshot(root)
    tree = RouteTree.load(root)
    errors = sorted({i.code for i in tree.check() if i.severity == "error"})
    if errors:
        raise ValueError("Resolve plume check errors first (" + ", ".join(errors) + ")")
    candidate = plan_tree(tree)
    assets = tree.site.assets.copy()
    if tree.has_posts:
        assets[enhance.RUNTIME_PATH] = enhance.runtime_source().encode()
    current_bodies = assets.copy() if browser else None
    routes, fragments = _measure(tree, assets, current_bodies)
    nodes, edges = _graph(tree, routes, assets, candidate.references)
    compiled = candidate.site.assets.copy()
    if tree.has_posts:
        compiled[enhance.RUNTIME_PATH] = assets[enhance.RUNTIME_PATH]
    after = routes
    optimized_bodies = current_bodies
    if candidate.site != tree.site:
        optimized_bodies = compiled.copy() if browser else None
        after, _ = _measure(replace(tree, site=candidate.site), compiled, optimized_bodies)
    public = _inventory(assets)
    projected = _inventory(compiled)
    styles = {PUBLIC + s for s in tree.site.styles}
    new_styles = {PUBLIC + s for s in candidate.site.styles} | {
        d["output"] for d in candidate.decisions if d["reason"] in ("reviewed-svg", "identical-woff2")
    }
    decisions = list(candidate.decisions)
    for key, occ in sorted(fragments.items()):
        if len(occ) > 1 and not any(
            d.get("digest") == key and d["reason"] == "public-search" for d in decisions
        ):
            decisions.append(
                {
                    "action": "keep",
                    "reason": "repeated-template",
                    "digest": key,
                    "uses": len(occ),
                    "bytes_each": occ[0][1],
                    "duplicate_bytes": (len(occ) - 1) * occ[0][1],
                    "routes": sorted({u for u, _ in occ}),
                }
            )
    used = set()
    explanations = {}
    for url, row in routes.items():
        paths = _reachable(edges, url)
        source = [n for n in paths if not n.startswith("/") and n != SITE]
        used.update(source)
        row["owners"] = sorted(source)
        row["candidate_direct"] = after[url]["direct"]
        row["candidate_html_encoded"] = after[url]["html_encoded"]
        if why and why in paths and route in (None, url):
            explanations[url] = paths[why]
    for n in nodes:
        if n["kind"] == "component" and n["id"] not in used:
            decisions.append({"action": "keep", "reason": "no-static-reference", "owner": n["id"]})
    if route is not None and route not in routes:
        raise ValueError("Unknown route. Choose an enumerated URL.")
    if why and not any(n["id"] == why for n in nodes):
        raise ValueError("Unknown graph node. Use a source path or published URL.")
    evidence = {}
    diagnostics = []
    if browser:
        from plume.benchmark import measure

        evidence["browser"] = measure(
            current_bodies,
            optimized_bodies,
            [route] if route else sorted(routes),
            routes=routes,
            mobile=mobile,
            samples=samples,
        )
        diagnostics.extend(evidence["browser"]["layout_issues"])
    if before != snapshot(root):
        raise ValueError("Sources changed during analysis. Retry with a stable snapshot.")
    return {
        **evidence,
        "version": 1,
        "ok": not diagnostics,
        "profile": "static-gzip6-v1",
        "toolchain": {
            "plume": __version__,
            "python": platform.python_version(),
            "kida": kida.__version__,
            "tinycss2": tinycss2.__version__,
        },
        "source_digest": digest(json.dumps({k: digest(v) for k, v in sorted(before.items())}).encode()),
        "routes": routes,
        "resources": public,
        "nodes": nodes,
        "edges": edges,
        "decisions": decisions,
        "totals": _totals(routes, public, styles),
        "candidate": {
            "styles": candidate.styles,
            "resources": projected,
            "totals": _totals(after, projected, new_styles),
        },
        "selection": {"route": route, "why": why, "paths": explanations},
        "coverage": {
            "enumerated": len(routes),
            "browser": "local Chromium" if browser else "unmeasured",
            "scripts": "opaque",
            "css": "declared stylesheets only",
        },
        "diagnostics": diagnostics,
    }


def compare(result, previous):
    if not isinstance(previous, dict) or any(
        previous.get(k) != result[k] for k in ("version", "profile", "toolchain")
    ):
        raise ValueError("Incompatible report version, toolchain or accounting profile")
    prior = previous.get("totals")
    if not isinstance(prior, dict) or not all(type(prior.get(k)) is int for k in result["totals"]):
        raise ValueError("Invalid baseline totals")
    result["delta"] = {k: v - prior[k] for k, v in result["totals"].items()}


def enforce(result, budget):
    if not budget or set(budget) - {"totals", "candidate"}:
        raise ValueError("Use [totals] or [candidate] budget limits in bytes")
    for group, limits in budget.items():
        totals = result["totals"] if group == "totals" else result["candidate"]["totals"]
        if not isinstance(limits, dict) or not limits:
            raise ValueError("Empty or malformed budget")
        for key, limit in sorted(limits.items()):
            if key not in totals or type(limit) is not int or limit < 0:
                raise ValueError("Unknown metric or invalid byte limit")
            if totals[key] > limit:
                result["ok"] = False
                result["diagnostics"].append(f"{group}.{key} exceeds {limit} bytes by {totals[key] - limit}")


def summary(r):
    t = r["totals"]
    c = r["candidate"]["totals"]
    lines = [
        f"{len(r['routes'])} routes, {len(r['resources'])} public assets",
        f"Build: {t['build_bytes']:,} bytes, {t['build_encoded']:,} encoded",
        f"Styles and extracted assets: {t['style_encoded']:,} → {c['style_encoded']:,} encoded bytes",
        f"Projected build saving: {t['build_encoded'] - c['build_encoded']:,} bytes (gzip 6, WOFF2 as served)",
    ]
    s = r["selection"]
    if s["route"]:
        row = r["routes"][s["route"]]
        lines.append(f"{s['route']} · {row['html_encoded']:,} encoded HTML bytes")
        lines.extend(row["owners"] + row["direct"])
    if s["why"]:
        for url, path in s["paths"].items():
            lines.append(url + " " + " ".join(f"→ {e['to']} ({e['kind']})" for e in path))
        if not s["paths"]:
            lines.append("No reference found in the selected route scope. Retained.")
    for d in r["decisions"]:
        detail = f" · {d['uses']} occurrences" if "uses" in d else ""
        if "routes" in d and "uses" not in d:
            detail = f" · {len(d['routes'])} routes"
        lines.append(f"{d['action']} {d.get('owner', 'HTML')} · {d['reason']}{detail}")
    if "browser" in r:
        lines.append("Cold Chromium, local gzip · median current → optimized")
        for path, run in r["browser"]["routes"].items():
            a, b = run["current"]["median"], run["optimized"]["median"]
            lines.append(
                f"{path} · {a['encoded_bytes']} → {b['encoded_bytes']} B · first paint {a['fcp_ms']} → {b['fcp_ms']} ms · load {a['load_ms']} → {b['load_ms']} ms"
            )
    if "delta" in r:
        lines.append(f"Encoded build change: {r['delta']['build_encoded']:+,} bytes")
    return "\n".join(lines + r["diagnostics"])


def html_report(result):
    data = (
        json.dumps(result, ensure_ascii=True, sort_keys=True)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    return (
        files("plume").joinpath("analysis.html").read_text(encoding="utf-8").replace("__PLUME_DATA__", data)
    )


def run(args):
    try:
        result = analyze_app(
            args.app, args.route, args.why, browser=args.browser, mobile=args.mobile, samples=args.samples
        )
        if args.compare:
            compare(result, json.loads(args.compare.read_text(encoding="utf-8")))
        if args.budget:
            enforce(result, tomllib.loads(args.budget.read_text(encoding="utf-8")))
    except PlumeError, PlumeRenderError:
        result = {"version": 1, "ok": False, "error": "Cannot render the app. Run plume check."}
    except (ValueError, OSError) as exc:
        result = {
            "version": 1,
            "ok": False,
            "error": str(exc) if isinstance(exc, ValueError) else "Cannot read an input file",
        }
    if args.json:
        print(json.dumps(result, sort_keys=True))
    elif args.html:
        print(html_report(result))
    else:
        print(result["error"] if "error" in result else summary(result))
    return 0 if result["ok"] else 1

"""Compare a source graph to trusted Furatena code. No network, credentials or response bodies."""

import json
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from chirp.errors import NotFound
from furatena.catalog.access import AccessPermission, AccessRole, AccessSubject
from furatena.catalog.config import load_docs_config
from furatena.catalog.docs_app import DocsApp
from furatena.catalog.i18n import LocaleResolutionService
from furatena.catalog.registry import CatalogRegistry, load_mounts
from furatena.catalog.runtime import ServeMode
from furatena.catalog.views import ViewRegistry


class Recorder:
    """Use Furatena's actual mount registration function, without starting a server."""

    def __init__(self):
        self.handlers = {}

    def route(self, path, **kwargs):
        def record(fn):
            if path in self.handlers:
                raise ValueError("duplicate mount route")
            self.handlers[path] = fn
            return fn

        return record


class Observed:
    def __init__(self, catalog):
        self.catalog = catalog
        self.checked = None

    def __getattr__(self, name):
        return getattr(self.catalog, name)

    def can_access_node(self, node, subject, *, permission):
        self.checked = (node.url, sorted(subject.roles), permission)
        return self.catalog.can_access_node(node, subject, permission=permission)


class Representation(str):
    def with_vary(self, header):
        return self


class Probe(DocsApp):
    """Keep real lookup, negotiation and gate code. Replace session input and final rendering."""

    def __init__(self, config, catalog, mode):
        self.config = config
        self.catalog = Observed(catalog)
        self.serve = SimpleNamespace(mode=mode)
        self.locale_service = LocaleResolutionService(config.i18n)
        self.views = ViewRegistry(config)
        self.routes = Recorder()
        self._register_mount_routes(self.routes)

    def _ensure_catalog(self):
        pass

    def _browser_author_subject(self):
        return self.subject

    def _render_node(self, node, *args, **kwargs):
        return self.views.resolve(node, self.catalog)

    def _markdown_node_response(self, node):
        return Representation("markdown")

    def _plaintext_node_response(self, node):
        return "plain_text"


# suffix, Accept, include_private, representation, expected output (None selects HTML)
CASES = (
    ("", "text/html", False, "html", None),
    ("", "text/markdown", False, "negotiated_markdown", "markdown"),
    ("", "text/html;q=0.8,text/markdown;q=0.8", False, "html", None),
    ("index.md", "text/html", False, "markdown", "markdown"),
    ("index.md", "text/html", True, "markdown", "markdown"),
    ("index.txt", "text/plain", True, "plain_text", "plain_text"),
)


def requests(probe, mode, node, doc, role, ranks):
    for suffix, accept, private, representation, result in CASES:
        path = node.url + suffix
        handler = probe.routes.handlers.get(path)
        if handler is None:
            handler = next(
                (
                    fn
                    for pattern, fn in probe.routes.handlers.items()
                    if pattern.endswith("{slug:path}")
                    and path.startswith(pattern.removesuffix("{slug:path}"))
                ),
                None,
            )
        if handler is None:
            yield "unmapped", False
            continue
        req = SimpleNamespace(
            path=path,
            headers={"accept": accept},
            query={"include_private": "yes" if private else "0"},
        )
        probe.catalog.checked = None
        probe.subject = AccessSubject.from_values(roles=[role])
        try:
            observed = handler(req)
        except NotFound:
            observed = "not_found"
        source = doc["subjects"].get(representation)
        active = mode == ServeMode.AUTHOR and (
            source == "session" or (source == "session_if_include_private" and private)
        )
        effective = role if active else "anonymous"
        expected_check = (node.url, [effective], AccessPermission.READ)
        expected = result or doc["template"]
        if mode == ServeMode.PREVIEW and not doc["public_source"]:
            expected_check = None
            expected = "not_found"
        elif ranks[effective] < ranks[doc["minimum_roles"]["read"]]:
            expected = "not_found"
        yield (
            expected,
            bool(source)
            and observed == expected
            and expected_check == probe.catalog.checked,
        )


def verify(graph, state):
    root = Path.cwd()
    config = load_docs_config(root / "app/docs.yaml")
    mounts = (
        config.mounts
        if hasattr(config, "mounts")
        else load_mounts(config.mounts_path, repo_root=root)
    )
    if any(m.source.provider == "git" for m in mounts):
        raise ValueError("local catalog benchmark only")

    def catalog(private):
        return CatalogRegistry(
            mounts,
            repo_root=root,
            app_root=root / "app",
            state_root=state / str(private),
            autodoc=False,
            include_private=private,
            workers=1,
            i18n_config=config.i18n,
        )

    full, public = catalog(True), catalog(False)
    probes = {
        ServeMode.AUTHOR: Probe(config, full, ServeMode.AUTHOR),
        ServeMode.PREVIEW: Probe(config, public, ServeMode.PREVIEW),
    }
    app = probes[ServeMode.AUTHOR]
    nodes = {node.url: node for node in full._local_nodes()}
    public_urls = {node.url for node in public._local_nodes()}
    source = graph["documents"]
    errors = Counter()
    counts = Counter()
    roles = list(AccessRole)
    ranks = {role: i for i, role in enumerate(roles)}

    def check(name, ok):
        counts[name] += 1
        if not ok:
            errors[name] += 1

    registered = {
        path: fn.__name__
        for path, fn in app.routes.handlers.items()
        if path not in ("/", "/index.md")
    }
    check("route_sets", registered.keys() == set(graph["patterns"]))
    check("document_sets", nodes.keys() == source.keys())
    for url, node in nodes.items():
        doc = source.get(url)
        if not doc:
            continue
        check("views", doc["template"] == app.views.resolve(node, full))
        check(
            "sources",
            doc["mount"] == node.mount
            and doc["file"]
            == next(
                (mount.content_root / node.source_path).relative_to(root).as_posix()
                for mount in mounts
                if mount.id == node.mount
            ),
        )
        check("public_catalog", doc["public_source"] == (url in public_urls))
        actual_pattern = (
            url
            if url in app.routes.handlers
            else next(
                (
                    path
                    for path in registered
                    if path.endswith("{slug:path}")
                    and url.startswith(path.removesuffix("{slug:path}"))
                ),
                None,
            )
        )
        check("patterns", actual_pattern == doc["pattern"])
        if doc["team_conditions"]:
            errors["requires_team_fixture"] += 1
            continue
        for role in roles:
            subject = AccessSubject.from_values(roles=[role])
            for permission in AccessPermission:
                expected = ranks[role] >= ranks[doc["minimum_roles"][permission]]
                observed = full.can_access_node(node, subject, permission=permission)
                check("permissions", observed == expected)
                counts["permission_denials"] += int(not observed)
            if url == "/":
                continue
            for mode, probe in probes.items():
                for expected, matched in requests(probe, mode, node, doc, role, ranks):
                    check("request_cases", matched)
                    counts["not_found"] += int(expected == "not_found")
    for probe in probes.values():
        probe.catalog.checked = None
        check(
            "home_selection",
            probe.routes.handlers["/"](SimpleNamespace(headers={}))
            == source["/"]["template"]
            and probe.catalog.checked is None,
        )
    return {"checked": counts, "mismatches": errors}


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        print(json.dumps(verify(json.load(sys.stdin), Path(tmp))))

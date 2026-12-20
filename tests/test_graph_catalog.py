"""Catalog facts must remain source-only, mount-aware and separate from authorization."""

import ast
import json
import sys

import pytest
from graph_downstream import catalog_facts
from test_graph_theme import site

from plume._graph_catalog import _policy_tables, requirements
from plume.graph import build

TABLES = """
_ROLE_RANK={Role.ANONYMOUS:0,Role.READER:1,Role.CONTRIBUTOR:2,Role.PUBLISHER:3,Role.ADMIN:4}
_PERMISSION_MIN_ROLE={P.READ:R.ANONYMOUS,P.SEARCH:R.ANONYMOUS,P.RETRIEVE:R.ANONYMOUS,
    P.EXPORT:R.ANONYMOUS,P.AUTHOR:R.CONTRIBUTOR,P.PUBLISH:R.PUBLISHER}
_VISIBILITY_READ_MIN_ROLE={"public":R.ANONYMOUS,"private":R.READER,"internal":R.READER,
    "draft":R.CONTRIBUTOR,"archived":R.ADMIN}
raise RuntimeError("never import")
"""

HANDLERS = """
def _register_mount_routes(self,app):
    @app.route(f"/{section_name}/")
    @app.route(f"/{section_name}.md")
    @app.route(f"/{section_name}/{{slug:path}}")
    def default_mount_section(request): pass
    @app.route(f"{mount_prefix}/")
    @app.route(f"{mount_prefix}/{{slug:path}}")
    def prefixed_mount(request): pass

def _browser_page_subject(self):
    return self._browser_author_subject() if self._is_author_mode() else AccessSubject.anonymous()
def _output_access_subject(self,request):
    if self._include_private_output(request):
        return self._browser_author_subject()
    return AccessSubject.anonymous()
def _render_negotiated_node(self,request):
    return _prefers_markdown(request)
def _render_catalog_page_in_generation(self,request):
    if flag:
        if not self.catalog.can_access_node(node,self._output_access_subject(request),permission=P.READ):
            raise NotFound()
    if not self.catalog.can_access_node(node,self._browser_page_subject(),permission=P.READ):
        raise NotFound()
raise RuntimeError("never import")
"""


def catalog(root):
    site(root)
    config = root / "app/docs.yaml"
    config.write_text(
        config.read_text().replace(
            "views:\n",
            "views:\n  doc: views/home.html\n  doc_list: views/welcome.html\n",
        )
    )
    files = {
        "app/mounts.yaml": """mounts:
  - id: product
    default: true
    content_root: ../content
  - id: secondary
    content_root: shared
    url_prefix: /shared
    access:
      roles: [reader]
  - id: other
    content_root: ../../outside
""",
        "src/example/catalog/access.py": TABLES,
        "src/example/catalog/docs_app.py": HANDLERS,
        "content/_index.md": "root",
        "content/guide/_index.md": "section",
        "content/guide/page.md": "---\nvisibility: internal\naccess:\n  teams: [sensitiveTeam]\n---\nPRIVATE BODY",
        "content/welcome.md": "---\nview: doc_list\n---\naccess: wrong",
        "app/shared/_index.md": "other home",
        "app/shared/guide.md": "second guide",
    }
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(text)


def test_catalog_selections_scoped_gates_and_privacy(tmp_path):
    catalog(tmp_path)
    graph = build(tmp_path)
    facts = catalog_facts(graph)
    docs = facts["documents"]
    assert len(docs) == 6
    assert docs["/guide/"]["template"] == "views/welcome.html"
    assert docs["/shared/guide/"]["template"] == "views/home.html"
    assert docs["/welcome/"]["template"] == "views/welcome.html"
    assert docs["/shared/guide/"]["minimum_roles"]["read"] == "reader"
    assert docs["/shared/guide/"]["public_source"] is True
    assert docs["/"]["subjects"] == {}
    assert docs["/guide/page/"]["subjects"] == {
        "html": "session",
        "negotiated_markdown": "session",
        "markdown": "session_if_include_private",
        "plain_text": "session_if_include_private",
    }
    assert docs["/guide/page/"]["public_source"] is False
    assert docs["/guide/page/"]["team_conditions"] == 1
    result = graph.report("GET /guide/page/", brief=True)
    assert result["routes"] == ["GET /guide/{slug:path}"]
    assert [d["name"] for d in result["documents"]] == ["/guide/page/"]
    assert "app/shared/guide.md" not in result["files"]
    assert (
        "app/site_templates/pages/project/views/home.plume" in result["authoring_files"]
    )
    assert (
        "app/site_templates/pages/project/views/home.plume"
        not in graph.report("GET /guide.md")["files"]
    )
    assert any("outside inventory" in g["reason"] for g in graph.report()["gaps"])
    report = json.dumps(graph.report())
    assert "sensitiveTeam" not in report and "PRIVATE BODY" not in report


def test_uncertain_metadata_and_non_guard_do_not_grant_access(tmp_path):
    catalog(tmp_path)
    (tmp_path / "content/bad.md").write_text("---\naccess: [bad\n---")
    (tmp_path / "content/unknown.md").write_text("---\naccess: {unexpected: true}\n---")
    (tmp_path / "src/example/catalog/docs_app.py").write_text(
        HANDLERS.replace("raise NotFound()", "pass")
    )
    graph = build(tmp_path)
    facts = catalog_facts(graph)["documents"]
    assert "/bad/" not in facts
    assert not facts["/unknown/"]["minimum_roles"]
    assert not facts["/guide/page/"]["subjects"]
    assert any(
        "unknown catalog policy" in gap["reason"] for gap in graph.report()["gaps"]
    )


def test_yaml_optional(tmp_path, monkeypatch):
    catalog(tmp_path)
    monkeypatch.setitem(sys.modules, "yaml", None)
    graph = build(tmp_path)
    assert not catalog_facts(graph)["documents"]
    assert any("PyYAML" in gap["reason"] for gap in graph.report()["gaps"])


@pytest.mark.parametrize(
    ("meta", "read", "author"),
    [
        ({"access": {"roles": ["publisher", "reader"]}}, "reader", "contributor"),
        (
            {"draft": True, "access": {"visibility": "public"}},
            "contributor",
            "contributor",
        ),
        ({"archived_at": "yesterday"}, "admin", "contributor"),
        ({"admin_only": True, "access": {"admin_only": False}}, "admin", "admin"),
    ],
)
def test_policy_floor_is_permission_specific(meta, read, author):
    tables = _policy_tables(ast.parse(TABLES))
    result = requirements(tables, {"visibility": "internal"}, meta)
    assert result["minimum_roles"]["read"] == read
    assert result["minimum_roles"]["author"] == author
    assert requirements(tables, {"access": {"roles": ["unknown"]}}) is None
    assert requirements(None, {}) is None


def test_inline_catalog_matches_legacy_even_with_stale_file(tmp_path):
    catalog(tmp_path)
    legacy = tmp_path / "app/mounts.yaml"
    config = tmp_path / "app/docs.yaml"
    original = config.read_text()
    expected = catalog_facts(build(tmp_path))
    assert expected["documents"] and expected["patterns"]
    config.write_text(original + "mounts: mounts.yaml\n")
    assert catalog_facts(build(tmp_path)) == expected
    config.write_text(original + legacy.read_text())
    legacy.write_text("mounts: []\n")
    for stale in (True, False):
        if not stale:
            legacy.unlink()
        graph = build(tmp_path)
        assert catalog_facts(graph) == expected
        assert any(r == "mounts" for _, r, *_ in graph.outgoing["file:app/docs.yaml"])


@pytest.mark.parametrize("value", ["[]", "{}", "../other.yaml", "[broken"])
def test_inline_mounts_never_revive_stale_routes(tmp_path, value):
    catalog(tmp_path)
    config = tmp_path / "app/docs.yaml"
    config.write_text(config.read_text() + f"mounts: {value}\n")
    graph = build(tmp_path)
    assert not catalog_facts(graph)["documents"]
    if value != "[]":
        assert any("invalid catalog mounts" in msg for _, msg in graph.gaps)

"""A complete page render cannot prove independent fragment equivalence."""

import json

import pytest

from plume import Page
from plume.cli import main
from plume.edit import END, _header, _marker, assemble, review
from plume.migrate import migrate
from plume.roundtrip import fold, snapshot, split
from plume.routes import RouteTree

MODES = "{% block modes %}Dark mode{% end %}"


def source(tmp_path, layout):
    path = tmp_path / "toolbar.plume"
    path.write_text('@plume 1\ntitle = "Toolbar"\n@layout\n' + layout + "\n")
    return path


def assert_projection(original, app):
    tree = RouteTree.load(app)
    assert tree.ok
    page = tree.page("page.plume")
    assert page.render() == original.render()
    assert page.blocks == original.blocks
    for name in original.blocks:
        assert page.render_block(name) == original.render_block(name)


@pytest.mark.parametrize("tag", ["header", "nav", "dialog", "footer"])
def test_landmark_stays_in_page_even_when_only_boundary(tmp_path, tag):
    path = source(tmp_path, f"<{tag}>{MODES}</{tag}>")
    app = tmp_path / "app"
    plan = split(path)
    report = split(path, app)
    assert_projection(Page.load(path), app)
    assert plan["components"] == report["components"] == []
    assert plan["diagnostics"] == report["diagnostics"]
    assert "toolbar.plume:4: warning BNG-525" in report["diagnostics"][0]
    assert tag in report["diagnostics"][0] and "modes" in report["diagnostics"][0]
    assert "Dark mode" not in str(report)
    assert not (app / "_components").exists()
    fold(app, tmp_path / "restored")
    assert (tmp_path / "restored" / path.name).read_bytes() == path.read_bytes()


def test_nested_blocks_skip_all_ancestors_and_keep_safe_siblings(tmp_path):
    path = source(
        tmp_path,
        (
            "<header><nav>{% block outer %}⌘K " + MODES + "{% endblock %}</nav>"
            '<div data-component="search">Find</div></header>'
            "<footer>{# {% block fake %} #}Footer</footer>"
        ),
    )
    app = tmp_path / "app"
    report = split(path, app)
    assert_projection(Page.load(path), app)
    assert [(c["name"], c["parent"]) for c in report["components"]] == [
        ("shell_search", None),
        ("shell_footer", None),
    ]
    assert len(report["diagnostics"]) == 2
    assert all("outer" in d and "modes" in d for d in report["diagnostics"])
    edit = tmp_path / "draft"
    assemble(app, edit)
    edit.write_text(edit.read_text().replace("Find", "Search"))
    assert review(app, edit)["owners"] == ["_components/shell_search.plume"]


@pytest.mark.parametrize("attr", ['data-component="actions"', 'data-page="home"'])
def test_explicit_boundary_rejected_before_writing(tmp_path, capsys, attr):
    path = source(tmp_path, f"<div {attr}>{MODES}</div><footer>OK</footer>")
    out = tmp_path / "app"
    for args in (["map", str(path)], ["split", str(path), str(out)]):
        assert main(args) == 1
        error = json.loads(capsys.readouterr().out)["error"]
        assert "block" in error and "modes" in error and "Dark mode" not in error
        assert not out.exists()


@pytest.mark.parametrize(
    "layout",
    [
        MODES + '<main data-page="home">Home</main>',
        '<main data-page="home">' + MODES + "</main>",
    ],
)
def test_migration_cannot_move_page_blocks_into_layout_or_component(tmp_path, layout):
    path = source(tmp_path, layout)
    out = tmp_path / "native"
    for dest in (None, out):
        with pytest.raises(ValueError, match="block.*modes"):
            migrate(path, dest)
        assert not out.exists()


def test_toolbar_edit_ownership_and_independent_output(tmp_path):
    path = source(tmp_path, "<header>Search" + MODES + "</header>")
    app, edit = tmp_path / "app", tmp_path / "edit"
    split(path, app)
    before = snapshot(app)
    assemble(app, edit)
    assert not review(app, edit)["owners"]
    raw = edit.read_text()
    for old, new in (("Search", "Find"), ("Dark", "Night")):
        edit.write_text(raw.replace(old, new))
        result = review(app, edit)
        assert result["owners"] == ["page.plume"] and result["views"] == ["/"]
        out = tmp_path / new
        with pytest.raises(ValueError, match="Unapproved owners"):
            review(app, edit, out, ["_components/shell_header.plume"], ["/"])
        with pytest.raises(ValueError, match="Unapproved views"):
            review(app, edit, out, ["page.plume"], [])
        assert not out.exists()
        review(app, edit, out, ["page.plume"], ["/"])
        assert_projection(Page.from_string(path.read_text().replace(old, new)), out)
        fold(out, tmp_path / old)
        assert (tmp_path / old / path.name).read_text() == path.read_text().replace(old, new)
    assert snapshot(app) == before
    edit.write_text(raw.replace("block modes", "block other"))
    with pytest.raises(ValueError, match="contract"):
        review(app, edit)


@pytest.mark.parametrize("mapped", [True, False])
def test_fragment_only_change_requires_view_approval(tmp_path, mapped):
    path = source(tmp_path, "<header>Search</header>" + MODES)
    app, edit, out = tmp_path / "app", tmp_path / "edit", tmp_path / "out"
    if mapped:
        split(path, app)
    else:
        app.mkdir()
        (app / "page.plume").write_bytes(path.read_bytes())
    assemble(app, edit)
    edit.write_text(edit.read_text().replace(MODES, "{% block modes %}Dark{% end %} mode"))
    with pytest.raises(ValueError, match="Unapproved views"):
        review(app, edit, out, ["page.plume"], [])
    assert not out.exists()
    review(app, edit, out, ["page.plume"], ["/"])
    page = RouteTree.load(out).page("page.plume")
    assert page.render() == Page.load(path).render()
    assert page.render_block("modes") == "Dark"


def test_split_checks_fragment_output_even_when_names_and_html_match(tmp_path, monkeypatch):
    path = source(tmp_path, "<header>Search</header>" + MODES)
    original = Page.render_block

    def drift(page, name, *args, **kwargs):
        if page.document.layout.source.startswith("{{ shell_header"):
            return "private rendered value"
        return original(page, name, *args, **kwargs)

    monkeypatch.setattr(Page, "render_block", drift)
    with pytest.raises(ValueError, match="block.*modes") as error:
        split(path, tmp_path / "app")
    assert "private rendered value" not in str(error.value)
    assert not (tmp_path / "app").exists()


def test_legacy_mapping_rejected_even_if_draft_removes_lost_block(tmp_path):
    path = source(tmp_path, "<header>Dark mode</header>")
    app, edit, out = tmp_path / "app", tmp_path / "edit", tmp_path / "out"
    split(path, app)
    # Recreate an RC1 project where the header swallowed the page block.
    owner = "_components/shell_header.plume"
    component = app / owner
    component.write_text(component.read_text().replace("Dark mode", MODES))
    before = snapshot(app)
    edit.write_bytes(_header(before) + _marker("page.plume") + path.read_bytes() + END)
    with pytest.raises(ValueError, match="modes"):
        assemble(app, out)
    with pytest.raises(ValueError, match="modes"):
        review(app, edit, out, [owner], ["/"])
    with pytest.raises(ValueError, match="modes"):
        fold(app, out)
    assert not out.exists()
    assert snapshot(app) == before


def test_definition_and_raw_example_have_distinct_scopes(tmp_path):
    path = source(
        tmp_path,
        (
            "{% def badge() %}" + MODES + "{% end %}{{ badge() }}"
            "<footer>{% raw %}{% block sample %}{% end %}{% endraw %}</footer>"
        ),
    )
    app = tmp_path / "app"
    result = split(path, app)
    assert_projection(Page.load(path), app)
    assert [c["name"] for c in result["components"]] == ["shell_footer"]
    assert "badge" in result["diagnostics"][0]


def test_fragment_only_change_affects_all_hash_views(tmp_path):
    path = source(tmp_path, MODES + '<main data-page="one">A</main><main data-page="two">B</main>')
    app, edit = tmp_path / "app", tmp_path / "edit"
    split(path, app)
    assemble(app, edit)
    edit.write_text(edit.read_text().replace(MODES, "{% block modes %}Dark{% end %} mode"))
    assert review(app, edit)["views"] == ["one", "two"]


def test_unrenderable_fragment_in_unused_definition_stops_split(tmp_path, capsys):
    path = source(tmp_path, "{% def badge() %}{% block modes %}{{ 1 / 0 }}{% end %}{% end %}<nav>OK</nav>")
    assert Page.load(path).render().strip() == "<nav>OK</nav>"
    out = tmp_path / "app"
    assert main(["split", str(path), str(out)]) == 1
    error = json.loads(capsys.readouterr().out)["error"]
    assert "modes" in error and str(tmp_path) not in error
    assert not out.exists()

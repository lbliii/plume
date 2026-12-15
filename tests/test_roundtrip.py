"""First integration case: the approved Gilded study's unmodified source and typed data."""

import json
from pathlib import Path

import pytest

from plume import Page
from plume.cli import main
from plume.edit import assemble, review
from plume.roundtrip import fold, snapshot, split
from plume.routes import RouteTree

GILDED = Path(__file__).parent / "fixtures" / "gilded" / "website.plume"


def run(capsys, *args, ok=True):
    assert main(list(map(str, args))) == (0 if ok else 1)
    result = json.loads(capsys.readouterr().out)
    assert result["ok"] is ok
    return result


def test_gilded_real_component_map_and_lossless_cli(tmp_path, capsys):
    app, edit, out, restored = (tmp_path / n for n in ["app", "edit", "out", "restored"])
    result = run(capsys, "map", GILDED, "--json")
    by_name = {c["name"]: c for c in result["components"]}
    assert "div.tabs" in {s["selector"] for s in result["suggestions"]}
    nav = by_name["shell_links"]
    assert nav["parent"] == "shell_header" and nav["props"] == ["stories"]
    assert GILDED.read_bytes()[nav["start"] : nav["end"]].startswith(b'<nav id="links"')
    assert {"icon", "brand", "shell_finder", "shell_appearance", "shell_footer"} <= by_name.keys()
    assert len(result["views"]) == 15
    assert len(by_name["views_stories"]["views"]) == 9
    assert by_name["views_guides"]["views"] == ["installation", "quickstart", "check"]
    report = run(capsys, "split", GILDED, app)
    assert "Valley.html" in report["diagnostics"][0]
    tree = RouteTree.load(app)
    assert tree.ok and tree.page("page.plume").render() == Page.load(GILDED).render()
    assert set(tree.catalog.components) == set(by_name)
    run(capsys, "assemble", app, edit)
    assert GILDED.read_bytes() in edit.read_bytes()
    assert run(capsys, "review", app, edit, "--out", out)["owners"] == []
    assert snapshot(out) == snapshot(app)
    run(capsys, "fold", out, restored)
    expected = {"website.plume", "pages.json", "guides.json"}
    # The host policy is a sibling JSON file, never a declared data source.
    assert {path.name for path in restored.iterdir()} == expected
    for name in expected:
        assert (restored / name).read_bytes() == (GILDED.parent / name).read_bytes()


def test_gilded_review_scope_and_repeat(tmp_path):
    app, edit, out = (tmp_path / n for n in ("app", "edit", "out"))
    report = split(GILDED, app)
    assemble(app, edit)
    raw = edit.read_bytes()
    edit.write_bytes(raw.replace(b"Publish one guide.", b"Publish one page."))
    result = review(app, edit)
    assert result["views"] == ["publishing"] and result["owners"] == ["pages.json"]
    with pytest.raises(ValueError, match="owners"):
        review(app, edit, out, [], ["publishing"])
    assert not out.exists()
    review(app, edit, out, ["pages.json"], ["publishing"])
    assert (app / "pages.json").read_bytes() == GILDED.with_name("pages.json").read_bytes()
    second = tmp_path / "second"
    assemble(out, second)
    assert review(out, second)["views"] == []
    edit.write_bytes(raw.replace(b"Read the guide{% end %}", b"Open the guide{% end %}"))
    result = review(app, edit)
    assert result["owners"] == ["_components/views_stories.plume"]
    assert len(result["views"]) == 8 and "enterprise" not in result["views"]
    with pytest.raises(ValueError, match="views"):
        review(app, edit, tmp_path / "rejected", result["owners"], ["publishing"])
    edit.write_bytes(raw.replace(b'aria-label="Site"', b'aria-label="Main menu"'))
    result = review(app, edit)
    assert result["owners"] == ["_components/shell_links.plume"]
    assert set(result["views"]) == set(report["views"])


def test_assets_ambiguity_conflicts_and_bindings(tmp_path):
    page = tmp_path / "a.plume"
    page.write_bytes(
        b'\xef\xbb\xbf@plume 1\r\ntitle = "T"\r\n@layout\r\n<div data-page="hello">\xc3\xa9</div>\r\n<div data-page="bye">Y</div>'
    )
    app = tmp_path / "split"
    (tmp_path / "site.js").write_text("neverRun()")
    split(page, app, ["site.js"])
    fold(app, tmp_path / "fold")
    assert (tmp_path / "fold" / page.name).read_bytes() == page.read_bytes()
    edit = tmp_path / "edit"
    assemble(app, edit)
    with pytest.raises(ValueError, match="outside"):
        review(app, edit, app / "nested")
    raw = edit.read_bytes()
    edit.write_bytes(raw.replace(b"neverRun", b"alsoNeverRun"))
    assert review(app, edit)["views"] == ["bye", "hello"]
    for a, b in [
        (b">Y</div>", b'><a href="#unknown">Y</a></div>'),
        (b'"bye"', b'"hello"'),
        (b'"bye"', b'"new"'),
        (b"@@plume-source", b"@@plume-other"),
        (b'title = "T"', b'title = "U"'),
    ]:
        edit.write_bytes(raw.replace(a, b))
        with pytest.raises(ValueError):
            review(app, edit)
    edit.write_bytes(raw)
    (app / "page.plume").write_bytes((app / "page.plume").read_bytes() + b"\n")
    with pytest.raises(ValueError, match="Stale"):
        review(app, edit)
    with pytest.raises(FileExistsError):
        assemble(app, edit)
    with pytest.raises(ValueError, match="relative"):
        split(page, tmp_path / "escape", ["../outside.js"])
    (tmp_path / "link.js").symlink_to(tmp_path / "site.js")
    with pytest.raises(ValueError, match="Symlink"):
        split(page, tmp_path / "linked", ["link.js"])


def test_native_nested_routes_and_dynamic_data(tmp_path, examples):
    app = examples / "routes" / "dashboard"
    edit = tmp_path / "dashboard.plume-edit"
    result = assemble(app, edit)
    assert "/reports/retention" in result["views"]
    original = edit.read_bytes()
    edit.write_bytes(original.replace(b"Team \xc2\xb7 Settings", b"People \xc2\xb7 Settings"))
    with pytest.raises(ValueError, match="Declarations"):
        review(app, edit)
    edit.write_bytes(original.replace(b"{{ m.name }}", b"Member {{ m.name }}"))
    result = review(app, edit)
    assert result["views"] == ["/settings/team"]
    assert result["owners"] == ["settings/team/page.plume"]


def test_cli_ambiguous_keys_do_not_write(tmp_path, capsys):
    page = tmp_path / "page.plume"
    page.write_text('@plume 1\ntitle = "T"\n@layout\n<div data-page="a"></div><div data-page="a"></div>')
    out = tmp_path / "out"
    result = run(capsys, "split", page, out, ok=False)
    assert "ambiguous" in result["error"]
    assert not out.exists()


def test_store_review_preserves_dynamic_products_and_limits_shared_edits(tmp_path, examples):
    store = examples / "routes" / "store"
    draft = tmp_path / "store.plume-edit"
    before = snapshot(store)
    views = assemble(store, draft)["views"]
    original = draft.read_bytes()
    unchanged = tmp_path / "unchanged"
    assert review(store, draft, unchanged)["views"] == []
    assert snapshot(unchanged) == before

    # Only the product detail template changes, leaving the listing and checkout intact.
    products = sorted(path for path in views if path.startswith("/products/"))
    assert "/products/glass-tumbler" in products and "/checkout" in views
    draft.write_bytes(original.replace(b"Back to the shop", b"All products"))
    owners = ["products/{id}/page.plume"]
    rejected = tmp_path / "incomplete"
    with pytest.raises(ValueError, match="Unapproved views"):
        review(store, draft, rejected, owners, products[:-1])
    assert not rejected.exists()
    candidate = tmp_path / "candidate"
    result = review(store, draft, candidate, owners, products)
    assert result["owners"] == owners and result["views"] == products
    old, new = RouteTree.load(store), RouteTree.load(candidate)
    for path in views:
        assert new.render(path) == old.render(path).replace("Back to the shop", "All products")

    draft.write_bytes(original.replace(b"Free shipping over $60", b"Free shipping over $75"))
    shared = review(store, draft)
    assert shared["owners"] == ["_layout.plume"]
    assert shared["views"] == sorted(views)
    assert snapshot(store) == before

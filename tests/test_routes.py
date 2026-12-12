"""Route trees (draft): the five sample apps, and a fuzz pass over garbage trees.

Each garbage case is classified: it either passes, or fails loudly with a stable code.
Cases that used to fail silently are kept here with the fix that made them loud.
"""

import json
import os
import shutil
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from plume.cli import main
from plume.diagnostics import PlumeNotFound
from plume.routes import RouteTree

APPS = Path(__file__).resolve().parent.parent / "examples" / "routes"
NAMES = ["store", "blog", "dashboard", "chat", "docs"]

# two routes per app that share a layout, and a string from that layout
PERSIST = {
    "store": ("/", "/products/prism-lamp", ">Opaline</a>"),
    "blog": ("/", "/post/small-waves", ">Refraction</a>"),
    "dashboard": ("/", "/settings/team", ">Prism</a>"),
    "chat": ("/", "/c/astra", ">Ripple</a>"),
    "docs": ("/routing", "/routing/layouts/nesting", ">Plume Docs</a>"),
}


@pytest.mark.parametrize("name", NAMES)
def test_sample_apps_check_clean(name):
    tree = RouteTree.load(APPS / name)
    issues = tree.check()
    assert [i.format() for i in issues if i.severity == "error"] == []
    assert len({r.pattern for r in tree.routes}) == len(tree.routes)


@pytest.mark.parametrize("name", NAMES)
def test_layout_persists_across_routes(name):
    tree = RouteTree.load(APPS / name)
    a, b, marker = PERSIST[name]
    for url in (a, b):
        page = tree.render(url)
        assert marker in page and 'id="plume-slot-0"' in page and "<!doctype html>" in page
    # a partial swap of the root slot leaves the root layout out, and refreshes its nav out of band
    part = tree.render(b, from_slot=0)
    assert marker not in part and 'hx-swap-oob="true"' in part and "<title>" in part


def test_active_nav_follows_the_route():
    tree = RouteTree.load(APPS / "dashboard")
    assert 'href="/settings/team" class="on"' in tree.render("/settings/team")
    assert 'href="/settings" class="on"' in tree.render("/settings/team")  # outer nav: Settings section
    assert 'href="/reports/revenue" class="on"' in tree.render("/reports/revenue")


def test_nested_layouts_compose_in_order():
    tree = RouteTree.load(APPS / "docs")
    page = tree.render("/routing/layouts/nesting")
    assert page.index('id="plume-slot-0"') < page.index('id="plume-slot-1"') < page.index('id="plume-slot-2"')
    assert "nested subpage" in page


def test_picked_data_404s_for_unknown_keys():
    tree = RouteTree.load(APPS / "store")
    with pytest.raises(PlumeNotFound):
        tree.render("/products/nope")
    with pytest.raises(PlumeNotFound):
        tree.render("/nowhere")
    docs = RouteTree.load(APPS / "docs")
    with pytest.raises(PlumeNotFound):  # a real article under the wrong section
        docs.render("/getting-started/layouts")


def test_static_segment_beats_parameter(tmp_path):
    app = _tree(tmp_path, {
        "page.plume": _page(),
        "{slug}/page.plume": _page(param="slug"),
        "new/page.plume": _page(body="<p>static</p>"),
    })
    assert "static" in app.render("/new")
    assert "x" in app.render("/anything")


def test_cli_check_routes_build(tmp_path, capsys):
    assert main(["check", str(APPS / "chat")]) == 0
    assert main(["routes", str(APPS / "chat")]) == 0
    assert "/c/{thread}" in capsys.readouterr().out
    assert main(["build", str(APPS / "chat"), str(tmp_path / "out")]) == 0
    assert (tmp_path / "out" / "c" / "astra" / "index.html").exists()


# -- garbage trees ----------------------------------------------------------


def _page(body="<p>x</p>", param=None, data="", header='title = "T"'):
    d = data
    if param:
        d = f'[{param}]\ntype = "str"\ninput = true\n' + d
        body = body + "{{ " + param + " }}"
    return f"@plume 1\n{header}\n" + (f"\n@data\n{d}\n" if d else "") + f"\n@layout\n<main>{body}</main>\n"


LAYOUT = '@plume 1\ntitle = "L"\n\n@layout\n<div class="chrome">{% block content %}{% end %}</div>\n'


def _tree(root: Path, files: dict[str, str | None]) -> RouteTree:
    for rel, text in files.items():
        p = root / rel
        if text is None:
            p.mkdir(parents=True, exist_ok=True)
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return RouteTree.load(root)


def _codes(tree: RouteTree) -> set[str]:
    return {i.code for i in tree.check() if i.severity == "error"}


def _warn_codes(tree: RouteTree) -> set[str]:
    return {i.code for i in tree.check() if i.severity == "warning"}


LOUD = {
    "layout without slot": ({"_layout.plume": '@plume 1\ntitle = "L"\n\n@layout\n<div>chrome</div>\n', "page.plume": _page()}, "BNG-519"),
    "conflicting params": ({"page.plume": _page(), "{a}/page.plume": _page(param="a"), "{b}/page.plume": _page(param="b")}, "BNG-505"),
    "bad folder name": ({"page.plume": _page(), "My Folder/page.plume": _page()}, "BNG-504"),
    "bad param name": ({"page.plume": _page(), "{Bad-Name}/page.plume": _page()}, "BNG-503"),
    "empty param": ({"page.plume": _page(), "{}/page.plume": _page()}, "BNG-503"),
    "two params in one segment": ({"page.plume": _page(), "{a}{b}/page.plume": _page()}, "BNG-503"),
    "stray plume file": ({"page.plume": _page(), "about.plume": _page()}, "BNG-506"),
    "no routes at all": ({"_layout.plume": LAYOUT}, "BNG-509"),
    "layout sets route": ({"_layout.plume": LAYOUT.replace('title = "L"', 'title = "L"\nroute = "/x"'), "page.plume": _page()}, "BNG-511"),
    "layout needs an input nobody fills": ({"_layout.plume": LAYOUT.replace("@layout", '@data\n[who]\ntype = "str"\ninput = true\n\n@layout').replace("chrome", "{{ who }}"), "page.plume": _page()}, "BNG-512"),
    "route line disagrees with folder": ({"page.plume": _page(), "a/page.plume": _page(header='title = "T"\nroute = "/b"')}, "BNG-513"),
    "param not declared": ({"page.plume": _page(), "{slug}/page.plume": _page()}, "BNG-514"),
    "param declared as int": ({"page.plume": _page(), "{n}/page.plume": _page(body="{{ n }}", data='[n]\ntype = "int"\ninput = true\n')}, "BNG-515"),
    "page needs an input no route fills": ({"page.plume": _page(body="{{ q }}", data='[q]\ntype = "str"\ninput = true\n')}, "BNG-516"),
    "pick by a non-parameter": ({"page.plume": _page(body="{{ q }}{{ item }}", data='[q]\ntype = "str"\ninput = true\ndefault = "a"\n\n[item]\ntype = "str"\nfile = "d.json"\npick = "q"\n'), "d.json": '{"a": "x"}'}, "BNG-517"),
    "broken link": ({"page.plume": _page(body='<a href="/nope">n</a>')}, "BNG-523"),
    "link to a param route with no data": ({"page.plume": _page(body='<a href="/p/zzz">n</a>'), "p/{id}/page.plume": _page(param="id", body="{{ item }}", data='[item]\ntype = "str"\nfile = "d.json"\npick = "id"\n'), "p/{id}/d.json": '{"a": "x"}'}, "BNG-523"),
    "relative link": ({"page.plume": _page(body='<a href="cart">n</a>'), "cart/page.plume": _page()}, "BNG-523"),
    "missing data file": ({"page.plume": _page(body="{{ rows }}", data='[rows]\ntype = "list[str]"\nfile = "rows.json"\n')}, "BNG-230"),
    "data file of the wrong shape": ({"page.plume": _page(body="{{ rows }}", data='[rows]\ntype = "list[str]"\nfile = "rows.json"\n'), "rows.json": '{"a": 1}'}, "BNG-227"),
    "picked file is not an object": ({"page.plume": _page(), "{id}/page.plume": _page(param="id", body="{{ item }}", data='[item]\ntype = "str"\nfile = "d.json"\npick = "id"\n'), "{id}/d.json": '["a"]'}, "BNG-233"),
    "data key that is not a URL segment": ({"page.plume": _page(), "{id}/page.plume": _page(param="id", body="{{ item }}", data='[item]\ntype = "str"\nfile = "d.json"\npick = "id"\n'), "{id}/d.json": '{"Has Space": "x"}'}, "BNG-521"),
    "slot hidden behind a false if": ({"_layout.plume": LAYOUT.replace("{% block content %}{% end %}", "{% if false %}{% block content %}{% end %}{% end %}"), "page.plume": _page()}, "BNG-519"),
    "page does not compile": ({"page.plume": _page(body="{% for %}")}, "BNG-301"),
}


@pytest.mark.parametrize("case", sorted(LOUD))
def test_garbage_fails_loudly(tmp_path, case):
    files, code = LOUD[case]
    assert code in _codes(_tree(tmp_path, files))


WARN = {
    "empty folder": ({"page.plume": _page(), "empty": None}, "BNG-507"),
    "layout with no route below": ({"page.plume": _page(), "lonely/_layout.plume": LAYOUT, "lonely/x/y.json": "{}"}, "BNG-508"),
    "param route without picked data": ({"page.plume": _page(), "{id}/page.plume": _page(param="id")}, "BNG-520"),
}


@pytest.mark.parametrize("case", sorted(WARN))
def test_garbage_warns(tmp_path, case):
    files, code = WARN[case]
    tree = _tree(tmp_path, files)
    assert code in _warn_codes(tree) and not _codes(tree)


def test_symlink_cycle_is_not_followed(tmp_path):
    tree = _tree(tmp_path, {"page.plume": _page(), "a/page.plume": _page()})
    os.symlink(tmp_path, tmp_path / "a" / "loop")
    tree = RouteTree.load(tmp_path)
    assert "BNG-502" in _warn_codes(tree) and [r.pattern for r in tree.routes] == ["/a", "/"]


def test_hidden_and_cache_folders_are_ignored(tmp_path):
    tree = _tree(tmp_path, {"page.plume": _page(), ".git/page.plume": _page(), "__pycache__/x.pyc": "x"})
    assert [r.pattern for r in tree.routes] == ["/"] and not _codes(tree)



SEGMENTS = st.sampled_from(["a", "b", "docs", "{id}", "{slug}", "{Bad}", "{}", "My Dir", "ünï", "..x", "_private", "-dash", "x" * 80, "{a}{b}"])
FILES = st.sampled_from(["page.plume", "_layout.plume", "other.plume", "d.json", None])


@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.lists(st.tuples(st.lists(SEGMENTS, max_size=3), FILES), max_size=8), st.booleans())
def test_random_trees_never_crash(tmp_path_factory, entries, slotless):
    root = tmp_path_factory.mktemp("t")
    layout = LAYOUT if not slotless else LAYOUT.replace("{% block content %}{% end %}", "")
    for segs, fname in entries:
        folder = root.joinpath(*segs) if segs else root
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            continue
        if fname == "page.plume":
            params = [s[1:-1] for s in segs if s.startswith("{") and s.endswith("}") and s[1:-1].isidentifier()]
            text = _page(param=params[-1]) if params else _page(body='<a href="/a">a</a>')
        elif fname == "_layout.plume":
            text = layout
        elif fname == "other.plume":
            text = _page()
        elif fname == "d.json":
            text = json.dumps({"k": "v"})
        else:
            continue
        (folder / fname).write_text(text)
    tree = RouteTree.load(root)  # must not raise
    issues = tree.check()  # must not raise
    if tree.ok:
        urls, _ = tree.urls()
        for url in urls:
            tree.render(url)  # an ok tree renders every listed URL
    else:
        assert any(i.severity == "error" for i in issues)
    shutil.rmtree(root)

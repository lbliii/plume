"""The shared data folder (_data/) and address state (query inputs). Draft, gap 2.

Spec: docs/design/shared-data-folder.md. Every failure is loud, with a stable code.
"""

import json
from pathlib import Path

import pytest

from plume.diagnostics import PlumeError, PlumeQueryError
from plume.page import Page
from plume.routes import RouteTree
from plume.shared import SharedData

APPS = Path(__file__).resolve().parent.parent / "examples" / "routes"

POST_TYPES = '[types.Post]\ntitle = "str"\ntags = "list[str]"\n'


def app(tmp_path: Path, files: dict[str, str | object]) -> Path:
    for rel, body in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")
    return tmp_path


def plume(data: str, layout: str, title: str = "T") -> str:
    return f'@plume 1\ntitle = "{title}"\n\n@data\n{data}\n@layout\n{layout}\n'


def codes(tree: RouteTree) -> list[str]:
    return sorted({i.code for i in tree.check()})


POSTS = {"a": {"title": "Alpha", "tags": ["x"]}, "b": {"title": "Beta", "tags": []}}


def blog(tmp_path: Path, **extra) -> Path:
    return app(tmp_path, {
        "_data/posts.json": POSTS,
        "_layout.plume": plume(POST_TYPES + '[posts]\ntype = "dict[str, Post]"\nshared = "posts"\n',
                               '<nav>{{ posts | length }} posts</nav>{% block content %}{% end %}'),
        "page.plume": plume(POST_TYPES + '[posts]\ntype = "dict[str, Post]"\nshared = "posts"\n',
                            '{% for k, p in posts.items() %}<a href="/p/{{ k }}">{{ p.title }}</a>{% end %}'),
        "p/{slug}/page.plume": plume(POST_TYPES + '[slug]\ntype = "str"\ninput = true\n\n[post]\ntype = "Post"\nshared = "posts"\npick = "slug"\n',
                                     '<h1 data-slug="{{ slug }}">{{ post.title }}</h1>'),
        **extra,
    })


# -- the interface ---------------------------------------------------------


def test_every_folder_reads_one_shared_file(tmp_path):
    tree = RouteTree.load(blog(tmp_path))
    assert codes(tree) == []
    assert ">Alpha</a>" in tree.render("/") and "2 posts" in tree.render("/")
    assert ">Beta</h1>" in tree.render("/p/b")
    assert sorted(tree.urls()[0]) == ["/", "/p/a", "/p/b"]  # pick over shared data lists parameter routes


def test_data_folder_is_not_a_route(tmp_path):
    tree = RouteTree.load(blog(tmp_path))
    assert all(not r.pattern.startswith("/_data") for r in tree.routes)


def test_toml_and_nested_names(tmp_path):
    root = app(tmp_path, {
        "_data/site.toml": 'name = "Opal"\n[links]\nhome = "/"\n',
        "_data/docs/sections.json": ["one", "two"],
        "page.plume": plume('[site]\ntype = "any"\nshared = "site"\n\n[sections]\ntype = "list[str]"\nshared = "docs/sections"\n',
                            '{{ site.name }} {{ sections | join(",") }}'),
    })
    tree = RouteTree.load(root)
    assert codes(tree) == []
    assert "Opal one,two" in tree.render("/")


def test_sample_blog_shares_posts_without_copies():
    tree = RouteTree.load(APPS / "blog")
    assert [i.format() for i in tree.check() if i.severity == "error"] == []
    jsons = sorted(p.relative_to(APPS / "blog").as_posix() for p in (APPS / "blog").rglob("*.json"))
    assert [j for j in jsons if j.endswith("posts.json")] == ["_data/posts.json"]


# -- read-only snapshot ----------------------------------------------------


def test_renders_get_copies_and_the_disk_is_read_once(tmp_path):
    root = blog(tmp_path)
    tree = RouteTree.load(root)
    page = tree.page("page.plume")
    ctx = page.context()
    ctx["posts"]["a"]["title"] = "Mutated"  # a host or template that changes what it was given
    ctx["posts"].clear()
    assert ">Alpha</a>" in tree.render("/")
    (root / "_data/posts.json").write_text(json.dumps({"z": {"title": "Zed", "tags": []}}))
    assert ">Alpha</a>" in tree.render("/")  # a snapshot: reload the tree to see edits
    assert ">Zed</a>" in RouteTree.load(root).render("/")


def test_shared_value_cannot_be_passed_in(tmp_path):
    tree = RouteTree.load(blog(tmp_path))
    with pytest.raises(ValueError, match="comes from shared"):
        tree.page("page.plume").context({"posts": {}})


# -- failure modes -----------------------------------------------------------


def test_missing_shared_file_suggests_the_closest_name(tmp_path):
    root = blog(tmp_path)
    (root / "page.plume").write_text(plume('[posts]\ntype = "any"\nshared = "post"\n', "{{ posts }}"))
    tree = RouteTree.load(root)
    issue = next(i for i in tree.issues if i.code == "BNG-248")
    assert issue.file == "page.plume" and "did you mean 'posts'" in (issue.hint or "")


def test_missing_pick_key_is_a_404_not_a_crash(tmp_path):
    from plume.diagnostics import PlumeNotFound
    tree = RouteTree.load(blog(tmp_path))
    with pytest.raises(PlumeNotFound, match="_data/posts has no entry 'nope'"):
        tree.render("/p/nope")


def test_shape_mismatch_names_the_shared_file(tmp_path):
    root = blog(tmp_path, **{"_data/posts.json": {"a": {"title": 3, "tags": []}}})
    tree = RouteTree.load(root)
    bad = [i for i in tree.issues if i.code == "BNG-227"]
    assert bad and all("_data/posts" in (i.hint or "") for i in bad)


@pytest.mark.parametrize("body,code", [
    ("{not json", "BNG-558"),
    ("\xff\xfe", "BNG-558"),
])
def test_bad_file_is_reported_once_at_the_file(tmp_path, body, code):
    root = blog(tmp_path, **{"_data/posts.json": body})
    tree = RouteTree.load(root)
    found = [i for i in tree.issues if i.code == code]
    assert len(found) == 1 and found[0].file == "_data/posts.json"
    assert not any(i.code == "BNG-248" for i in tree.issues)  # pages do not pile on a second error


def test_bad_toml(tmp_path):
    tree = RouteTree.load(blog(tmp_path, **{"_data/site.toml": "name = "}))
    assert any(i.code == "BNG-558" and i.file == "_data/site.toml" for i in tree.issues)


def test_same_name_in_two_formats_clashes(tmp_path):
    root = blog(tmp_path, **{"_data/posts.toml": 'a = { title = "T", tags = [] }\n'})
    tree = RouteTree.load(root)
    assert any(i.code == "BNG-556" for i in tree.issues) and not tree.ok


def test_names_differing_by_case_clash(tmp_path):
    root = blog(tmp_path, **{"_data/sub/a.json": {}, "_data/sub/b.json": {}})
    shared = SharedData.load(root)
    assert shared.names == ["posts", "sub/a", "sub/b"]
    bad = app(tmp_path / "other", {"_data/Posts.json": {}})
    assert any(i.code == "BNG-553" for i in SharedData.load(bad).issues)  # capitals cannot be named at all


@pytest.mark.parametrize("ref,code", [
    ("posts.json", "BNG-246"),
    ("../secrets", "BNG-246"),
    ("/etc/passwd", "BNG-246"),
    ("Posts", "BNG-246"),
])
def test_bad_reference_is_rejected_before_any_read(tmp_path, ref, code):
    root = blog(tmp_path)
    (root / "page.plume").write_text(plume(f'[posts]\ntype = "any"\nshared = "{ref}"\n', "{{ posts }}"))
    assert any(i.code == code for i in RouteTree.load(root).issues)


def test_pages_and_misplaced_folders(tmp_path):
    root = blog(tmp_path, **{"_data/page.plume": plume("", "x"), "p/_data/x.json": {}, "_data/notes.md": "hi"})
    got = {i.code for i in RouteTree.load(root).issues}
    assert {"BNG-554", "BNG-550", "BNG-555"} <= got


def test_unused_shared_file_is_a_warning(tmp_path):
    tree = RouteTree.load(blog(tmp_path, **{"_data/unused.json": []}))
    w = [i for i in tree.issues if i.code == "BNG-559"]
    assert len(w) == 1 and w[0].severity == "warning" and tree.ok


def test_oversized_file_is_refused(tmp_path, monkeypatch):
    import plume.shared as shared_mod
    monkeypatch.setattr(shared_mod, "MAX_FILE_BYTES", 10)
    tree = RouteTree.load(blog(tmp_path))
    assert any(i.code == "BNG-558" and "limit" in i.message for i in tree.issues)


def test_shared_outside_an_app_is_a_clear_error(tmp_path):
    p = tmp_path / "solo.plume"
    p.write_text(plume('[posts]\ntype = "any"\nshared = "posts"\n', "{{ posts }}"))
    with pytest.raises(PlumeError, match="BNG-247"):
        Page.load(p)


def test_symlinked_data_folder_is_refused(tmp_path):
    real = app(tmp_path / "real", {"posts.json": POSTS})
    root = blog(tmp_path / "app")
    import shutil
    shutil.rmtree(root / "_data")
    (root / "_data").symlink_to(real, target_is_directory=True)
    assert any(i.code == "BNG-551" for i in RouteTree.load(root).issues)


# -- address state -------------------------------------------------------------

LIST = plume(
    '[page_no]\ntype = "int"\ninput = true\nquery = true\ndefault = 1\n\n'
    '[compact]\ntype = "bool?"\ninput = true\nquery = true\n\n'
    '[q]\ntype = "str"\ninput = true\nquery = true\ndefault = ""\n',
    'page {{ page_no }} compact={{ compact }} q={{ q }} <a href="/?page_no=2&amp;q=x">next</a>',
)


def test_query_inputs_read_the_address(tmp_path):
    tree = RouteTree.load(app(tmp_path, {"page.plume": LIST}))
    assert codes(tree) == []
    assert "page 1 compact=None q=" in tree.render("/")
    out = tree.render("/?page_no=3&compact=on&q=%3Cb%3E&ignored=1")
    assert "page 3 compact=True q=&lt;b&gt;" in out  # typed, and escaped like any other data


def test_query_reaches_layouts_and_partial_swaps(tmp_path):
    root = app(tmp_path, {
        "_layout.plume": plume('[q]\ntype = "str"\ninput = true\nquery = true\ndefault = ""\n',
                               '{% block nav %}nav q={{ q }}{% end %}{% block content %}{% end %}'),
        "page.plume": plume("", "home"),
        "a/page.plume": plume("", "a"),
    })
    tree = RouteTree.load(root)
    assert "nav q=hi" in tree.render("/a?q=hi")
    assert "nav q=hi" in tree.render("/a?q=hi", from_slot=0)  # the out-of-band nav sees the address too


def test_bad_query_value_is_a_400_class_error(tmp_path):
    tree = RouteTree.load(app(tmp_path, {"page.plume": LIST}))
    with pytest.raises(PlumeQueryError, match="page_no"):
        tree.render("/?page_no=two")
    with pytest.raises(PlumeQueryError):
        tree.render("/?compact=maybe")


@pytest.mark.parametrize("decl,code", [
    ('[f]\ntype = "list[str]"\ninput = true\nquery = true\ndefault = []\n', "BNG-244"),
    ('[f]\ntype = "int"\ninput = true\nquery = true\n', "BNG-245"),
    ('[f]\ntype = "int"\nvalue = 1\nquery = true\n', "BNG-242"),
    ('[f]\ntype = "int"\ninput = true\nquery = "yes"\ndefault = 1\n', "BNG-241"),
])
def test_query_declaration_rules(tmp_path, decl, code):
    tree = RouteTree.load(app(tmp_path, {"page.plume": plume(decl, "{{ f }}")}))
    assert code in {i.code for i in tree.issues}


def test_query_cannot_pick(tmp_path):
    root = blog(tmp_path)
    (root / "p/{slug}/page.plume").write_text(plume(
        POST_TYPES + '[slug]\ntype = "str"\ninput = true\nquery = true\ndefault = "a"\n\n[post]\ntype = "Post"\nshared = "posts"\npick = "slug"\n', "{{ post.title }}"))
    assert "BNG-243" in {i.code for i in RouteTree.load(root).issues}


def test_query_cannot_shadow_a_route_parameter(tmp_path):
    root = blog(tmp_path)
    (root / "p/{slug}/page.plume").write_text(plume('[slug]\ntype = "str"\ninput = true\nquery = true\ndefault = "a"\n', "{{ slug }}"))
    assert "BNG-590" in {i.code for i in RouteTree.load(root).issues}


def test_links_are_checked_against_query_inputs(tmp_path):
    good = RouteTree.load(app(tmp_path / "g", {"page.plume": LIST}))
    assert codes(good) == []
    bad_name = LIST.replace("?page_no=2", "?pagee=2")
    bad_value = LIST.replace("?page_no=2", "?page_no=two")
    for body, needle in ((bad_name, "no page or layout"), (bad_value, "not a valid int")):
        tree = RouteTree.load(app(tmp_path / needle[:3], {"page.plume": body}))
        msgs = [i.message for i in tree.check() if i.code == "BNG-523"]
        assert msgs and needle in msgs[0]


def test_region_refresh_keeps_declared_query_inputs_only(tmp_path):
    data = '[n]\ntype = "int"\ninput = true\nquery = true\ndefault = 1\n'
    layout = '{% block counter %}n={{ n }}{% end %}'
    source = plume(data, layout).replace("@data", 'regions = ["counter"]\n\n@data')
    tree = RouteTree.load(app(tmp_path, {"page.plume": source}))
    assert tree.ok, tree.issues
    address = "/?n=7&unrelated=private"
    assert tree.render_region_at(address, "counter") == "n=7"
    for html in (tree.render(address), tree.render_regions(address, ["counter"])):
        assert 'hx-get="/?n=7"' in html
        assert "n=7" in html and "private" not in html
    with pytest.raises(PlumeQueryError):
        tree.render_region_at("/?n=bad", "counter")

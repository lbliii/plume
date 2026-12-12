"""Route uniqueness under random folder trees.

A route tree is a set of folders. Whatever the shape, every discovered route must be
reachable exactly once: no repeated pattern, no repeated page file, one handler per
URL, one name per handler.

This pins the double-registration bug: when a parameter folder was kept twice during
discovery, its whole subtree produced every route twice. The generic "never crashes"
fuzz in test_routes.py could not see it, because a duplicated route does not raise.
The oracle here is independent of the code under test: the folders the generator wrote.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from plume.routes import RouteTree

_LAYOUT = '@plume 1\ntitle = "L"\n\n@layout\n<div>{% block content %}{% end %}</div>\n'

STATIC = ["a", "b", "docs", "x1", "new", "id", "slug"]
PARAMS = ["{id}", "{slug}", "{n}"]

Segments = tuple[str, ...]


def _page_text(segments: Segments) -> str:
    names = [s[1:-1] for s in segments if s.startswith("{")]
    data = "".join(f'[{n}]\ntype = "str"\ninput = true\n\n' for n in names)
    body = "".join("{{ " + n + " }}" for n in names) or "ok"
    return '@plume 1\ntitle = "T"\n' + (f"\n@data\n{data}" if data else "") + f"\n@layout\n<main>{body}</main>\n"


@st.composite
def trees(draw: st.DrawFn, *, one_param_per_folder: bool = True) -> tuple[set[Segments], set[Segments]]:
    """(folders that hold page.plume, folders that hold _layout.plume), as segment tuples.

    Folders are drawn from a small alphabet so static and parameter siblings, shared
    prefixes and nested layouts collide often. With one_param_per_folder the second
    parameter name under a parent is rewritten to the first (a folder with two is a
    separate, reported error: BNG-505).
    """
    segment = st.sampled_from(STATIC + PARAMS)
    folder = st.lists(segment, max_size=4).map(tuple)
    pages = set(draw(st.lists(folder, max_size=10)))
    layouts = set(draw(st.lists(folder, max_size=5)))
    if one_param_per_folder:
        chosen: dict[Segments, str] = {}

        def fix(path: Segments) -> Segments:
            out: list[str] = []
            for seg in path:
                if seg.startswith("{"):
                    seg = chosen.setdefault(tuple(out), seg)
                out.append(seg)
            return tuple(out)

        pages = {fix(p) for p in pages}
        layouts = {fix(p) for p in layouts}
    return pages, layouts


def _write(root: Path, pages: set[Segments], layouts: set[Segments]) -> None:
    for segs in pages:
        folder = root.joinpath(*segs)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "page.plume").write_text(_page_text(segs))
    for segs in layouts:
        folder = root.joinpath(*segs)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "_layout.plume").write_text(_LAYOUT)


def _pattern(segs: Segments) -> str:
    return "/" + "/".join(segs)


def _rel(segs: Segments, name: str) -> str:
    return "/".join((*segs, name))


@pytest.fixture
def make_tree(tmp_path_factory):
    roots: list[Path] = []

    def make(pages: set[Segments], layouts: set[Segments]) -> RouteTree:
        root = tmp_path_factory.mktemp("rt")
        roots.append(root)
        _write(root, pages, layouts)
        return RouteTree.load(root)

    yield make
    for r in roots:
        shutil.rmtree(r, ignore_errors=True)


@given(trees())
def test_every_route_is_discovered_exactly_once(make_tree, tree_spec) -> None:
    """The routes are exactly the folders that hold a page: none missing, none repeated."""
    pages, layouts = tree_spec
    tree = make_tree(pages, layouts)
    patterns = [r.pattern for r in tree.routes]
    files = [r.page for r in tree.routes]
    assert len(patterns) == len(set(patterns)), f"a route pattern was discovered twice: {sorted(patterns)}"
    assert len(files) == len(set(files)), f"a page file backs two routes: {sorted(files)}"
    assert set(patterns) == {_pattern(p) for p in pages}
    assert set(files) == {_rel(p, "page.plume") for p in pages}
    assert not [i for i in tree.issues if i.code in {"BNG-505", "BNG-518"}], [i.format() for i in tree.issues]


@given(trees())
def test_layout_chain_is_each_ancestor_layout_once_outermost_first(make_tree, tree_spec) -> None:
    pages, layouts = tree_spec
    tree = make_tree(pages, layouts)
    for route in tree.routes:
        want = tuple(_rel(route.segments[:i], "_layout.plume") for i in range(len(route.segments) + 1) if route.segments[:i] in layouts)
        assert route.layouts == want, (route.pattern, route.layouts, want)
        assert len(set(route.layouts)) == len(route.layouts)


@given(trees())
def test_every_url_has_one_handler_and_it_is_the_route_that_made_it(make_tree, tree_spec) -> None:
    """Static beats parameter; a fresh parameter value reaches its own route; URLs listed are unique."""
    pages, layouts = tree_spec
    tree = make_tree(pages, layouts)
    for route in tree.routes:
        url = route.url({p: "v-fresh" for p in route.params})  # never a static folder name
        got, params = tree.match(url)
        assert got is route, (url, got.pattern, route.pattern)
        assert set(params) == set(route.params)
    urls, _ = tree.urls()
    assert len(urls) == len(set(urls)), sorted(urls)
    for url in urls:
        tree.match(url)  # every listed URL is served by something


@given(trees(one_param_per_folder=False))
def test_two_parameter_folders_are_reported_and_still_never_duplicate_routes(make_tree, tree_spec) -> None:
    pages, layouts = tree_spec
    tree = make_tree(pages, layouts)
    patterns = [r.pattern for r in tree.routes]
    assert len(patterns) == len(set(patterns)), sorted(patterns)
    pages_seen = [r.page for r in tree.routes]
    assert len(pages_seen) == len(set(pages_seen))
    # a parent that holds two parameter folders is reported (BNG-505) and only one is walked
    parents_with_two = {p[:i] for p in pages | layouts for i in range(len(p)) if p[i].startswith("{") for q in (pages | layouts) if len(q) > i and q[:i] == p[:i] and q[i].startswith("{") and q[i] != p[i]}
    assert bool(parents_with_two) == any(i.code == "BNG-505" for i in tree.issues)


def test_duplicate_detector_notices_a_route_listed_twice(tmp_path) -> None:
    """The check itself must be able to fail: duplicate a discovered route and the uniqueness assertion trips."""
    _write(tmp_path, {("{id}",), ("{id}", "edit")}, set())
    tree = RouteTree.load(tmp_path)
    tree.routes.extend(list(tree.routes))  # the shape of the old bug: every route twice
    patterns = [r.pattern for r in tree.routes]
    assert len(patterns) != len(set(patterns))


# --- handler registration (needs Chirp installed; Plume itself does not) ---------


class _RecordingApp:
    """Stands in for chirp.App: records what the plugin registers."""

    def __init__(self) -> None:
        self.registered: list[tuple[str, str]] = []

    def add_loader(self, loader: object) -> None:
        """Desktop builds may register resource folders alongside HTTP routes."""

    def register_contract_check(self, fn) -> None:  # noqa: ANN001
        pass

    def route(self, path: str, *, name: str, **_: object):
        def deco(handler):  # noqa: ANN001
            self.registered.append((path, name))
            return handler

        return deco


@given(trees())
def test_each_route_registers_one_handler_with_its_own_path_and_name(make_tree, tree_spec) -> None:
    """Chirp keys handlers by name for url_for and contract checks: two routes must not share one."""
    pytest.importorskip("chirp")
    from plume.chirp_plugin import PlumeRoutes  # noqa: PLC0415

    pages, layouts = tree_spec
    tree = make_tree(pages, layouts)
    plugin = PlumeRoutes(tree.root)
    app = _RecordingApp()
    plugin.register(app, "/")
    paths = [p for p, _ in app.registered]
    names = [n for _, n in app.registered]
    assert len(paths) == len(set(paths)), sorted(paths)
    assert len(names) == len(set(names)), f"two routes share a handler name: {sorted(n for n in set(names) if names.count(n) > 1)}"
    assert len(app.registered) == len(tree.routes)

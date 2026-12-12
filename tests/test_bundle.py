"""Frozen-bundle packaging: what a bundle needs, where it lives at run time, and what start-up refuses.

The freeze itself (a real PyInstaller build served with the network off) is in test_frozen_bundle.py.
"""

import shutil
import sys
import tomllib
import warnings
from pathlib import Path

import pytest

from plume import bundle
from plume.bundle import PlumeBundleError, PlumeBundleWarning, classify, plan, resolve_root, verify_tree
from plume.cli import main
from plume.routes import RouteTree

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples" / "routes"
APPS = sorted(p.name for p in EXAMPLES.iterdir() if p.is_dir())


def make_app(tmp_path: Path) -> Path:
    """A copy of the store sample plus one file of every other kind a bundle must carry."""
    root = tmp_path / "shop"
    shutil.copytree(EXAMPLES / "store", root, ignore=shutil.ignore_patterns("__pycache__"))
    (root / "_components").mkdir()
    (root / "_components" / "card.plume").write_text("not parsed by the plan\n")
    (root / "_data").mkdir()
    (root / "_data" / "all.json").write_text("{}")
    (root / "_data" / "more.toml").write_text("a = 1\n")
    (root / "loaders.py").write_text("import sqlite3\nimport json\nfrom collections.abc import Mapping\nimport loaders_helper\nimport not_installed_anywhere_xyz\n")
    (root / "loaders_helper.py").write_text("X = 1\n")
    (root / "static").mkdir()
    (root / "static" / "app.css").write_text("body{color:red}")
    (root / "static" / "app.js").write_text("1")
    (root / "static" / "logo.png").write_bytes(b"\x89PNG")
    (root / ".DS_Store").write_bytes(b"x")
    (root / "__pycache__").mkdir()
    (root / "__pycache__" / "loaders.cpython-314.pyc").write_bytes(b"x")
    (root / ".hidden").mkdir()
    (root / ".hidden" / "a.json").write_text("{}")
    return root


@pytest.fixture
def frozen(monkeypatch, tmp_path):
    """Pretend this process is a PyInstaller app unpacked at tmp_path/bundle."""
    base = tmp_path / "bundle"
    base.mkdir()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(base), raising=False)
    return base.resolve()


# -- what a bundle carries -----------------------------------------------------


@pytest.mark.parametrize(
    "rel, kind",
    [
        ("page.plume", "page"),
        ("a/b/page.plume", "page"),
        ("_layout.plume", "layout"),
        ("a/_layout.plume", "layout"),
        ("_components/card.plume", "component"),
        ("a/_components/deep/card.plume", "component"),
        ("_data/posts.json", "data"),
        ("_data/posts.toml", "data"),
        ("posts.json", "data"),
        ("a/{id}/items.json", "data"),
        ("loaders.py", "loader"),
        ("static/app.css", "asset"),
        ("static/app.js", "asset"),
        ("img/logo.png", "asset"),
        ("fonts/x.woff2", "asset"),
        (".DS_Store", None),
        ("__pycache__/x.cpython-314.pyc", None),
        ("a/x.pyc", None),
        (".git/config", None),
        ("a/.hidden/x.json", None),
        ("page.plume~", None),
    ],
)
def test_every_file_kind_is_classified(rel, kind):
    assert classify(rel) == kind


def test_plan_lists_every_kind_and_skips_the_rest(tmp_path):
    p = plan(make_app(tmp_path))
    kinds = p.kinds
    assert kinds["layout"] == 1 and kinds["component"] == 1
    assert kinds["page"] >= 1 and kinds["loader"] == 2
    assert kinds["data"] >= 3  # the store's own JSON plus _data/*.json and *.toml
    assert kinds["asset"] == 3
    paths = {f.path for f in p.files}
    assert {"_components/card.plume", "_data/all.json", "_data/more.toml", "static/logo.png", "static/app.css"} <= paths
    assert not any(".DS_Store" in x or "__pycache__" in x or ".hidden" in x for x in paths)
    assert ".DS_Store" in p.skipped


def test_plan_names_where_each_file_lands_in_the_bundle(tmp_path):
    root = make_app(tmp_path)
    p = plan(root, dest="resources/app")
    data = dict(p.data_files())
    assert data[str(root.resolve() / "_data" / "all.json")] == "resources/app/_data"
    assert data[str(root.resolve() / "_layout.plume")] == "resources/app"
    args = p.pyinstaller_args()
    assert args[:4] == ["--collect-data", "plume", "--collect-submodules", "plume"]
    assert f"{root.resolve() / 'static' / 'app.css'}:resources/app/static" in args


def test_loader_imports_are_hidden_imports_because_loaders_ship_as_data(tmp_path):
    p = plan(make_app(tmp_path))
    assert {"sqlite3", "json", "collections.abc"} <= set(p.hidden_imports)
    assert "loaders_helper" not in p.hidden_imports  # a sibling file, bundled as data
    assert p.missing_modules == ("not_installed_anywhere_xyz",)


def test_a_loader_that_is_not_python_stops_the_plan(tmp_path):
    root = make_app(tmp_path)
    (root / "broken.py").write_text("def (:\n")
    with pytest.raises(PlumeBundleError, match=r"broken\.py"):
        plan(root)


def test_plan_refuses_what_is_not_an_app_folder(tmp_path):
    with pytest.raises(PlumeBundleError, match="not a folder"):
        plan(tmp_path / "nope")
    (tmp_path / "empty").mkdir()
    with pytest.raises(PlumeBundleError, match="no page.plume"):
        plan(tmp_path / "empty")


def test_a_symlinked_file_is_reported_and_not_bundled(tmp_path):
    root = make_app(tmp_path)
    (root / "link.json").symlink_to(tmp_path / "elsewhere.json")
    p = plan(root)
    assert "link.json" not in {f.path for f in p.files}
    assert any("link.json" in w for w in p.warnings)


@pytest.mark.parametrize("name", APPS)
def test_plan_covers_every_file_of_every_sample(name):
    p = plan(EXAMPLES / name)
    on_disk = {f.relative_to(EXAMPLES / name).as_posix() for f in (EXAMPLES / name).rglob("*") if f.is_file() and "__pycache__" not in f.parts}
    assert {f.path for f in p.files} == on_disk
    assert p.external == ()


def test_the_loader_tells_perch_the_folder_and_the_imports(tmp_path):
    from plume.chirp_plugin import PlumeLoader

    root = make_app(tmp_path)
    loader = PlumeLoader({}, root)
    assert loader.bundle_dirs() == (root.resolve(),)
    assert "sqlite3" in loader.bundle_hidden_imports()
    assert PlumeLoader({}).bundle_hidden_imports() == ()


# -- assets that need the network ----------------------------------------------

EXTERNAL = [
    ('<script defer src="https://cdn.example.com/a.js"></script>', "script"),
    ("<script src='//cdn.example.com/a.js'></script>", "script"),
    ('<link rel="stylesheet" href="https://fonts.example.com/x.css">', "link"),
    ('<link rel="preconnect" href="https://fonts.example.com">', "link"),
    ('<img alt="" src="https://img.example.com/a.png">', "img"),
    ("<style>@import url('https://fonts.example.com/x.css');</style>", "css"),
    ("<style>a{background:url(https://img.example.com/a.png)}</style>", "css"),
]
NOT_EXTERNAL = [
    '<a href="https://example.com/docs">outbound link</a>',
    '<link rel="canonical" href="https://example.com/">',
    '<script src="/static/a.js"></script>',
    "<style>a{background:url(/static/a.png)}</style>",
    "<style>a{background:url(data:image/png;base64,AAAA)}</style>",
]


def _app_with_layout(tmp_path: Path, markup: str) -> Path:
    root = make_app(tmp_path)
    layout = root / "_layout.plume"
    text = layout.read_text()
    layout.write_text(text + "\n" + markup + "\n")
    return root


@pytest.mark.parametrize("markup, tag", EXTERNAL)
def test_network_assets_are_found_with_their_line(tmp_path, markup, tag):
    refs = plan(_app_with_layout(tmp_path, markup)).external
    assert [r.tag for r in refs] == [tag]
    assert refs[0].file == "_layout.plume" and refs[0].line > 1
    assert "example.com" in refs[0].url


@pytest.mark.parametrize("markup", NOT_EXTERNAL)
def test_links_and_local_assets_are_not_network_assets(tmp_path, markup):
    assert plan(_app_with_layout(tmp_path, markup)).external == ()


def test_plume_bundle_command_fails_on_a_network_asset_unless_allowed(tmp_path, capsys):
    clean = tmp_path / "clean"
    shutil.copytree(EXAMPLES / "store", clean, ignore=shutil.ignore_patterns("__pycache__"))
    assert main(["bundle", str(clean)]) == 0
    assert "layout: 1" in capsys.readouterr().out
    dirty = tmp_path / "dirty"
    shutil.copytree(clean, dirty)
    (dirty / "_layout.plume").write_text((dirty / "_layout.plume").read_text() + '<script src="https://cdn.example.com/a.js"></script>')
    assert main(["bundle", str(dirty)]) == 1
    assert "no network" in capsys.readouterr().err
    assert main(["bundle", str(dirty), "--allow-external"]) == 0


def test_plume_bundle_command_prints_pyinstaller_flags(tmp_path, capsys):
    root = make_app(tmp_path)
    (root / "loaders.py").write_text("import sqlite3\n")
    assert main(["bundle", str(root), "--args", "--dest", "app"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "--add-data" in lines and "--hidden-import" in lines


def test_plume_bundle_command_fails_on_a_missing_loader_module(tmp_path, capsys):
    assert main(["bundle", str(make_app(tmp_path))]) == 1
    assert "not_installed_anywhere_xyz" in capsys.readouterr().err


# -- where the app folder is at run time --------------------------------------


def test_off_the_bundle_the_path_is_the_path(tmp_path):
    assert not bundle.is_frozen() and bundle.bundle_root() is None
    assert resolve_root("store") == Path("store")
    assert resolve_root(tmp_path) == tmp_path


def test_frozen_a_relative_path_is_read_from_the_bundle(frozen):
    (frozen / "tree").mkdir()
    assert bundle.is_frozen()
    assert resolve_root("tree") == frozen / "tree"


def test_frozen_an_absolute_path_inside_the_bundle_is_kept(frozen):
    (frozen / "tree").mkdir()
    assert resolve_root(frozen / "tree") == frozen / "tree"


def test_frozen_the_build_machines_copy_is_never_read(frozen, tmp_path):
    outside = tmp_path / "build-machine" / "tree"
    outside.mkdir(parents=True)
    (frozen / "tree").mkdir()
    assert resolve_root(outside) == frozen / "tree"  # same name inside the bundle, not the outside folder
    (frozen / "tree").rmdir()
    with pytest.raises(PlumeBundleError) as e:
        resolve_root(outside)  # the outside folder exists, and still is not used
    assert str(frozen / "tree") in str(e.value) and "resources" in str(e.value)


def test_frozen_a_missing_folder_says_where_it_looked(frozen):
    with pytest.raises(PlumeBundleError, match="not in this bundle"):
        resolve_root("tree")


# -- start-up --------------------------------------------------------------------


def test_off_the_bundle_start_up_checks_do_nothing(tmp_path):
    tree = RouteTree.load(make_app(tmp_path))
    first = next(iter(bundle.referenced_files(tree)))
    first.unlink()
    verify_tree(tree)  # a developer sees this with plume check; the bundle check is for frozen apps


def test_frozen_start_up_names_the_missing_data_file(frozen, tmp_path):
    shutil.copytree(EXAMPLES / "store", frozen / "store")
    tree = RouteTree.load(frozen / "store")
    files = bundle.referenced_files(tree)
    assert files, "the store sample reads JSON files"
    verify_tree(tree)
    files[0].unlink()
    with pytest.raises(PlumeBundleError) as e:
        verify_tree(tree)
    assert files[0].name in str(e.value) and "not in the bundle" in str(e.value)


def test_frozen_start_up_refuses_a_tree_with_errors(frozen):
    (frozen / "broken").mkdir()
    (frozen / "broken" / "page.plume").write_text("this is not a plume file\n")
    with pytest.raises(PlumeBundleError, match=r"1 problem|problem\(s\)"):
        verify_tree(RouteTree.load(frozen / "broken"))


def test_frozen_start_up_warns_about_a_network_asset(frozen):
    shutil.copytree(EXAMPLES / "store", frozen / "store")
    layout = frozen / "store" / "_layout.plume"
    layout.write_text(layout.read_text() + '<script src="https://cdn.example.com/a.js"></script>')
    with pytest.warns(PlumeBundleWarning, match="cdn.example.com"):
        verify_tree(RouteTree.load(frozen / "store"))
    layout.write_text(layout.read_text().replace('<script src="https://cdn.example.com/a.js"></script>', ""))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        verify_tree(RouteTree.load(frozen / "store"))


def test_frozen_route_app_reads_the_bundles_copy_and_serves_from_the_app(frozen, tmp_path):
    pytest.importorskip("chirp")
    pytest.importorskip("itsdangerous")
    from plume.chirp_plugin import route_app

    shutil.copytree(EXAMPLES / "store", frozen / "store")
    app = route_app(tmp_path / "somewhere-on-the-build-machine" / "store")
    assert app.config.managed_assets == "bundle"
    assert route_app("store", managed_assets="cdn").config.managed_assets == "cdn"  # an explicit choice wins


def test_frozen_route_app_without_the_folder_stops_at_start_up(frozen):
    pytest.importorskip("chirp")
    from plume.chirp_plugin import route_app

    with pytest.raises(PlumeBundleError, match="not in this bundle"):
        route_app("store")


def test_off_the_bundle_route_app_keeps_its_defaults():
    pytest.importorskip("chirp")
    from plume.chirp_plugin import route_app

    assert route_app(EXAMPLES / "store").config.managed_assets == "cdn"


# -- Plume's own files ---------------------------------------------------------------


def test_every_data_file_in_the_package_is_listed_for_wheels():
    """A browser script that is not in package-data is missing from the wheel, and so from a frozen app."""
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text())
    globs = cfg["tool"]["setuptools"]["package-data"]["plume"]
    package = ROOT / "src" / "plume"
    listed = {p.relative_to(package).as_posix() for g in globs for p in package.glob(g) if p.is_file()}
    shipped = {
        p.relative_to(package).as_posix()
        for p in package.rglob("*")
        if p.is_file() and p.suffix not in (".py", ".pyc") and "__pycache__" not in p.parts
    }
    assert shipped <= listed, f"add to [tool.setuptools.package-data] plume: {sorted(shipped - listed)}"


def test_pyinstaller_finds_plumes_hook():
    from plume._pyinstaller import get_hook_dirs

    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert cfg["project"]["entry-points"]["pyinstaller40"]["hook-dirs"] == "plume._pyinstaller:get_hook_dirs"
    (hook_dir,) = get_hook_dirs()
    text = (Path(hook_dir) / "hook-plume.py").read_text()
    assert 'collect_data_files("plume")' in text and 'collect_submodules("plume"' in text

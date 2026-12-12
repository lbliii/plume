"""Nested layouts that keep their page transitions (docs/design/nested-layouts.md).

A section layout (settings/_layout.plume, projects/{project}/_layout.plume) sits inside
the app shell. A click swaps the slot of the deepest layout both screens share: the
same file at the same depth, rendered with the same inputs.
"""

import asyncio
import re
from pathlib import Path

import pytest

from plume.routes import MAX_LAYOUT_DEPTH, RouteTree

APP = Path(__file__).resolve().parent.parent / "examples" / "nested" / "workspace"
DOCS = Path(__file__).resolve().parent.parent / "examples" / "routes" / "docs"
LAYOUT = '@plume 1\ntitle = "L"\n\n@layout\n<div class="chrome">{% block content %}{% end %}</div>\n'
PAGE = '@plume 1\ntitle = "T"\n\n@layout\n<main>x</main>\n'


def _tree(root: Path, files: dict[str, str]) -> RouteTree:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return RouteTree.load(root)


def _issues(tree: RouteTree, severity: str) -> set[str]:
    return {i.code for i in tree.check() if i.severity == severity}


# -- swap depth ------------------------------------------------------------

@pytest.mark.parametrize(("previous", "path", "depth"), [
    ("/settings", "/settings/team", 1),            # siblings in a section: only the section's slot
    ("/settings/team", "/settings/billing", 1),
    ("/settings/team", "/", 0),                    # leaving the section: the shell's slot
    ("/", "/settings/team", 0),                    # entering it
    ("/settings/team", "/projects/aurora/runs", 0),  # section to section
    ("/projects/aurora", "/projects/aurora/runs", 1),
    ("/projects/aurora/runs", "/projects/ember/runs", 0),  # same layout file, other parameter: re-render it
    ("/settings", "/settings", 1),
    (None, "/settings/team", None),                # unknown screen: full load
    ("/nowhere", "/settings/team", None),
])
def test_swap_lands_on_the_deepest_shared_layout(previous, path, depth):
    assert RouteTree.load(APP).swap_depth(path, previous) == depth


def test_no_shared_layout_means_full_load(tmp_path):
    tree = _tree(tmp_path, {"a/_layout.plume": LAYOUT, "a/page.plume": PAGE, "b/_layout.plume": LAYOUT, "b/page.plume": PAGE})
    assert tree.ok
    assert tree.swap_depth("/b", "/a") is None
    assert not tree.shared_depth("/b", 0, "/a")


def test_shared_depth_requires_every_level_above_to_stay():
    tree = RouteTree.load(APP)
    assert tree.shared_depth("/settings/team", 1, "/settings")
    assert tree.shared_depth("/settings/team", 0, "/settings")
    assert not tree.shared_depth("/projects/ember/runs", 1, "/projects/aurora/runs")
    assert tree.shared_depth("/projects/ember/runs", 0, "/projects/aurora/runs")


def test_parameter_layouts_in_docs_resend_on_section_change():
    tree = RouteTree.load(DOCS)
    urls, _ = tree.urls()
    deep = [u for u in urls if u.count("/") >= 2]
    a, b = deep[0], next(u for u in deep if u.split("/")[1] != deep[0].split("/")[1])
    assert tree.swap_depth(b, a) == 0


# -- what a swap sends -----------------------------------------------------

def test_sibling_swap_keeps_the_section_layout_and_refreshes_both_navs():
    tree = RouteTree.load(APP)
    part = tree.render("/settings/billing", from_slot=1)
    assert "<h1>Settings</h1>" not in part and ">Halo</a>" not in part and "Ultra plan" in part
    assert 'id="plume-nav-0" hx-swap-oob="true"' in part and 'id="plume-nav-1" hx-swap-oob="true"' in part
    assert re.search(r'href="/settings/billing" class="on"', part)
    assert part.startswith("<title>Billing")


def test_section_swap_sends_the_new_section_layout():
    part = RouteTree.load(APP).render("/projects/ember/runs", from_slot=0)
    assert "PROJECT-EMBER" in part and "PROJECT-AURORA" not in part and ">Halo</a>" not in part
    assert 'id="plume-slot-1"' in part and 'id="plume-nav-0" hx-swap-oob="true"' in part
    assert 'id="plume-nav-1" hx-swap-oob' not in part  # the project layout comes in whole, not out of band


def test_each_depth_has_its_own_transition_name():
    page = RouteTree.load(APP).render("/settings/team")
    names = re.findall(r"#plume-slot-(\d+)\{view-transition-name:plume-slot-(\d+)\}", page)
    assert names and all(a == b for a, b in names) and len({a for a, _ in names}) == MAX_LAYOUT_DEPTH
    assert ".plume-slot{view-transition-name" not in page  # one shared name breaks nested transitions
    assert 'data-plume-depth="0"' in page and 'data-plume-depth="1"' in page


# -- failure modes -----------------------------------------------------------

def test_layouts_nested_too_deep_is_an_error(tmp_path):
    files = {"page.plume": PAGE}
    folder = ""
    for i in range(MAX_LAYOUT_DEPTH + 1):
        files[f"{folder}_layout.plume"] = LAYOUT
        folder += f"l{i}/"
    files[f"{folder}page.plume"] = PAGE
    tree = _tree(tmp_path, files)
    assert "BNG-540" in {i.code for i in tree.issues}
    assert [i for i in tree.issues if i.code == "BNG-540"][0].file.count("/") == MAX_LAYOUT_DEPTH


def test_limit_depth_itself_is_fine(tmp_path):
    files = {}
    folder = ""
    for i in range(MAX_LAYOUT_DEPTH):
        files[f"{folder}_layout.plume"] = LAYOUT
        folder += f"l{i}/"
    files[f"{folder}page.plume"] = PAGE
    tree = _tree(tmp_path, files)
    assert tree.ok, [i.format() for i in tree.issues]
    url = "/" + "/".join(f"l{i}" for i in range(MAX_LAYOUT_DEPTH))
    assert tree.swap_depth(url, url) == MAX_LAYOUT_DEPTH - 1


def test_reserved_ids_are_an_error(tmp_path):
    bad = LAYOUT.replace('<div class="chrome">', '<div id="plume-slot-0">')
    tree = _tree(tmp_path, {"_layout.plume": bad, "page.plume": PAGE})
    assert "BNG-541" in {i.code for i in tree.issues}


def test_same_id_in_two_levels_warns_once(tmp_path):
    lay = LAYOUT.replace('<div class="chrome">', '<div id="side">')
    tree = _tree(tmp_path, {"_layout.plume": lay, "s/_layout.plume": lay, "s/page.plume": PAGE, "s/t/page.plume": PAGE})
    found = [i for i in tree.issues if i.code == "BNG-542"]
    assert len(found) == 1 and found[0].file == "s/_layout.plume"


def test_section_layout_without_slot_is_an_error(tmp_path):
    tree = _tree(tmp_path, {"_layout.plume": LAYOUT, "page.plume": PAGE, "s/_layout.plume": '@plume 1\ntitle = "S"\n\n@layout\n<nav>x</nav>\n', "s/page.plume": PAGE})
    assert "BNG-519" in {i.code for i in tree.issues}


def test_symlinked_section_cannot_make_a_layout_cycle(tmp_path):
    tree = _tree(tmp_path, {"_layout.plume": LAYOUT, "page.plume": PAGE, "s/_layout.plume": LAYOUT, "s/page.plume": PAGE})
    (tmp_path / "s" / "loop").symlink_to(tmp_path / "s", target_is_directory=True)
    tree = RouteTree.load(tmp_path)
    assert "BNG-502" in {i.code for i in tree.issues} and all(len(r.layouts) <= 2 for r in tree.routes)


def test_sample_checks_clean():
    tree = RouteTree.load(APP)
    assert [i.format() for i in tree.check()] == []


# -- through Chirp -----------------------------------------------------------

def _client_runs(requests):
    pytest.importorskip("chirp")
    pytest.importorskip("itsdangerous")
    from chirp.testing import TestClient

    from plume.chirp_plugin import route_app

    app = route_app(APP)

    async def run():
        async with TestClient(app) as client:
            out = []
            for path, headers in requests:
                r = await client.get(path, headers=headers)
                out.append((r.status, {k.lower(): v for k, v in r.headers}, r.text))
            return out

    return asyncio.run(run())


def _hx(target: int, current: str | None, **extra: str) -> dict[str, str]:
    h = {"HX-Request": "true", "HX-Boosted": "true", "HX-Target": f"plume-slot-{target}", **extra}
    if current:
        h["HX-Current-URL"] = "http://t" + current
    return h


def test_chirp_swaps_inside_the_section_and_retargets_out_of_it():
    sibling, out, deeper, tenant, unknown, restore = _client_runs([
        ("/settings/team", _hx(1, "/settings")),
        ("/", _hx(1, "/settings/team")),                       # sub-nav link to home: retarget to the shell
        ("/settings/billing", _hx(0, "/settings/team")),       # shell link inside settings: its own slot, no deeper
        ("/projects/ember/runs", _hx(1, "/projects/aurora/runs")),
        ("/settings/team", _hx(0, None)),
        ("/settings/team", _hx(1, "/settings", **{"HX-History-Restore-Request": "true"})),
    ])
    assert sibling[0] == 200 and "hx-retarget" not in sibling[1] and "<h1>Settings</h1>" not in sibling[2]
    assert out[0] == 200 and out[1]["hx-retarget"] == "#plume-slot-0" and "Pick a project" in out[2]
    assert out[1]["hx-reswap"].startswith("innerHTML transition:true")
    assert deeper[0] == 200 and "hx-retarget" not in deeper[1] and "<h1>Settings</h1>" in deeper[2]
    assert tenant[1]["hx-retarget"] == "#plume-slot-0" and "PROJECT-EMBER" in tenant[2] and "PROJECT-AURORA" not in tenant[2]
    assert unknown[1].get("hx-redirect") == "/settings/team"
    assert restore[0] == 200 and "<!doctype html>" in restore[2].lower()

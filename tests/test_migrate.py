"""Native routing, static builds, and editing the first converted app."""

import json
import shutil
from pathlib import Path

import pytest

from plume.cli import main
from plume.edit import assemble, review
from plume.journeys import journeys
from plume.migrate import migrate
from plume.routes import RouteTree

FIXTURE = Path(__file__).parent / "fixtures" / "gilded"


def test_gilded_route_plan_and_native_app(tmp_path, capsys):
    source = tmp_path / "prototype"
    shutil.copytree(FIXTURE, source)
    page = source / "website.plume"
    assert main(["migrate", str(page)]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["unresolved"] == ["start/evaluate"]
    assert plan["paths"]["home"] == "/"
    assert plan["paths"]["agents"] == "/product/agents"
    assert plan["paths"]["api"] == "/use-cases/api"
    assert plan["paths"]["enterprise"] == "/enterprise"
    app = tmp_path / "app"
    assert main(["migrate", str(page), "--out", str(app)]) == 1
    assert "Valley.html" in json.loads(capsys.readouterr().out)["error"]
    assert not app.exists()
    # The original artwork is supplied by the host. CI exercises the same allowlist with tiny files.
    policy = json.loads((source / "policy.json").read_text())
    for name in policy["files"]:
        if not (source / name).exists():
            (source / name).write_text("/* fixture */")
    assert main(["migrate", str(page), "--policy", str(source / "policy.json"), "--out", str(app)]) == 0
    routes = json.loads(capsys.readouterr().out)["paths"]
    tree = RouteTree.load(app)
    assert tree.check() == []
    assert len(routes) == 15 and set(tree.urls()[0]) == set(routes.values())
    assert routes["check"] == "/docs/check"
    assert 'href="/start#evaluate"' in tree.render("/docs/check")
    assert 'id="evaluate" data-route-tab' in tree.render("/start")
    assert 'href="/docs/installation#verify"' in tree.render("/")
    assert 'id="verify"' in tree.render("/docs/installation")
    assert 'href="#main"' in tree.render("/")
    assert 'href="/_site/Valley.html"' in tree.render("/")
    assert 'href="https://github.com/lbliii/furatena"' in tree.render("/")
    assert journeys(tree, goal="/docs/check")["clicks"] == 2
    static = tmp_path / "site"
    tree.build(static)
    for key, url in routes.items():
        html = (static / url.strip("/") / "index.html").read_text()
        assert html.count("data-page=") == 1 and f'data-page="{key}"' in html
        assert 'hx-boost="false"' in html
    assert (static / "_site/navigation.js").read_bytes() == (source / "navigation.js").read_bytes()
    assert not (static / "_site/pages.json").exists()


def simple(tmp_path):
    source = tmp_path / "example.plume"
    source.write_text("""@plume 1
title = "Site"
description = "Example"
@layout
<nav><a href="#intro">Start</a><a href='#about/faq'>Help</a></nav>
<main>
<section data-page="intro" data-title="Welcome"><code>href="#about"</code></section>
<section hidden data-page="about" data-title="FAQ"><h2 data-anchor="faq">About us</h2></section>
</main>
""")
    return source


def test_native_edit_cycle_and_scope(tmp_path):
    app = tmp_path / "app"
    migrate(simple(tmp_path), app, {"paths": {"about": "/company/about"}})
    tree = RouteTree.load(app)
    assert "href='/company/about#faq'" in tree.render("/")
    assert '<code>href="#about"</code>' in tree.render("/")
    assert '<meta name="description" content="Example">' in tree.render("/")
    edit = tmp_path / "single.plume-edit"
    assemble(app, edit)
    before = edit.read_bytes()
    edit.write_bytes(before.replace(b"About us", b"Our history"))
    result = review(app, edit)
    assert result["owners"] == ["_components/view_about.plume"]
    assert result["views"] == ["/company/about"]
    out = tmp_path / "candidate"
    review(app, edit, out, result["owners"], result["views"])
    assert "Our history" in RouteTree.load(out).render("/company/about")
    assert (app / ".public/routes.js").read_bytes() == (out / ".public/routes.js").read_bytes()
    edit.write_bytes(before.replace(b'id="faq"', b'id="renamed"'))
    with pytest.raises(ValueError, match="missing anchor"):
        review(app, edit)
    edit.write_bytes(before.replace(b"window.plumeRoutes", b"window.other"))
    with pytest.raises(ValueError, match="metadata"):
        review(app, edit)


@pytest.mark.parametrize(
    "policy",
    [
        {"paths": {"about": "/"}},
        {"paths": {"intro": "/a"}},
        {"paths": {"about": "/../x"}},
        {"paths": {"missing": "/x"}},
        {"prefixes": {"missing": "oops"}},
        {"files": ["../private.js"]},
        {"styles": ["unknown.css"]},
        {"tabs": {"about/faq": "missing"}},
        {"scripts": ["missing.js"]},
    ],
)
def test_invalid_route_plan_leaves_no_tree(tmp_path, policy):
    out = tmp_path / "out"
    with pytest.raises(ValueError):
        migrate(simple(tmp_path), out, policy)
    assert not out.exists()


def test_duplicate_anchor_and_ambiguous_root(tmp_path):
    source = simple(tmp_path)
    raw = source.read_text()
    source.write_text(raw.replace(" hidden", ""))
    with pytest.raises(ValueError, match="one initially"):
        migrate(source)
    source.write_text(raw.replace("About us", '<i id="faq"></i>'))
    with pytest.raises(ValueError, match="Duplicate id"):
        migrate(source, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_only_declared_public_files_ship(tmp_path):
    source = simple(tmp_path)
    app = tmp_path / "app"
    private = tmp_path / "private.js"
    private.write_text("unlisted")
    (tmp_path / "app.js").symlink_to(private)
    with pytest.raises(ValueError, match="Symlink"):
        migrate(source, app, {"files": ["app.js"]})
    migrate(source, app)
    (app / ".public/spare.js").write_text("ignored")
    tree = RouteTree.load(app)
    assert set(tree.site.assets) == {"/_site/routes.js"}
    (app / ".plume-site.json").write_text('{"files":["../private.js"],"version":1,"scripts":[],"styles":[]}')
    assert not RouteTree.load(app).ok


def test_hosted_page_and_public_files(tmp_path):
    import asyncio

    httpx = pytest.importorskip("httpx")
    pytest.importorskip("chirp")
    from plume.chirp_plugin import route_app

    app = tmp_path / "app"
    migrate(simple(tmp_path), app)
    server = route_app(app)
    server.freeze()

    async def exercise():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=server), base_url="http://test"
        ) as client:
            assert (await client.get("/about")).status_code == 200
            response = await client.get("/_site/routes.js")
            assert response.status_code == 200 and "text/javascript" in response.headers["content-type"]
            assert (await client.get("/_site/private.js")).status_code == 404
            assert (await client.get("/unknown")).status_code == 404

    asyncio.run(exercise())

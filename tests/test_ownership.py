import json
import shutil
from pathlib import Path

import pytest

from plume.cli import main
from plume.migrate import migrate
from plume.ownership import html_report, infer
from plume.roundtrip import snapshot
from plume.site import SITE


def demo(tmp_path, css, js):
    src = tmp_path / "demo.plume"
    src.write_text("""@plume 1
title = "Owner demo"
@layout
<nav><a href="#one">One</a><a href="#two">Two</a></nav>
<main>
<section data-page="one" data-title="One"><b class="badge common">A</b></section>
<section hidden data-page="two" data-title="Two"><a class="other common">B</a></section>
</main>
""")
    root = tmp_path / "source"
    (tmp_path / "x.css").write_text(css)
    (tmp_path / "x.js").write_text(js)
    migrate(src, root, {"files": ["x.css", "x.js"], "styles": ["x.css"], "scripts": ["x.js"]})
    return root


def test_cli_infers_anonymous_modules_and_preserves_sources(tmp_path, capsys):
    app = demo(
        tmp_path,
        "@media(max-width:600px){.badge:hover,.badge .common {color:red}}",
        'function open(){document.querySelector(".badge").focus()} window.addEventListener("click",()=>{ if(!document.querySelector("dialog"))open() })',
    )
    initial = snapshot(app)
    result = infer(app)
    assert result["owners"] == {"x.css": ["_components/view_one.plume"]}
    assert result["assets"][-1]["status"] == "script-review"
    assert result["assets"][-1]["units"][1]["guards"] == 1
    assert result == infer(app)
    out = tmp_path / "out"
    assert main(["owners", str(app), "--out", str(out), "--include-scripts", "--json"]) == 0
    projected = json.loads(capsys.readouterr().out)
    assert projected["assets"][0]["routes"] == ["/"]
    assert projected["owners"] == json.loads((out / SITE).read_text())["delivery"]["owners"]
    assert projected["owners"]["x.js"] == projected["owners"]["x.css"]
    assert snapshot(app) == initial
    assert {k for k, v in snapshot(out).items() if initial[k] != v} == {SITE}
    assert not infer(out)["owners"]
    assert main(["owners", str(app), "--out", str(out)]) == 1
    with pytest.raises(ValueError, match="outside"):
        infer(app, out=app / "stage")
    assert main(["owners", str(app), "--html"]) == 0
    assert "Component ownership" in capsys.readouterr().out
    assert "</script><script>" not in html_report({"error": "</script><script>"})


@pytest.mark.parametrize(
    "css,script",
    [
        (".common{color:red}", 'document.querySelector(".common")'),
        (".badge,body{color:red}", 'document.querySelector(".badge"); alert("global")'),
        (".other,.badge{color:red}", 'const s=".badge";document.querySelector(s)'),
        ("body:has(.badge){color:red}", 'document.querySelector(".badge,button")'),
        (".badge{color:red} @font-face{src:url(x)}", 'document.querySelector(".badge"); window.foo = 1'),
        (".badge:not(.other){}", "/* .badge */ if ("),
        (".missing{color:red}", 'if(!document.querySelector(".badge"))document.querySelector("dialog")'),
    ],
)
def test_ambiguous_or_global_assets_stay_shared(tmp_path, css, script):
    app = demo(tmp_path, css, script)
    assert not infer(app, include_scripts=True)["owners"]


def test_explicit_policy_wins(tmp_path):
    app = demo(tmp_path, ".badge {color:blue}", "// script")
    config = json.loads((app / SITE).read_text())
    config["delivery"] = {"owners": {"x.css": ["_components/view_two.plume"]}}
    (app / SITE).write_text(json.dumps(config))
    result = infer(app, out=tmp_path / "out")
    assert result["assets"][0]["status"] == "declared"
    assert snapshot(tmp_path / "out") == snapshot(app)


def test_gilded_without_owner_labels(tmp_path):
    src = tmp_path / "src"
    shutil.copytree(Path(__file__).parent / "fixtures/gilded", src)
    policy = json.loads((src / "policy.json").read_text())
    for name in policy["files"]:
        if not (src / name).exists():
            (src / name).write_text("/* fixture */")
    (src / "unrelated.css").write_text(".reading p,.side .label{display:block}.guideMenu{display:none}")
    js = (src / "navigation.js").read_text()
    a = js.index('for (const el of all(".guideMenu")) {')
    b = js.index("const catalog =", a)
    c = js.index("function collapseGuide()")
    d = js.index("finder.addEventListener", c)
    (src / "second.js").write_text(js[a:b] + js[c:d])
    (src / "navigation.js").write_text(js[:a] + js[b:c] + js[d:])
    policy["files"] += ["unrelated.css", "second.js"]
    policy["styles"].append("unrelated.css")
    policy["scripts"].append("second.js")
    app = tmp_path / "app"
    migrate(src / "website.plume", app, policy)
    result = infer(app, include_scripts=True)
    assert result["owners"] == {n: ["_components/views_guides.plume"] for n in ["unrelated.css", "second.js"]}
    assert result["assets"][-1]["routes"] == ["/docs/check", "/docs/installation", "/docs/quickstart"]


def test_runtime_marker_is_not_exclusive(tmp_path):
    app = demo(tmp_path, ".badge{color:red}", 'document.body.classList.add("badge")')
    assert infer(app, include_scripts=True)["owners"] == {}


def test_cross_script_calls_keep_global_implementation(tmp_path):
    app = demo(
        tmp_path, ".common{color:red}", 'function openBadge(){document.querySelector(".badge").focus()}'
    )
    with (app / ".public/routes.js").open("a") as f:
        f.write("\nopenBadge()")
    result = infer(app, include_scripts=True)
    assert "cross-script-reference" in result["assets"][-1]["reasons"]
    assert result["owners"] == {}

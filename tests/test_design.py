"""The design inventory reads the same definitions the application ships."""

import json

import pytest
from conftest import doc

from plume.cli import main
from plume.design import inventory


def put(root, name, source):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")
    return path


def test_manifest_and_transitive_components(tmp_path, capsys):
    put(
        tmp_path,
        ".plume-site.json",
        json.dumps(
            {
                "version": 1,
                "routes": {"home": "/"},
                "files": ["skin.css", "mock.css"],
                "styles": ["skin.css"],
                "scripts": [],
            }
        ),
    )
    put(tmp_path, ".public/mock.css", ".test { color: #bad }")
    put(tmp_path, ".public/skin.css", ":root { --ink: #aaa } .badge { color:var(--ink) }")
    put(tmp_path, "prototype.css", "p { color:#ccc }")
    put(
        tmp_path,
        "_components/badge.plume",
        doc(
            layout=(
                '{% def badge(label: str, tone: str = "quiet") %}\n'
                '<span class="badge">{{ label }}</span>{% end %}'
            )
        ),
    )
    put(
        tmp_path, "_components/card.plume", doc(layout=('{% def card() %}{{ badge("Verified") }}{% end %}'))
    )
    put(tmp_path, "page.plume", doc())
    put(tmp_path, "receipts/page.plume", doc(layout="{{ card() }}"))
    put(tmp_path, "loaders.py", "raise AssertionError('do not run application code')")
    result = inventory(tmp_path)
    assert result["errors"] == result["findings"] == []
    assert [f for f in result["files"] if f.endswith(".css")] == [".public/skin.css"]
    badge = next(c for c in result["components"] if c["name"] == "badge")
    assert badge["params"] == [
        {"name": "label", "type": "str", "required": True},
        {"name": "tone", "type": "str", "required": False},
    ]
    assert badge["line"] == 5
    assert badge["examples"] == [{"file": "_components/card.plume", "line": 5}]
    assert badge["pages"] == ["receipts/page.plume"]
    assert result["tokens"][0]["definitions"][0]["value"] == "#aaa"
    assert result["tokens"][0]["candidate_pages"] == ["receipts/page.plume"]
    assert main(["design", str(tmp_path), "--focus", "badge"]) == 0
    assert "badge(label: str, tone: str = …)" in capsys.readouterr().out
    assert main(["design", str(tmp_path), "--focus=--ink", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["tokens"] == result["tokens"] and not report["components"]
    with pytest.raises(ValueError):
        inventory(tmp_path, baseline=report)


def test_hosted_views_and_kida_aliases(tmp_path):
    put(tmp_path, "views/composer.plume", doc(data='[face]\ntype = "str"\ninput = true'))
    for directory in ("pages", "prototype"):
        put(
            tmp_path,
            directory + "/_components/id.html",
            "{% def picker(account=none) %}{% slot %}{% end %}",
        )
    put(
        tmp_path,
        "pages/_layout.html",
        '{% from "_components/id.html" import picker as choose %}\n{% call choose() %}Face{% end %}',
    )
    put(tmp_path, "pages/page.html", "<p>Home</p>")
    put(tmp_path, "pages/scene/page.html", '{% import "_components/id.html" as ui %}{{ ui.picker() }}')
    result = inventory(tmp_path)
    assert not result["errors"]
    picker, other, composer = result["components"]
    assert composer["params"] == [{"name": "face", "type": "str", "required": True}]
    assert picker["pages"] == ["pages/page.html", "pages/scene/page.html"]
    assert picker["examples"] == [
        {"file": "pages/_layout.html", "line": 2},
        {"file": "pages/scene/page.html", "line": 1},
    ]
    assert not other["examples"] and not other["pages"]


def test_modes_fallbacks_and_scoped_queries(tmp_path):
    put(
        tmp_path,
        "skin.css",
        """/* .unused { color:#999 } */
:root { --ink: #abc; --text:var(--ink) }
@media (width < 600px) {
  [data-theme=dark] { --ink: rgb(1 2 3); }
  @container card (width < 400px) {
    .row { color:var(--text); background:url(#abc); content: "#fff";
           & strong { border:1px solid var(--missing) } }
  }
}
a { color:var(--external, #aaa) }
""",
    )
    result = inventory(tmp_path)
    tokens = {t["name"]: t for t in result["tokens"]}
    assert not result["errors"]
    assert len(tokens["--ink"]["definitions"]) == 2
    assert tokens["--ink"]["references"][0]["property"] == "--text"
    assert tokens["--external"]["references"][0]["fallback"]
    stroke, missing = result["findings"]
    assert stroke["code"] == "literal-stroke" and stroke["value"] == "1px"
    assert missing["code"] == "unresolved-token" and missing["value"] == "--missing"
    assert missing["conditions"] == [q["query"] for q in result["queries"]]
    assert missing["selector"] == ".row & strong"


def test_receipt_colors_and_inline_styles(tmp_path):
    put(tmp_path, "static/tokens.css", ":root { --pass:#7ec8a3; --fail:#c47a7a }")
    put(
        tmp_path,
        "static/receipts.css",
        '.status[data-state="verified"] { color:#b6d8bf }\n.status[data-state="invalid"] { color: #f1bd9b }',
    )
    put(
        tmp_path,
        "page.plume",
        doc(layout='<style>\n.x { color: hsl(10 30% 50%) }\n</style>\n<div style="color:#fff">Test</div>'),
    )
    result = inventory(tmp_path)
    assert not result["errors"]
    assert [(f["value"], f["line"]) for f in result["findings"]] == [
        ("hsl(10 30% 50%)", 6),
        ("#fff", 8),
        ("#b6d8bf", 1),
        ("#f1bd9b", 2),
    ]
    assert all(f["code"] == "literal-color" for f in result["findings"])


def test_regression_gate_ignores_line_shifts_but_counts_copies(tmp_path, capsys):
    css = ".row {color: #abc}"
    file = put(tmp_path, "app.css", css)
    cmd = ["design", str(tmp_path), "--json"]
    assert main(cmd) == 0
    before = capsys.readouterr().out
    baseline = put(tmp_path, "baseline.json", before)
    assert main(cmd + ["--check"]) == 1
    assert capsys.readouterr().out == before
    cmd += ["--baseline", str(baseline), "--check"]
    file.write_text("\n" + css)
    assert main(cmd) == 0
    assert not json.loads(capsys.readouterr().out)["findings"][0]["new"]
    file.write_text(css + "\n" + css)
    assert main(cmd) == 1
    assert [f["new"] for f in json.loads(capsys.readouterr().out)["findings"]] == [False, True]
    file.write_text(".row {color: #def}")
    assert main(cmd) == 1
    assert main(cmd + ["--include", "app.css"]) == 2
    baseline.write_text("{}")
    assert main(cmd) == 2


@pytest.mark.parametrize(
    "file,source",
    [
        ("page.plume", "broken"),
        ("page.html", "{% if %}"),
        ("app.css", ".x { bad }"),
    ],
)
def test_incomplete_scan_is_never_clean(tmp_path, capsys, file, source):
    put(tmp_path, file, source)
    assert main(["design", str(tmp_path), "--check", "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["errors"][0]["file"] == file


def test_scoped_sources_and_symlinks(tmp_path):
    put(tmp_path, "app/static/styles.css", "body { color: var(--ink) }")
    put(tmp_path, "app/static/tokens.css", ":root { --ink:#abc }")
    put(tmp_path, "app/mock.css", "a { color:#bad }")
    (tmp_path / "app/link").symlink_to(tmp_path / "app/static", target_is_directory=True)
    r = inventory(tmp_path / "app", include=["static", "static/tokens.css"])
    assert len(r["files"]) == 2 and not r["findings"]
    for rel in ["../app", "link/styles.css", "missing"]:
        with pytest.raises(ValueError):
            inventory(tmp_path / "app", include=[rel])


def test_token_alias_candidates_respect_static_markers_and_layouts(tmp_path):
    put(
        tmp_path,
        "skin.css",
        """
:root { --ink:#123; --text:var(--ink) }
.title:not(.disabled) { color:var(--text) }
#receipt { color:#b6d8bf }
""",
    )
    put(tmp_path, "page.plume", doc(layout='<div class="disabled"></div>'))
    put(tmp_path, "account/_layout.plume", doc(layout='<h1 class="title">Account</h1>'))
    put(tmp_path, "account/page.plume", doc(layout='<div id="receipt"></div>'))
    put(tmp_path, "account/edit/page.plume", doc())
    result = inventory(tmp_path)
    for token in result["tokens"]:
        assert token["candidate_pages"] == ["account/edit/page.plume", "account/page.plume"]
    (finding,) = result["findings"]
    assert finding["candidate_pages"] == ["account/page.plume"]


def test_design_categories_and_protected_values(tmp_path):
    put(
        tmp_path,
        "app.css",
        """
@font-face { font-family: 'Heading'; font-weight: 600; src: url(type.woff2); }
:root { --pad: .6rem; --ink: #123; --stroke: 1px; --shadow: 0 1px 2px #333; }
button {
    margin: 0 auto; padding: var(--pad); border: var(--stroke) solid transparent;
    color: var(--override, red); opacity: 1; box-shadow: var(--shadow);
    width: 100%; height: auto; font: inherit; line-height: 1;
}
@media (width < 60rem) {
    .bad {
        margin-block: calc(var(--pad) + 2px); font: 600 12px/1.4 Georgia, serif;
        letter-spacing:-.03em; border:1px solid red; border-radius:50%;
        min-height: 2.75rem; inline-size: 44px; opacity:.6; z-index: 20;
        text-shadow: 0 2px 0 currentColor; transition: opacity .2s ease-out;
    }
}
""",
    )
    result = inventory(tmp_path)
    assert result["errors"] == []
    assert all(f["selector"] == ".bad" for f in result["findings"])
    assert {f["code"]: f["value"] for f in result["findings"]} == {
        "literal-space": "2px",
        "literal-type-size": "12px",
        "literal-weight": "600",
        "literal-leading": "1.4",
        "literal-family": "Georgia, serif",
        "literal-tracking": "-.03em",
        "literal-stroke": "1px",
        "literal-color": "red",
        "literal-radius": "50%",
        "literal-minimum": "2.75rem",
        "literal-size": "44px",
        "literal-opacity": ".6",
        "literal-layer": "20",
        "literal-shadow": "2px",
        "literal-duration": ".2s",
        "literal-easing": "ease-out",
    }


def test_app_sources_dynamic_positions_and_literal_gate(tmp_path, capsys):
    project = put(tmp_path, "pyproject.toml", '[tool.plume.design]\ninclude = ["pages", "static"]')
    put(tmp_path, "design/old.css", "button { padding: 2px }")
    put(tmp_path, "pages/page.html", '<b style="--x: {{ left }}%; --y: {{ top }}%"></b>')
    put(tmp_path, "static/sky.css", ".orb { left:var(--x); top:var(--y); color:var(--host) }")
    args = ["design", str(tmp_path)]
    assert main(args + ["--check-literals"]) == 0
    assert "--host" in capsys.readouterr().out
    assert main(args + ["--check"]) == 1
    assert [f["value"] for f in inventory(tmp_path)["findings"]] == ["--host"]
    assert main(args + ["--include", "design", "--check-literals"]) == 1
    project.write_text('[tool.plume.design]\ninclude = ["../app"]')
    assert main(args + ["--check"]) == 2
    project.write_text("[tool.plume.design]\ninclude = []")
    assert main(args + ["--check"]) == 2


def test_shipped_motion_can_be_themed():
    from pathlib import Path

    report = inventory(Path(__file__).parents[1] / "src/plume/runtime")
    assert not report["findings"] and not report["errors"]
    assert "--plume-duration-lift" in {token["name"] for token in report["tokens"]}


def test_alias_cannot_redefine_itself(tmp_path):
    put(tmp_path, "scale.css", ":root { --z-10: 10; }")
    put(tmp_path, "theme.css", ":root { --z-10: var(--z-10); --outline:var(--z-10) }")
    (bad,) = inventory(tmp_path)["findings"]
    assert (bad["code"], bad["file"], bad["value"]) == ("self-reference", "theme.css", "--z-10")


def test_review_evidence_and_opt_in_gate(tmp_path, capsys):
    css = """:root { --sm: 1rem; --lg: 2rem; --heading: var(--sm); --ink: #123; --fill: #abc }
.list { gap: var(--sm) }
.list { gap: var(--lg) }
.btn--buy { color: var(--ink) }
.btn[data-variant="buy"] { color: var(--fill) }
.btn:hover { color: var(--ink) }
main h1 { font-size: var(--heading) }
main h2 { font-size: var(--lg) }
"""
    path = put(tmp_path, "site.css", css)
    put(tmp_path, "page.plume", doc(layout='<button class="btn btn--buy">Buy</button>'))
    report = inventory(tmp_path)
    assert report["errors"] == report["findings"] == []
    gap, variant, state, heading = report["reviews"]
    assert (gap["code"], gap["line"], gap["related"]["line"]) == ("inconsistent-spacing", 3, 2)
    assert variant["code"] == "competing-variant"
    assert variant["candidate_pages"] == state["candidate_pages"] == ["page.plume"]
    assert state["code"] == "missing-state"
    assert (heading["code"], heading["related"]["value"]) == ("inverted-hierarchy", "var(--heading)")
    cmd = ["design", str(tmp_path)]
    assert main(cmd + ["--check"]) == 0
    assert main(cmd + ["--review", "--check-literals"]) == 0
    assert main(cmd + ["--review"]) == 0
    assert main(cmd + ["--review", "--check"]) == 1
    assert "vs .list = var(--sm) at site.css:2" in capsys.readouterr().out
    baseline = put(tmp_path, "old.json", json.dumps(report))
    check = cmd + ["--review", "--check", "--baseline", str(baseline)]
    path.write_text("\n" + css)
    assert main(check) == 0
    path.write_text(css.replace("gap: var(--sm)", "gap: var(--heading)"))
    assert main(check + ["--json"]) == 1
    result = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert [r["code"] for r in result["reviews"] if r["new"]] == ["inconsistent-spacing"]


def test_review_avoids_intentional_differences(tmp_path):
    put(
        tmp_path,
        "app.css",
        """
        :root { --pad: .25rem; --gap: var(--pad) }
        .list { gap: var(--pad); gap: var(--gap) }
        .list { gap: var(--pad) }
        .list, :is(.items, .cards) { gap: 0 }
        @media (width < 600px) { .list { gap: 0 } }
        @container sidebar (width < 600px) { .list { gap: 0 } }
        @layer utilities { .list { gap: 0 } }
        .btn { color: blue; &:hover { color: red } &:focus-visible { outline: solid } }
        .btn--buy:hover { background: red }
        .btn--quiet { background: blue }
        .btn--buy { background: red }
        :disabled { opacity: .6 }
        h1 { font-size: 16px }
        h2 { font-size: 2rem }
        .card h3 { font-size: 24px }
        .field:focus { outline: none; box-shadow: var(--ring) }
        .link:focus { outline: none }
        .link:focus-visible { outline: solid }
        @keyframes bounce { from { margin: 1px } to { margin: 2px } }
        """,
    )
    put(tmp_path, "page.html", '<button disabled class="btn btn--buy">Buy</button>')
    assert not inventory(tmp_path)["reviews"]


def test_review_missing_states_and_nested_selectors(tmp_path):
    put(tmp_path, "page.html", '<button class="btn" disabled aria-busy="true">Wait</button>')
    css = """.btn { background: red; &:focus-visible { outline: none; outline-offset: 0 } }
.btn:hover { background: black }
"""
    path = put(tmp_path, "site.css", css)
    rows = inventory(tmp_path)["reviews"]
    assert [(r["property"], r["file"]) for r in rows] == [
        ("disabled", "page.html"),
        ("aria-busy", "page.html"),
        ("outline", "site.css"),
    ]
    path.write_text(
        css
        + """
        .btn:disabled, .btn[aria-busy=true] { opacity: .5 }
        .btn:focus-visible { box-shadow: var(--ring) }
    """
    )
    assert not inventory(tmp_path)["reviews"]


def test_matching_named_variants_and_distinct_states(tmp_path):
    put(
        tmp_path,
        "site.css",
        """
        .pill--a { background: blue; color: white }
        .pill--b { color: white; background: blue }
        .pill--c { color: white; background: blue; border-radius: 0 }
        .pill--d { color: white }
        .pill--e { color: white }
        .pill--f, .pill--g { color: white; background: blue }
        @media print { .pill--h { background: blue; color: white } }
        """,
    )
    (review,) = inventory(tmp_path)["reviews"]
    assert review["code"] == "competing-variant"
    assert (review["selector"], review["related"]["selector"]) == (".pill--b", ".pill--a")


def test_one_off_token_needs_a_reused_peer_in_its_own_scale(tmp_path):
    put(
        tmp_path,
        "base.css",
        """
        :root { --gap: 1rem; --card: .97rem; --copy: .975rem; --small: .25rem; --fine: .19rem }
        .row { gap: var(--gap); padding: var(--small) }
        .grid { padding: var(--gap); gap: var(--small) }
        .card { padding: var(--card); font-size: var(--copy); margin: var(--fine) }
        @media print { :root { --press: .97rem } .card { gap: var(--press) } }
        .feature { --local: .97rem; gap: var(--local) }
        """,
    )
    put(tmp_path, "other.css", ":root { --other: .97rem } .item { gap: var(--other) }")
    put(tmp_path, "page.html", '<div class="card"></div>')
    report = inventory(tmp_path)
    (issue,) = report["reviews"]
    assert issue["code"] == "one-off-token"
    assert issue["selector"] == ".card" and issue["related"]["property"] == "--gap"
    assert issue["candidate_pages"] == ["page.html"]
    assert not inventory(tmp_path, baseline=report)["reviews"][0]["new"]


def test_multiple_containers_changing_a_component_are_reviewable(tmp_path):
    put(tmp_path, "base.css", ".btn { padding: 1rem }")
    path = put(
        tmp_path,
        "page.css",
        """
        .nav .btn { padding: .5rem }
        .toolbar--compact .btn { padding: .5rem }
        .is-active .btn { padding: .5rem }
        .menu .btn, .menu a { padding: .5rem }
        .aside .btn { padding: 1rem }
        @media print { .article .btn { padding: .5rem } }
        """,
    )
    assert not inventory(tmp_path)["reviews"]
    path.write_text(path.read_text() + ".article .btn { padding: .6rem }")
    first, second = inventory(tmp_path)["reviews"]
    assert first["selector"] == ".nav .btn" and second["selector"] == ".article .btn"
    assert first["code"] == second["code"] == "component-override"
    assert first["related"]["file"] == "base.css"


def test_motion_timing_comparison_respects_seconds_and_the_distance_limit(tmp_path):
    put(
        tmp_path,
        "motion.css",
        """
        :root { --settle: .3s; --panel: 315ms; --loop: 325ms }
        .menu { transition: opacity var(--settle) ease }
        .notice { animation-duration: var(--settle) }
        .panel { transition-duration: var(--panel) }
        .spinner { animation: turn var(--loop) infinite }
        """,
    )
    (review,) = inventory(tmp_path)["reviews"]
    assert review["selector"] == ".panel"
    assert review["related"]["property"] == "--settle"

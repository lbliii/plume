"""CSS is the source of truth even when the same token has multiple meanings."""

import json

import pytest

from plume.cli import main
from plume.css import Stylesheet, load


def test_ordered_nested_rules_references_and_states():
    css = """@import url('base.css') layer(base);
    @layer brand { :root { --brand: #036; --link:var(--brand); }
        @media (width > 10em) {
            .btn, .external { &:is(:hover, :focus-visible)[aria-pressed=true] {
                color: var(--local, var(--link)); color: var(--brand) !important;
                content: "var(--fake)";
            } }
        }
    }"""
    sheet = Stylesheet({"demo.css": css})
    report = sheet.report()
    assert report["format"] == "plume.css/1"
    nodes = report["nodes"]
    assert nodes[0]["at_rule"] == "import"
    assert "--fake" not in report["tokens"]
    assert sheet.compile() == {"demo.css": css}
    link, direct, fallback = sheet.impact("--brand")["consumers"]
    assert link["property"] == "--link"
    assert direct["important"]
    assert fallback["via"] == ("--brand", "--link")
    assert fallback["conditions"] == ("@layer brand", "@media (width > 10em)")
    assert fallback["selectors"][0] == ".btn, .external"
    assert fallback["states"] == ["aria-pressed", "focus-visible", "hover"]
    assert fallback["references"][0] == {"name": "--local", "fallback": True}
    assert nodes[fallback["parent"]]["kind"] == "qualified-rule"
    assert sheet.impact("--local")["definitions"] == []


def test_only_the_selected_definition_changes():
    raw = "/* é */\r\n:root{--ink: black}\r\n.dark{--ink: /* old */ rgb(1 2 3) !important;}"
    sheet = Stylesheet({"a.css": raw})
    with pytest.raises(ValueError, match="--at"):
        sheet.replace("--ink", "pink")
    _, dark = sheet.impact("--ink")["definitions"]
    changed = sheet.replace("--ink", "var(--paper)", at=dark["at"])
    assert sheet.compile()["a.css"] == raw
    assert changed.compile()["a.css"] == raw.replace("rgb(1 2 3)", "var(--paper)")
    assert changed.impact("--paper")["consumers"][0]["important"]
    assert changed.snapshot() != sheet.snapshot()


@pytest.mark.parametrize(
    "value",
    [
        "",
        "red; color:blue",
        "x}",
        "red !important",
        "var(--ink)",
        "var(--other",
        "/*",
        "/* just a comment */",
        "x)",
        "url(foo bar)",
        "var(abc)",
        "var(--other xx)",
    ],
)
def test_invalid_edit_never_compiles(value):
    with pytest.raises(ValueError):
        Stylesheet({"a.css": ":root{--ink:red}"}).replace("--ink", value)


def test_cycles_do_not_loop_or_cross_scopes():
    sheet = Stylesheet({"a.css": "a{--a:red;--b:var(--a)} b{--a:var(--b);color:var(--a)}"})
    assert len(sheet.impact("--b")["consumers"]) == 3
    first, second = sheet.impact("--a")["definitions"]
    with pytest.raises(ValueError, match="cycle"):
        sheet.replace("--a", "var(--b)", at=first["at"])
    assert sheet.replace("--a", "var(--b, red)", at=second["at"]).compile()


def test_cli_scope_embedded_sources_and_safe_emission(tmp_path, capsys):
    (tmp_path / "web").mkdir()
    (tmp_path / "web/ui.css").write_bytes(b"a {--ink:#abc}\r\n")
    (tmp_path / "web/page.html").write_text('<button style="color:var(--ink)">Next</button>')
    (tmp_path / "mock.css").write_text("broken")
    (tmp_path / "pyproject.toml").write_text('[tool.plume.design]\ninclude=["web"]')
    assert main(["css", str(tmp_path), "--impact=--ink", "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["consumers"][0]["file"] == "web/page.html"
    out = tmp_path / "out"
    cmd = ["css", str(tmp_path), "--set=--ink=#123", "--output", str(out)]
    assert main(cmd) == 0
    assert (out / "web/ui.css").read_bytes() == b"a {--ink:#123}\r\n"
    assert (tmp_path / "web/ui.css").read_bytes() == b"a {--ink:#abc}\r\n"
    assert main(cmd) != 0
    assert main(["css", str(tmp_path), "--include", "mock.css"]) != 0
    assert main(["css", str(tmp_path), "--include", "../"]) != 0
    (tmp_path / "web/sneaky.css").symlink_to(tmp_path / "mock.css")
    with pytest.raises(ValueError, match="symlink|Symlink"):
        load(tmp_path, include=["web/sneaky.css"])


def test_sprawl_distinguishes_roles_from_overrides(tmp_path, capsys):
    (tmp_path / "palette.css").write_text("""
        :root { --a: 1rem; --b: 1rem; --c: 1rem; --alias: var(--a); --spare: 8px }
        .local { --x: 1rem; --y: 1rem !important; padding: var(--b); gap:var(--alias) }
        @media (width < 400px) { :root { --c: .5rem; } }
    """)
    assert main(["css", str(tmp_path), "--sprawl", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert [[m["name"] for m in g["members"]] for g in report["duplicates"]] == [["--a", "--b"]]
    assert {r["name"] for r in report["unreferenced"]} == {"--spare", "--x", "--y"}
    assert {r["name"] for r in report["single_use"]} == {"--a", "--b", "--alias"}

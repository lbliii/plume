"""The CLI exposes the same checks to people and to tools."""

import json

from conftest import doc

from plume.cli import main


def test_json_mixed_inputs_keep_order_and_file_locations(examples, tmp_path, capsys):
    good = examples / "hello.plume"
    page = tmp_path / "page.plume"
    page.write_text("typo\n" + doc(), encoding="utf-8")
    (tmp_path / "actions.py").write_text("raise AssertionError('must not import')", encoding="utf-8")
    assert main(["check", "--json", str(good), str(tmp_path), str(page)]) == 1
    output = capsys.readouterr()
    assert not output.err
    report = json.loads(output.out)
    assert report["version"] == 1 and not report["ok"] and not report["strict"]
    standalone, folder, single = report["results"]
    assert standalone == {"path": str(good), "ok": True, "diagnostics": []}
    assert folder["path"] == str(tmp_path) and not folder["ok"]
    assert single["path"] == str(page) and not single["ok"]
    for result in (folder, single):
        problem = next(d for d in result["diagnostics"] if d["code"] == "BNG-101")
        assert problem["path"] == str(page) and problem["line"] == 1
        assert problem["severity"] == "error" and problem["hint"] and problem["message"]


def test_strict_changes_exit_status_but_keeps_warning_severity(tmp_path, capsys):
    page = tmp_path / "page.plume"
    page.write_text(doc(data='[a]\ntype = "str"\nvalue = "x"'), encoding="utf-8")
    for path in (page, tmp_path):
        assert main(["check", str(path)]) == 0
        normal = capsys.readouterr().out
        assert "warning BNG-313" in normal and normal.endswith(f"{path}: ok\n")
        assert main(["check", str(path), "--strict"]) == 1
        assert capsys.readouterr().out == normal.removesuffix(f"{path}: ok\n")
        assert main(["check", "--strict", "--json", str(path)]) == 1
        report = json.loads(capsys.readouterr().out)
        assert report["strict"] and not report["ok"]
        result, = report["results"]
        assert not result["ok"] and result["diagnostics"][0]["severity"] == "warning"


def test_unreadable_input_does_not_hide_later_results(tmp_path, examples, capsys):
    broken = tmp_path / "invalid.plume"
    broken.write_bytes(b"\xff")
    app = examples / "routes" / "chat"
    assert main(["check", "--json", str(tmp_path / "missing.plume"), str(broken), str(app)]) == 1
    missing, invalid, good = json.loads(capsys.readouterr().out)["results"]
    for result in (missing, invalid):
        assert result["diagnostics"][0]["code"] == "BNG-109"
        assert not result["ok"]
    assert good["ok"]
    assert main(["check", "--strict", "--json", str(app)]) == 0
    assert json.loads(capsys.readouterr().out)["ok"]


def test_strict_reports_inert_control_and_unenumerated_route(tmp_path, capsys):
    (tmp_path / "page.plume").write_text(doc(
        data='[open]\ntype = "bool"\nvalue = false\nstate = true',
        layout='<button id="b">{{ open }}</button>',
        interactions='[flip]\non = "click"\nelement = "b"\ndo = "toggle"\nstate = "open"',
    ), encoding="utf-8")
    child = tmp_path / "{id}"
    child.mkdir()
    (child / "page.plume").write_text(doc(
        data='[id]\ntype = "str"\ninput = true', layout="<p>{{ id }}</p>",
    ), encoding="utf-8")
    assert main(["check", str(tmp_path)]) == 0
    capsys.readouterr()
    assert main(["check", "--json", "--strict", str(tmp_path)]) == 1
    result, = json.loads(capsys.readouterr().out)["results"]
    problems = {d["code"]: d for d in result["diagnostics"]}
    assert problems["BNG-422"]["line"] and "post" in problems["BNG-422"]["hint"]
    assert problems["BNG-520"]["path"] == str(child / "page.plume")

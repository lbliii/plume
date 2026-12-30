"""Test the visual review decision without GitHub credentials or network access."""

import io
import json
import runpy
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / ".github/scripts"
approval = runpy.run_path(str(SCRIPTS / "theme_approval.py"))
comparison = runpy.run_path(str(SCRIPTS / "theme_compare.py"))
HEAD = "a" * 40
ENV = dict(
    CAPTURE="success",
    VERDICT="changed",
    HEAD_SHA=HEAD,
    PR_NUMBER="8",
    GITHUB_REPOSITORY="owner/app",
    GITHUB_RUN_ID="17",
    ARTIFACT_ID="58",
)
COMMAND = f"/approve-theme {HEAD} 58"


def decide(*, comment=COMMAND, actor="User", permission="write", **env):
    def api(path, *, pages=False):
        if pages:
            assert path == "repos/owner/app/issues/8/comments?per_page=100"
            return [[], [dict(user=dict(type=actor, login="alice"), body=comment)]]
        assert path == "repos/owner/app/collaborators/alice/permission"
        return {"permission": permission}

    out = io.StringIO()
    passed = approval["decide"](ENV | env, out, api)
    return passed, out.getvalue()


def test_approval_requires_human_write_access_to_this_report():
    assert decide()[0]
    assert decide(permission="admin")[0]
    assert not decide(permission="read")[0]
    assert not decide(permission="triage")[0]
    assert not decide(actor="Bot")[0]
    assert not decide(comment="not " + COMMAND)[0]
    assert not decide(HEAD_SHA="b" * 40)[0]
    assert not decide(ARTIFACT_ID="59")[0]
    denied, text = decide(comment="")
    assert not denied and COMMAND in text and "Re-run failed jobs" in text
    assert "/actions/runs/17/artifacts/58" in text


def test_clean_capture_needs_no_token_and_failed_capture_cannot_be_approved():
    for capture, verdict, passed in [
        ("success", "matched", True),
        ("success", "", False),
        ("failure", "changed", False),
        ("cancelled", "matched", False),
    ]:
        result = approval["decide"](dict(CAPTURE=capture, VERDICT=verdict), io.StringIO(), None)
        assert result is passed


def test_only_actual_pixel_changes_are_reviewable():
    screen = dict(
        name="app",
        width=390,
        height=844,
        path="/",
        scheme="dark",
        overflow=0,
        changed=0,
        failed=False,
    )
    reference = dict(action="record", ok=True, screens=[screen])
    check = dict(action="check", ok=True, screens=[screen], tokens={}, max_pixels=0)
    validate = comparison["validate"]
    assert validate(reference, check, 0) == [screen]
    diff = dict(screen, changed=23, failed=True)
    result = dict(check, screens=[diff], ok=False)
    assert validate(reference, result, 1) == [diff]
    for invalid in [
        dict(result, screens=[dict(diff, overflow=16)]),
        dict(result, screens=[]),
        dict(result, screens=[dict(diff, width=1280)]),
        dict(result, tokens={"--ink": "red"}),
        dict(result, max_pixels=1),
        dict(result, screens=[dict(diff, failed=False)]),
        dict(result, ok=True),
    ]:
        with pytest.raises(ValueError):
            validate(reference, invalid, 1)


def test_first_run_uses_separate_trees_and_cleans_up_even_on_error(tmp_path, monkeypatch):
    base, candidate = tmp_path / "base", tmp_path / "app"
    for root in [base, candidate]:
        (root / "scripts").mkdir(parents=True)
        (root / "pyproject.toml").write_text("")
    launcher = Path("scripts/theme_preview.py")
    (candidate / launcher).write_text("# shared fixture")
    seen = []

    def capture(root, action, baseline, output, config):
        seen.append((root, action, config))
        assert (root / launcher).read_text() == "# shared fixture"
        if action == "record":
            assert baseline.is_relative_to(output.parent)
            baseline.mkdir()
            (baseline / "baseline.json").write_text("reference")
            output.mkdir()
            (output / "report.json").write_text(json.dumps({"ok": True}))
            return 0
        assert (baseline / "baseline.json").read_text() == "reference"
        return 2

    compare = comparison["compare"]
    monkeypatch.setitem(compare.__globals__, "capture", capture)
    with pytest.raises(ValueError, match="Candidate capture failed"):
        compare(base, candidate, tmp_path / "report")
    assert not (base / launcher).exists()
    config = candidate / "pyproject.toml"
    assert seen == [(base, "record", config), (candidate, "check", config)]

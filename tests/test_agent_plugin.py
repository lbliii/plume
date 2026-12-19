"""Wheel CLI + real hook protocol without an LLM, network, or client trust changes."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "plume-verify"
SCRIPT = PLUGIN / "hooks" / "verify.py"


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project with spaces"
    root.mkdir()
    (root / ".git").write_text("gitdir: /unused\n")
    shutil.copytree(REPO / "examples/routes/dashboard", root / "site")
    (root / ".plume-verify.json").write_text(json.dumps({"target": "site"}))
    return root


def env():
    return {**os.environ, "PATH": str(Path(sys.executable).parent) + os.pathsep + os.defpath}


def stop(cwd, *, retry=False):
    config = json.loads((PLUGIN / "hooks/hooks.json").read_text())
    command = config["hooks"]["Stop"][0]["hooks"][0]["command"]
    # Both clients supply CLAUDE_PLUGIN_ROOT; exercise the exact quoted shell command.
    return subprocess.run(
        command, shell=True, text=True, capture_output=True, timeout=15, cwd=cwd,
        env={**env(), "CLAUDE_PLUGIN_ROOT": str(PLUGIN)},
        input=json.dumps({"hook_event_name": "Stop", "cwd": str(cwd), "stop_hook_active": retry}),
    )


def manual(root, *, environment=None):
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--root", str(root)],
        env=environment if environment is not None else env(),
        text=True, capture_output=True, timeout=15,
    )


def test_plugin_manifest_and_marketplaces():
    codex = json.loads((PLUGIN / "plugin.json").read_text())
    claude = json.loads((PLUGIN / ".claude-plugin/plugin.json").read_text())
    marketplace = json.loads((REPO / ".agents/plugins/marketplace.json").read_text())
    claude_market = json.loads((REPO / ".claude-plugin/marketplace.json").read_text())
    assert claude["name"] == codex["name"] == "plume-verify"
    assert claude["version"] == codex["version"]
    assert (PLUGIN / codex["extensions"]["com.openai"]["hooks"]).is_file()
    assert REPO / marketplace["plugins"][0]["source"]["path"] == PLUGIN
    assert REPO / claude_market["plugins"][0]["source"] == PLUGIN
    assert (PLUGIN / "skills/verify-plume/SKILL.md").is_file()


def test_unconfigured_stop_is_silent(tmp_path):
    result = stop(tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
    assert manual(tmp_path).returncode == 1


def test_nested_worktree_does_not_inherit_outer_config(project):
    (project / ".plume-verify.json").write_text("invalid")
    nested = project / "nested"
    nested.mkdir()
    (nested / ".git").mkdir()
    assert stop(nested).returncode == 0
    assert stop(project).returncode == 2


def test_real_strict_check_and_bounded_retry(project):
    assert stop(project / "site").returncode == 0
    assert "strict checks passed" in manual(project).stdout
    (project / "site/page.plume").write_text("not a Plume document")
    result = stop(project)
    assert result.returncode == 2
    assert "plume check --strict failed" in result.stderr
    assert "page.plume" in result.stderr
    result = stop(project, retry=True)
    assert result.returncode == 0
    assert "still did not pass after one retry" in json.loads(result.stdout)["systemMessage"]
    assert manual(project).returncode == 1


def test_real_draft_impact_and_stale_refusal(project):
    draft = project / "candidate.plume-edit"
    page = project / "site/settings/_layout.plume"
    original = page.read_bytes()
    plume = shutil.which("plume", path=env()["PATH"])
    assert plume is not None, "Install the Plume wheel before running plugin integration tests"
    subprocess.run([plume, "assemble", str(project / "site"), str(draft)], check=True, capture_output=True)
    raw = draft.read_bytes()
    assert b">Team</a>" in raw
    draft.write_bytes(raw.replace(b">Team</a>", b">People</a>", 1))
    (project / ".plume-verify.json").write_text(json.dumps({"target": "site", "draft": draft.name}))
    result = stop(project)
    assert result.returncode == 0, result.stderr
    note = json.loads(result.stdout)["systemMessage"]
    assert 'Changed owners (1): ["settings/_layout.plume"]' in note
    assert 'Affected views (2): ["/settings", "/settings/team"]' in note
    assert page.read_bytes() == original
    assert not b"People" in original
    assert "Nothing was staged" in note
    page.write_bytes(original.replace(b">Team</a>", b">Members</a>", 1))
    failure = stop(project)
    assert failure.returncode == 2
    assert "Stale project" in failure.stderr


@pytest.mark.parametrize("target", ["../outside.plume", "/tmp", "linked"])
def test_refuses_external_paths(project, target):
    (project / "linked").symlink_to(project.parent, target_is_directory=True)
    (project / ".plume-verify.json").write_text(json.dumps({"target": target}))
    result = manual(project)
    assert result.returncode == 1
    assert "configured project" in result.stderr


def test_missing_tool_is_actionable(project):
    empty = project / "empty"
    empty.mkdir()
    result = manual(project, environment={**env(), "PATH": str(empty)})
    assert result.returncode == 1
    assert "Plume was not found" in result.stderr

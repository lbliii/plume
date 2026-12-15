"""Keep the public quickstart and edit tutorial executable against the installed wheel."""

import json
from pathlib import Path

from plume.cli import main
from plume.page import Page

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "site/content/docs"


def example(path):
    return path.read_text().split("```text\n", 1)[1].split("\n```", 1)[0] + "\n"


def test_readme_and_guide_examples(tmp_path, capsys):
    source = example(DOCS / "get-started.md")
    assert source == example(ROOT / "README.md")
    ridge = tmp_path / "ridge.plume"
    ridge.write_text(source)
    assert main(["check", "--strict", str(ridge)]) == 0
    assert "<p>Elevation 3240 m</p>" in Page.load(ridge).render()
    ridge.write_text(source.replace("3240", '"3240"'))
    assert main(["check", "--strict", str(ridge)]) == 1
    profile = tmp_path / "profile.plume"
    profile.write_text(example(DOCS / "interactions.md"))
    assert main(["check", "--strict", str(profile)]) == 0
    capsys.readouterr()
    assert main(["render", "--document", str(profile)]) == 0
    assert "data-plume-show" in capsys.readouterr().out


def test_guide_edit_approvals(tmp_path, capsys):
    app = str(ROOT / "site/fieldnotes")
    for name, before, after, owner, views in (
        ("local", "First light.", "Daybreak.", "field/page.plume", ["/field"]),
        ("shared", ">Ridge journal<", ">Trail journal<", "_components/masthead.plume", ["/", "/field"]),
    ):
        draft = tmp_path / f"{name}.plume-edit"
        assert main(["assemble", app, str(draft)]) == 0
        draft.write_text(draft.read_text().replace(before, after))
        capsys.readouterr()
        args = ["review", app, str(draft), "--owner", owner, "--out", str(tmp_path / name)]
        assert main(args) == 1
        assert not (tmp_path / name).exists()
        capsys.readouterr()
        assert main(args + [arg for view in views for arg in ("--view", view)]) == 0
        report = json.loads(capsys.readouterr().out)
        assert report["views"] == views and report["owners"] == [owner]
        assert after in (tmp_path / name / owner).read_text()

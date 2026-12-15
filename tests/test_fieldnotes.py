"""Keep the public tutorial and the preview CLI behavior in sync."""

from pathlib import Path

from plume.delivery import build_optimized
from plume.edit import assemble, review
from plume.ownership import infer
from plume.routes import RouteTree

JOURNAL = Path(__file__).resolve().parents[1] / "site" / "fieldnotes"


def test_journal_edits(tmp_path):
    edit = tmp_path / "study.plume-edit"
    assemble(JOURNAL, edit)
    original = edit.read_text()
    assert not review(JOURNAL, edit)["views"]
    edit.write_text(original.replace("First light.", "Daybreak."))
    result = review(JOURNAL, edit)
    assert result["views"] == ["/field"]
    assert result["owners"] == ["field/page.plume"]
    edit.write_text(original.replace(">Ridge journal<", ">Trail journal<"))
    result = review(JOURNAL, edit)
    assert result["views"] == ["/", "/field"]
    assert result["owners"] == ["_components/masthead.plume"]
    candidate = tmp_path / "candidate"
    review(JOURNAL, edit, candidate, result["owners"], result["views"])
    staged = tmp_path / "suggested"
    assert infer(candidate, out=staged)["owners"] == {"elevation.css": ["_components/elevation.plume"]}
    build_optimized(RouteTree.load(staged), tmp_path / "build")
    for route in ("", "field"):
        html = (tmp_path / "build" / route / "index.html").read_text()
        assert "Trail journal" in html
        assert ("elevation.css" in html) == bool(route)

from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


@pytest.fixture
def examples() -> Path:
    return EXAMPLES


MINIMAL = "@bangle 1\ntitle = \"T\"\n\n@layout\n<p>hi</p>\n"


def doc(*, data: str = "", layout: str = "<p>hi</p>", interactions: str = "", header: str = 'title = "T"') -> str:
    """Build a .bangle text. Line numbers: @bangle is line 1."""
    parts = [f"@bangle 1\n{header}\n"]
    if data:
        parts.append(f"\n@data\n{data}\n")
    parts.append(f"\n@layout\n{layout}\n")
    if interactions:
        parts.append(f"\n@interactions\n{interactions}\n")
    return "".join(parts)


@pytest.fixture
def samples(tmp_path) -> Path:
    """The three top-level samples only, without the nested stress pages."""
    import shutil

    for f in EXAMPLES.glob("*.*"):
        shutil.copy(f, tmp_path / f.name)
    return tmp_path

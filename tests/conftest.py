from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


@pytest.fixture
def examples() -> Path:
    return EXAMPLES


MINIMAL = "@plume 1\ntitle = \"T\"\n\n@layout\n<p>hi</p>\n"


def doc(*, data: str = "", layout: str = "<p>hi</p>", interactions: str = "", header: str = 'title = "T"') -> str:
    """Build a .plume text. Line numbers: @plume is line 1."""
    parts = [f"@plume 1\n{header}\n"]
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


# --- fuzz budget ---------------------------------------------------------
# One place decides how hard every Hypothesis test in this suite tries.
#
#   PLUME_FUZZ=ci      (default) fixed seed, 150 examples per test: identical on every run
#   PLUME_FUZZ=random  fresh seed every run, PLUME_FUZZ_EXAMPLES examples (default 1000)
#
# A random run prints its seed in the failure report; replay it with
# pytest --hypothesis-seed=<seed>. Minimized failures go to tests/fuzz_corpus/ and
# replay on every run in either mode.

import os  # noqa: E402

from hypothesis import HealthCheck, settings  # noqa: E402

_EVERYTHING = list(HealthCheck)
settings.register_profile("ci", max_examples=150, deadline=None, derandomize=True, suppress_health_check=_EVERYTHING)
settings.register_profile(
    "random",
    max_examples=int(os.environ.get("PLUME_FUZZ_EXAMPLES", "1000")),
    deadline=None,
    derandomize=False,
    suppress_health_check=_EVERYTHING,
)
settings.load_profile(os.environ.get("PLUME_FUZZ", "ci"))

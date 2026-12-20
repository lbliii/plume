"""Run the independent CLI from a clean import context with the installed wheel."""

import json
from pathlib import Path
import subprocess
import sys

import pytest


def test_independent_password_rebuild():
    pytest.importorskip("chirp")
    kit = Path(__file__).resolve().parents[1] / "docs" / "experiments" / "saas"
    observed = subprocess.check_output(
        [sys.executable, "compare_independent.py"], cwd=kit, text=True, timeout=120
    )
    assert json.loads(observed) == json.loads(
        (kit / "rebuild-results.json").read_text()
    )

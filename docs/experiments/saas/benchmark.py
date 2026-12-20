"""Paired wall-clock measurements from a directory containing the replay kit.

Run with Plume and pytest installed and PLUME_TYPESCRIPT set to the compiler.
All generated files are written in a temporary directory. No app is started.
"""

import json
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SOURCE = Path(sys.argv[1]).resolve()
assert not sys._is_gil_enabled()
reference = json.loads((ROOT / "rebuild" / "snapshot.json").read_text())
trials = []


def run(folder, *args):
    return subprocess.check_output([sys.executable, "-m", *args], cwd=folder)


def sample(folder, rescan):
    start = time.perf_counter_ns()
    if rescan:
        raw = run(folder, "plume", "snapshot", str(SOURCE))
        (folder / "app.json").write_bytes(raw)
    else:
        shutil.copyfile(ROOT / "rebuild" / "snapshot.json", folder / "app.json")
    for target, options in [
        ("test_replacement.py", ()),
        ("test_relationships.py", ("--cross-field",)),
    ]:
        data = run(folder, "plume", "contracts", "app.json", "--pytest", *options)
        (folder / target).write_bytes(data)
    middle = time.perf_counter_ns()
    run(
        folder,
        "pytest",
        "-p",
        "no:cacheprovider",
        "-q",
        "test_replacement.py",
        "test_relationships.py",
    )
    end = time.perf_counter_ns()
    assert json.loads((folder / "app.json").read_text()) == reference
    for file in ("test_replacement.py", "test_relationships.py"):
        assert (folder / file).read_bytes() == (ROOT / file).read_bytes()
    return {
        "generate_ms": (middle - start) / 1e6,
        "including_pytest_ms": (end - start) / 1e6,
    }


with tempfile.TemporaryDirectory() as temp:
    folder = Path(temp)
    shutil.copyfile(ROOT / "conftest.py", folder / "conftest.py")
    for i in range(13):
        order = ("scan", "reuse") if i % 2 == 0 else ("reuse", "scan")
        pair = {key: sample(folder, key == "scan") for key in order}
        if i:
            trials.append(pair)
medians = {
    mode: {
        stage: statistics.median(row[mode][stage] for row in trials)
        for stage in ("generate_ms", "including_pytest_ms")
    }
    for mode in ("scan", "reuse")
}
print(
    json.dumps(
        {
            "python": sys.version.split()[0],
            "gil": sys._is_gil_enabled(),
            "medians": medians,
            "pairs": trials,
        },
        indent=2,
    )
)

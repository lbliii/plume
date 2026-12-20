"""Source-only benchmark on a pinned nextjs/saas-starter checkout.

Run from Plume with python tests/graph_saas.py /path/to/saas-starter.
Only the verifier reads the Git revision and migration metadata.
"""

from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from statistics import median
import argparse
import sys
import json
import subprocess
import shutil
from hashlib import sha256

from plume.graph import ApplicationGraph, build
from graph_saas_reference import pin
from graph_saas_score import labels, score, actual


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--graph", type=Path)
    parser.add_argument(
        "--baseline",
        action="store_true",
        help="Allow coverage differences when measuring a previous scanner",
    )
    args = parser.parse_args()
    root = args.repo.resolve()

    def git(*args):
        return subprocess.check_output(["git", "-C", str(root), *args])

    if git("rev-parse", "HEAD").decode().strip() != pin or git("status", "--porcelain"):
        parser.error("Use a clean checkout at " + pin)
    with TemporaryDirectory() as tmp:
        clean = Path(tmp)
        hashes = {}
        for rel in git("ls-files", "-z").decode().split("\0"):
            src = root / rel
            if (
                src.suffix in (".js", ".ts", ".tsx", ".jsx", ".mjs", ".css")
                and not src.is_symlink()
            ):
                (clean / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, clean / rel)
                hashes[rel] = sha256((clean / rel).read_bytes()).hexdigest()

        def trial():
            t = perf_counter_ns()
            build(clean)
            return (perf_counter_ns() - t) / 1e6

        cold = [trial() for _ in range(8)]
        with ApplicationGraph.script_session():
            for _ in range(6):
                trial()
            warm = [trial() for _ in range(60)]
            g = build(clean)
            assert actual(g) == actual(build(root))
    snapshot = g.snapshot()
    if not args.baseline:
        expected = {
            ("form-text-to-number", "removeTeamMember"),
            ("role-control-without-observed-check", "inviteTeamMember"),
            ("trial-duration", "checkoutAction"),
            ("write-before-rejection", "signUp"),
        }
        observed = {
            (f["reason"], f.get("action", "").removeprefix("server_action:"))
            for f in snapshot["review"]
        }
        if expected - observed:
            raise SystemExit(
                f"Missing starter contradictions: {sorted(expected - observed)}"
            )
    reference = labels(root)
    results = score(g, reference)
    if args.graph:
        args.graph.write_text(json.dumps(g.report(), indent=2, sort_keys=True) + "\n")
    data = dict(
        pin=pin,
        files=hashes,
        python=sys.version.split()[0],
        gil=sys._is_gil_enabled(),
        node=subprocess.check_output(["node", "-v"], text=True).strip(),
        cold=cold,
        warm=warm,
        summary=g.summary(),
        coverage=results,
        consistency=snapshot.get("consistency"),
        gaps=sorted(g.gaps),
    )
    if args.output:
        args.output.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    print(
        "median standalone / warm / warm p95 in ms",
        median(cold),
        median(warm),
        sorted(warm)[56],
    )
    print("gaps", len(g.gaps))
    for name, counts in results.items():
        print(
            name,
            counts["matched"],
            "/",
            counts["expected"],
            "extra",
            len(counts["extra"]),
        )
    if not args.baseline and any(r["missed"] or r["extra"] for r in results.values()):
        raise SystemExit("Review coverage differences")


if __name__ == "__main__":
    main()

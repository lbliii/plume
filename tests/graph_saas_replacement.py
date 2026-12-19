"""Compare a minimal offline Python port with observed password change flows.

This is a benchmark, not an authentication implementation. No credentials,
external services or real storage. Run with three JSON paths as in the guide.
"""

import json
import sys
from pathlib import Path


def change_password(fields, mode):
    """Implement the decisions independently of the captured expectations."""
    calls = ["viewer"]
    if mode == "anonymous":
        return "unauthenticated", calls
    current, new, confirm = (
        fields.get(key, "")
        for key in ("currentPassword", "newPassword", "confirmPassword")
    )
    if not all(8 <= len(value) <= 100 for value in (current, new, confirm)):
        return "invalid", calls
    calls.append("verify")
    if mode == "wrong-password":
        return "wrong-password", calls
    if current == new:
        return "reuse", calls
    if new != confirm:
        return "mismatch", calls
    calls.extend(["hash", "team", "update-viewer"])
    if mode == "member":
        calls.append("audit")
    return "updated", calls


def compare(schemas, comparisons, observations, implementation=change_password):
    """The port receives only the input and scenario. Keep outcomes held out."""
    inputs = {}
    for plan in (schemas, comparisons):
        for case in plan["cases"]:
            if case["action"] != "server_action:updatePassword":
                continue
            if case["case"] in inputs:
                raise ValueError("Ambiguous scenario")
            inputs[case["case"]] = case["form"]
    seen = set()
    failures = []
    for flow in observations["flows"]:
        mode, probe = flow["mode"], flow["probe"]
        if (mode, probe) in seen or mode not in {
            "member",
            "no-team",
            "anonymous",
            "wrong-password",
        }:
            raise ValueError("Invalid scenario")
        seen.add((mode, probe))
        actual = implementation(dict(inputs[probe]), mode)
        if actual != (flow["outcome"], flow["calls"]):
            failures.append((mode, probe))
    if len(seen) != 8:
        raise ValueError("Incomplete pinned replay")
    return failures


def main():
    _, schemas, comparisons, observations = sys.argv
    plans = [
        json.loads(Path(p).read_text()) for p in (schemas, comparisons, observations)
    ]
    failures = compare(*plans)
    if failures:
        raise SystemExit(f"Port disagrees on {len(failures)} password scenarios")
    # Hold the decision constant and make deliberate mistakes in the effects.
    for fault in ("lost-audit", "wrong-viewer", "write-after-rejection"):

        def broken(fields, mode):
            outcome, calls = change_password(fields, mode)
            if fault == "lost-audit" and "audit" in calls:
                calls.remove("audit")
            if fault == "wrong-viewer" and "update-viewer" in calls:
                calls[calls.index("update-viewer")] = "update-other"
            if fault == "write-after-rejection" and outcome != "updated":
                calls.append("update-viewer")
            return outcome, calls

        if not compare(*plans, implementation=broken):
            raise SystemExit(f"Replay missed {fault}")
    print("Python decisions and call traces match the pinned password scenarios")


if __name__ == "__main__":
    main()

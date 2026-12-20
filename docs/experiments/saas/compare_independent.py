"""Evaluate two frozen snapshot-only submissions without passing it the answers.

Run from the Plume root with python docs/experiments/saas/compare_independent.py.
Uses the same inputs as the previous port. No Next.js install or server needed.
"""

import asyncio
import re
import sys
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path

from chirp.testing import TestClient
from plume.contracts import contracts

from probe_inputs import grid
from independent import password as first
from rebuild import workflow as second

ROOT = Path(__file__).resolve().parent
FIRST_RESULTS = {
    "unauthorized": "unauthenticated",
    "invalid_form": "invalid",
    "wrong_password": "wrong-password",
    "reused_password": "reuse",
    "mismatch": "mismatch",
    "updated": "updated",
}


SECOND_RESULTS = {
    "unauthorized": "unauthenticated",
    "invalid": "invalid",
    "incorrect": "wrong-password",
    "reused": "reuse",
    "mismatch": "mismatch",
    "changed": "updated",
}


def decision(response, module):
    if module is first:
        return FIRST_RESULTS.get(response.header("X-Result"), "unrecognized")
    label = re.search(r'data-result="([a-z_]+)"', response.text)
    return SECOND_RESULTS.get(label[1], "unrecognized") if label else "unrecognized"


def instance(module):
    return first.Demo() if module is first else second.Workflow()


def read(name):
    return json.loads((ROOT / name).read_bytes())


def original_cases():
    # The old replay is separate from the 112 combinations. Do not add scores.
    snapshot = read("snapshot.json")
    forms = {
        p["case"]: p["form"]
        for cross in (False, True)
        for p in contracts(snapshot, cross_field=cross)["cases"]
        if p["action"] == "server_action:updatePassword"
    }
    for row in read("replay.json")["flows"]:
        yield (
            dict(name=row["probe"], mode=row["mode"], fields=forms[row["probe"]]),
            dict(
                outcome=row["outcome"],
                update="update-viewer" in row["calls"],
                audit="audit" in row["calls"],
            ),
        )


def hashes(db):
    return dict(db.execute("SELECT id,password_hash FROM users"))


def logs(db):
    return [
        tuple(row)
        for row in db.execute(
            "SELECT user_id,team_id,action,ip_address FROM activity_logs"
        )
    ]


async def exercise(probe, context):
    module, other_hash = context
    verify = first.verify if module is first else second.verify_password
    # Only fixture state and the form cross the application boundary.
    mode = probe["mode"]
    form = probe["fields"]
    current = form.get("currentPassword", "synthetic")
    password = "intentionally-wrong" if mode == "wrong-password" else current
    demo = instance(module)
    with closing(demo.db) as db:
        demo.provision(7, password, teams=() if mode == "no-team" else (9,))
        with db:
            db.execute(
                "INSERT INTO users(id,email,password_hash) VALUES(99,'other@example.test',?)",
                (other_hash,),
            )
            db.execute("INSERT INTO teams(id,name) VALUES(31,'Other')")
            db.execute("INSERT INTO team_members(user_id,team_id) VALUES(99,31)")
        headers = {} if mode == "anonymous" else {"cookie": demo.session(7)}
        before = hashes(db)
        async with TestClient(demo.app) as client:
            response = await client.post(module.PATH, headers=headers, data=form.copy())
        result = decision(response, module)
        after = hashes(db)
        audit = logs(db)
        changed = {
            uid
            for uid in before.keys() | after.keys()
            if before.get(uid) != after.get(uid)
        }
        valid_change = (
            changed == {7}
            and verify(form["newPassword"], after[7])
            and not verify(password, after[7])
        )
        return result, changed, valid_change, audit


def discrepancies(observed, expected):
    result, changed, valid_change, audit = observed
    # The pinned comparison checks exactly these submitted DB arguments,
    # not the generated hash bytes, generated primary key or timestamp.
    wanted = [(7, 9, "UPDATE_PASSWORD", "")] if expected["audit"] else []
    matches = dict(
        decision=result == expected["outcome"],
        credential_and_target=valid_change if expected["update"] else not changed,
        audit_target_and_event=[r[:3] for r in audit] == [r[:3] for r in wanted],
        audit_ip=[r[3] for r in audit] == [r[3] for r in wanted],
    )
    return [name for name, ok in matches.items() if not ok]


async def score(pairs, context, run=exercise):
    counts = Counter()
    differences = []
    count = matched = updates = audits = 0
    for probe, expected in pairs:
        count += 1
        updates += expected["update"]
        audits += expected["audit"]
        assert probe["name"] == expected.get("name", probe["name"])
        assert probe["mode"] == expected.get("mode", probe["mode"])
        missed = discrepancies(await run(probe, context), expected)
        if not set(missed) - {"audit_ip"}:
            matched += 1
        if missed:
            counts.update(missed)
            differences.append(
                dict(name=probe["name"], mode=probe["mode"], differences=missed)
            )
    return dict(
        scenarios=count,
        decisions_targets_and_events=matched,
        including_audit_ip=count - len(differences),
        updates=updates,
        audits=audits,
        misses=dict(counts),
        differences=differences,
    )


async def local_checks(module):
    """Host-specific choices. No claim about real upstream persistence."""
    demo = instance(module)
    with closing(demo.db) as db:
        demo.provision(7, "old-password", teams=[9])
        demo.provision(
            8,
            "old-password",
            **({"deleted": True} if module is first else {"deleted_at": "2026-01-01"}),
        )
        token = demo.session(7)
        before = hashes(db)
        form = dict(
            currentPassword="old-password",
            newPassword="new-password",
            confirmPassword="new-password",
        )
        async with TestClient(demo.app) as client:
            for cookie in ("session=unknown", demo.session(8), demo.session(7, ttl=-1)):
                result = await client.post(
                    module.PATH, headers={"cookie": cookie}, data=form
                )
                assert result.status == 401 and before == hashes(db) and not logs(db)
            with db:
                db.execute("""CREATE TRIGGER unavailable BEFORE INSERT ON activity_logs
                            BEGIN SELECT RAISE(ABORT,'synthetic failure'); END""")
            error = await client.post(module.PATH, headers={"cookie": token}, data=form)
            assert error.status == 500 and before == hashes(db) and not logs(db)
            with db:
                db.execute("DROP TRIGGER unavailable")
            response = await client.post(
                module.PATH, headers={"cookie": token}, data=form
            )
            assert decision(response, module) == "updated"
            assert logs(db) == [
                (7, 9, "UPDATE_PASSWORD", None if module is first else "")
            ]
            again = await client.get(module.PATH, headers={"cookie": token})
            assert again.status == 200
    return dict(
        reject_unknown_expired_deleted=True,
        rollback_on_audit_failure=True,
        session_after_change="still_valid",
        audit_ip="NULL" if module is first else "empty string",
    )


async def main(module):
    if module is first:
        files = (
            "policy-snapshot.json",
            "independent/password.py",
            "independent/security.plume",
        )
        context = module, module.password_hash("other-credential")
    else:
        files = (
            "rebuild/snapshot.json",
            "rebuild/workflow.py",
            "rebuild/security.plume",
        )
        context = module, module.hash_password("other-credential")
    inputs = grid()
    oracle = read("grid-reference.json")
    results = dict(
        sha256={f: sha256((ROOT / f).read_bytes()).hexdigest() for f in files},
        replay=await score(original_cases(), context),
        matrix=await score(zip(inputs, oracle, strict=True), context),
        local=await local_checks(module),
    )
    print(json.dumps(results, indent=2))
    for key, total in (("replay", 8), ("matrix", 112)):
        row = results[key]
        if row["scenarios"] != total or row["decisions_targets_and_events"] != total:
            raise SystemExit("Review the change in independent reconstruction fidelity")
        if module is second and row["including_audit_ip"] != total:
            raise SystemExit("Review the change in audit fidelity")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so checks execute")
    if sys.argv[1:] not in ([], ["--first"]):
        raise SystemExit("Usage: python compare_independent.py [--first]")
    asyncio.run(main(first if sys.argv[1:] else second))

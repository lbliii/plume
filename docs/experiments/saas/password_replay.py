"""Drive Chirp through ASGI and compare observable outcomes and durable changes.

The app never imports this harness or receives an expected outcome.
"""

import asyncio
from contextlib import closing
import json
from pathlib import Path
import re
import sys
from time import perf_counter

from chirp.testing import TestClient
from plume.contracts import contracts

from password.app import create, SESSION
from password.contract import load
from password.store import Store, matches

ROOT = Path(__file__).resolve().parent
SNAPSHOT = ROOT / "snapshot.json"
HEADERS = {"host": "127.0.0.1"}
STATUS = {
    "updated": 200,
    "unauthenticated": 401,
    "invalid": 422,
    "reuse": 422,
    "mismatch": 422,
    "wrong-password": 422,
}
TEXT = {
    "updated": "Password changed",
    "unauthenticated": "Sign in again",
    "invalid": "Check each field",
    "reuse": "different from your current",
    "mismatch": "don’t match",
    "wrong-password": "password is incorrect",
}


def csrf(response):
    return re.search(r'name="csrf" value="([^"]+)"', response.text)[1]


def headers(token):
    return {**HEADERS, "cookie": f"{SESSION}={token}"} if token else HEADERS


def state(store):
    with closing(store.connect()) as db:
        return (
            dict(db.execute("SELECT id,password_hash FROM users")),
            list(
                db.execute(
                    "SELECT team_id,user_id,action,ip_address FROM activity_logs"
                )
            ),
            list(db.execute("SELECT user_id,id FROM sessions ORDER BY id")),
        )


async def replay(folder, reference):
    start = perf_counter()
    graph = json.loads(SNAPSHOT.read_bytes())
    probes = {
        r["case"]: r["form"]
        for cross in (False, True)
        for r in contracts(graph, cross_field=cross)["cases"]
        if r["action"] == "server_action:updatePassword"
    }
    route = load(SNAPSHOT).path
    results = []
    seen = set()
    for i, row in enumerate(reference["flows"]):
        mode, label = row["mode"], row["probe"]
        assert (mode, label) not in seen
        seen.add((mode, label))
        values = probes[label]
        secret = (
            "not-the-current-value"
            if mode == "wrong-password"
            else values.get("currentPassword", "placeholder")
        )
        db = Store(folder / f"flow-{i}.sqlite3")
        db.enroll(7, secret, team_id=None if mode == "no-team" else 9)
        db.enroll(8, "other-viewer", team_id=4)
        token = None if mode == "anonymous" else db.login(7, secret)
        async with TestClient(create(db, SNAPSHOT)) as client:
            fields = values.copy()
            if token:
                page = await client.get(route, headers=headers(token))
                assert page.status == 200
                fields["csrf"] = csrf(page)
            before, _, sessions = state(db)
            t0 = perf_counter()
            response = await client.post(route, headers=headers(token), data=fields)
            elapsed = round((perf_counter() - t0) * 1000, 2)
        after, logs, remaining = state(db)
        outcome = response.header("x-demo-outcome")
        assert outcome == row["outcome"] and response.status == STATUS[outcome]
        assert TEXT[outcome] in response.text
        assert response.header("cache-control") == "no-store"
        assert not any(value in response.text for value in values.values())
        changed = {uid for uid in before if before[uid] != after[uid]}
        expected = {7} if "update-viewer" in row["calls"] else set()
        assert changed == expected and before.keys() == after.keys()
        assert logs == (
            [(9, 7, "UPDATE_PASSWORD", "")] if "audit" in row["calls"] else []
        )
        if changed:
            assert matches(values["newPassword"], after[7]) and not matches(
                secret, after[7]
            )
            assert not remaining
        else:
            assert remaining == sessions
        results.append(
            dict(
                mode=mode,
                probe=label,
                decision=outcome,
                http=response.status,
                updated_viewers=sorted(changed),
                activity_entries=len(logs),
                post_ms=elapsed,
            )
        )
    assert len(results) == 8
    return dict(
        python=sys.version.split()[0],
        gil=sys._is_gil_enabled(),
        flows=results,
        total_seconds=round(perf_counter() - start, 3),
    )


if __name__ == "__main__":
    from tempfile import TemporaryDirectory

    if not __debug__:
        raise SystemExit("Run without -O so replay assertions execute")
    reference = json.loads((ROOT / "replay.json").read_bytes())
    with TemporaryDirectory() as folder:
        print(json.dumps(asyncio.run(replay(Path(folder), reference)), indent=2))

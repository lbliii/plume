"""Differential probe grid. Only synthetic strings enter the two implementations."""

import asyncio
from collections import Counter
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from password_replay import (
    Store,
    create,
    SNAPSHOT,
    TestClient,
    headers,
    csrf,
    load,
    state,
    matches,
)


from probe_inputs import grid


async def run(folder):
    path = load(SNAPSHOT).path
    decisions = []
    for i, probe in enumerate(grid()):
        fields = probe["fields"].copy()
        mode = probe["mode"]
        db = Store(folder / f"case-{i}.db")
        secret = (
            fields.get("currentPassword", "placeholder")
            if mode != "wrong-password"
            else "intentionally-wrong"
        )
        db.enroll(7, secret, team_id=None if mode == "no-team" else 9)
        token = None if mode == "anonymous" else db.login(7, secret)
        if mode != "anonymous":
            assert token is not None
        async with TestClient(create(db, SNAPSHOT)) as client:
            if token:
                response = await client.get(path, headers=headers(token))
                assert response.status == 200
                fields["csrf"] = csrf(response)
            before = state(db)
            result = await client.post(path, headers=headers(token), data=fields)
        passwords, events, sessions = state(db)
        updated = before[0] != passwords
        outcome = result.header("x-demo-outcome")
        assert updated == (outcome == "updated")
        assert events == (
            [(9, 7, "UPDATE_PASSWORD", "")] if updated and mode != "no-team" else []
        )
        if updated:
            assert matches(fields["newPassword"], passwords[7]) and not sessions
        else:
            assert sessions == before[2]
        decisions.append(
            dict(
                name=probe["name"],
                mode=mode,
                outcome=outcome,
                update=updated,
                audit=bool(events),
            )
        )
    return decisions


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Do not disable checks")
    if sys.argv[1:] == ["--inputs"]:
        print(json.dumps(grid()))
    else:
        with TemporaryDirectory() as folder:
            measured = asyncio.run(run(Path(folder)))
        original = json.loads(
            Path(__file__).with_name("grid-reference.json").read_text()
        )
        assert len(measured) == len(original)
        report = {}
        for group in ("contract", "extra-field"):
            pairs = [
                (a, b)
                for a, b in zip(original, measured, strict=True)
                if a["name"].startswith("unexpected-") == (group == "extra-field")
            ]
            assert all(
                (a["name"], a["mode"]) == (b["name"], b["mode"]) for a, b in pairs
            )
            diff = [dict(original=a, local=b) for a, b in pairs if a != b]
            report[group] = dict(
                scenarios=len(pairs),
                matching=len(pairs) - len(diff),
                decisions=dict(Counter(b["outcome"] for _, b in pairs)),
                differences=diff,
            )
        print(json.dumps(report, indent=2))
        if (
            report["contract"]["scenarios"] != 104
            or report["contract"]["differences"]
            or report["extra-field"]["scenarios"] != 8
            or report["extra-field"]["matching"] != 2
            or any(
                d["local"]["mode"] == "anonymous"
                or d["local"]["outcome"] != "forbidden"
                for d in report["extra-field"]["differences"]
            )
        ):
            raise SystemExit("Review the change in password workflow behavior")

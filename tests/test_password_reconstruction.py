"""Black-box checks of the shipped reconstruction and its explicit local policy."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
from threading import Barrier

import pytest

KIT = Path(__file__).resolve().parents[1] / "docs" / "experiments" / "saas"


@pytest.fixture
def flow(monkeypatch):
    pytest.importorskip("chirp")
    monkeypatch.syspath_prepend(str(KIT))
    import password_replay

    return password_replay


def form(new="updated-alpine"):
    return dict(currentPassword="original-alpine", newPassword=new, confirmPassword=new)


def test_original_decisions_and_durable_effects(flow, tmp_path):
    reference = json.loads((KIT / "replay.json").read_text())
    report = asyncio.run(flow.replay(tmp_path, reference))
    assert sum(row["activity_entries"] for row in report["flows"]) == 1


def test_only_session_owner_can_write_and_audit_is_atomic(flow, tmp_path):
    async def verify():
        db = flow.Store(tmp_path / "db")
        db.enroll(1, "original-alpine", 9)
        db.enroll(2, "other-member", 4)
        other = db.login(2, "other-member")
        async with flow.TestClient(flow.create(db, flow.SNAPSHOT)) as client:
            route = flow.load(flow.SNAPSHOT).path
            login = await client.get("/", headers=flow.HEADERS)
            nonce = flow.csrf(login)
            session = await client.post(
                "/",
                data=dict(csrf=nonce, currentPassword="original-alpine"),
                headers={**flow.HEADERS, "cookie": f"plume_start={nonce}"},
            )
            assert session.status == 303 and session.header("location") == route
            cookie = next(
                v
                for k, v in session.headers
                if k.lower() == "set-cookie" and v.startswith("plume_demo=")
            )
            assert "HttpOnly" in cookie and "SameSite=strict" in cookie
            token = cookie.split(";", 1)[0].split("=", 1)[1]
            second = db.login(1, "original-alpine")
            headers = flow.headers(token)
            page = await client.get(route, headers=headers)
            assert page.text.count('type="password"') == 3
            csrf = flow.csrf(page)
            before = flow.state(db)
            data = form() | dict(csrf=csrf)
            for bad in (
                form(),
                data | dict(csrf="bad"),
                data | dict(csrf=db.viewer(other).csrf),
                data | dict(user_id="2"),
                data | dict(currentPassword=["one", "two"]),
            ):
                response = await client.post(route, headers=headers, data=bad)
                assert response.status == 403
                assert flow.state(db) == before
            with closing(db.connect()) as conn:
                conn.execute("""CREATE TRIGGER fail_audit BEFORE INSERT ON activity_logs
                            BEGIN SELECT RAISE(ABORT,'internal failure'); END""")
            failure = await client.post(route, headers=headers, data=data)
            assert failure.status == 503 and "internal failure" not in failure.text
            assert flow.state(db) == before
            with closing(db.connect()) as conn:
                conn.execute("DROP TRIGGER fail_audit")
            response = await client.post(route, headers=headers, data=data)
            assert response.status == 200 and "Password changed" in response.text
            assert all(value not in response.text for value in data.values())
            assert (await client.post(route, headers=headers, data=data)).status == 401
            assert db.viewer(second) is None and db.viewer(other).user_id == 2
            after, logs, _ = flow.state(db)
            assert before[0][2] == after[2] and logs == [(9, 1, "UPDATE_PASSWORD", "")]
            assert not db.login(1, "original-alpine")
            assert db.login(1, "updated-alpine")

    asyncio.run(verify())


def test_two_synchronized_changes_commit_once(flow, tmp_path):
    db = flow.Store(tmp_path / "race")
    db.enroll(3, "original-alpine", 9)
    contract = flow.load(flow.SNAPSHOT)
    viewers = [db.viewer(db.login(3, "original-alpine")) for _ in range(2)]
    barrier = Barrier(2, timeout=10)

    def submit(i):
        barrier.wait()
        return db.change(contract, viewers[i], form(f"replacement-{i}"))

    with ThreadPoolExecutor(2) as pool:
        outcomes = list(pool.map(submit, range(2)))
    assert sorted(outcomes) == ["stale", "updated"]
    passwords, logs, sessions = flow.state(db)
    assert flow.matches(f"replacement-{outcomes.index('updated')}", passwords[3])
    assert logs == [(9, 3, "UPDATE_PASSWORD", "")] and not sessions


@pytest.mark.parametrize(
    "statement", ["UPDATE users SET deleted_at=1", "UPDATE sessions SET expires=0"]
)
def test_recheck_viewer_after_revocation(flow, tmp_path, statement):
    db = flow.Store(tmp_path / "revoked")
    db.enroll(4, "original-alpine", 9)
    token = db.login(4, "original-alpine")
    viewer = db.viewer(token)
    with closing(db.connect()) as conn, conn:
        conn.execute(statement)
    before = flow.state(db)
    assert db.viewer(token) is None
    assert db.change(flow.load(flow.SNAPSHOT), viewer, form()) == "stale"
    assert flow.state(db) == before


def test_snapshot_drives_validation_and_drift_fails_closed(flow, tmp_path):
    contract = flow.load(flow.SNAPSHOT)
    assert contract.valid(form("🌿" * 4)) and not contract.valid(form("🌿" * 51))
    path = tmp_path / "changed.json"
    snapshot = json.loads(flow.SNAPSHOT.read_bytes())
    action = snapshot["behavior"]["actions"]["server_action:updatePassword"]
    controls = next(
        f["controls"]
        for f in snapshot["presentation"]["forms"]
        if f["action"] == "server_action:updatePassword"
    )
    for control in controls:
        control["minLength"] = 16
    for field in action["validation"]["fields"]:
        field["min"] = 16
    path.write_text(json.dumps(snapshot))
    assert not flow.load(path).valid(form())
    action["effects"]["writes"].append("users.role")
    path.write_text(json.dumps(snapshot))
    with pytest.raises(ValueError, match="persistence"):
        flow.load(path)
    action["effects"]["writes"].pop()
    action["comparisons"].clear()
    path.write_text(json.dumps(snapshot))
    with pytest.raises(ValueError, match="password rule"):
        flow.load(path)

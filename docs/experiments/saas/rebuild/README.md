# Local password change

Run from this directory with the supplied free-threaded environment.

```sh
export PYTHON_GIL=0
../demo-env/bin/python -B workflow.py
../demo-env/bin/python -B -m unittest
```

The CLI uses synthetic data and Chirp's in-process HTTP client. No socket or network access is needed. Plume declares and validates the page and its data. Kida renders the document. The application does not load the snapshot at runtime.

## Independent evaluation

```python
import asyncio
from chirp.testing import TestClient
from workflow import Workflow, PATH, verify_password

async def evaluate():
    flow = Workflow()  # or Workflow("trial.sqlite3") for a fresh persistent database
    try:
        flow.provision(42, "before-123", email="sample@example.test", teams=[17])
        headers = {"cookie": flow.session(42, ttl=3600)}
        async with TestClient(flow.app) as client:
            page = await client.get(PATH, headers=headers)
            assert page.status == 200
            response = await client.post(PATH, headers=headers, data={
                "currentPassword": "before-123",
                "newPassword": "after-456",
                "confirmPassword": "after-456",
            })
            assert response.status == 200 and 'data-result="changed"' in response.text
        digest = flow.db.execute("SELECT password_hash FROM users WHERE id=42").fetchone()[0]
        assert verify_password("after-456", digest)
        print([dict(row) for row in flow.db.execute("SELECT * FROM activity_logs")])
    finally:
        flow.db.close()

asyncio.run(evaluate())
```

Use integer IDs. Omit teams for no membership, pass a list with multiple IDs or include None for a null team. Supply deleted_at="2026-01-01" for a deleted account, ttl=-1 for expiry, or sign a missing user's ID. Provisioning and cookie creation are trusted test helpers only. The SQLite connection exposes the underlying tables and uses sqlite3.Row. Commit manual fixture edits before making a request.

## Recovered from snapshot.json

The sole application evidence is static inference, not a running reference.

- The security page GET at /dashboard/security links to updatePassword. Its three required password controls have 8–100 length bounds.
- The action requires a verified, unexpired session and a user whose deleted_at is null before form checks. Each string's length is in UTF-16 code units. Unknown fields are discarded.
- Check the current credential first. Require a different new password, then matching confirmation.
- Change only the viewer's password_hash. Look up one membership by user ID. If that row has a non-null team ID, insert an activity log for the user and team with the UPDATE_PASSWORD enum member and an empty IP address.

## Demo choices and limits

- Only the password workflow is implemented. The snapshot gives no exact styling, copy or response protocol. The POST targets the same URL. GET also requires a viewer. Both URL-encoded and multipart forms are supported. Duplicate password controls and file-valued passwords are rejected. Values retain whitespace and Unicode spelling.
- Responses use HTML data-result values changed (200), unauthorized (401), invalid (422), incorrect (403), reused (422), mismatch (422), conflict (409) and failed (500).
- Local hashes use salted scrypt. The HMAC-signed session cookie lasts an hour by default. A password change retains the session. Recreating Workflow gives it a fresh signing key.
- SQLite uses a reduced schema, generated log ID and timestamp, lowest membership ID first, and the enum name as the stored string. The snapshot identifies concurrent writes without an observed transaction boundary. Rollback and isolation are unresolved. This demo uses a single transaction, rolls back if logging fails, and checks the previous hash on update to prevent concurrent stale changes.
- Intended for one asyncio loop with synthetic credentials. There is no production login, CSRF protection, rate limiting or network deployment.

# Password change demo

Run in this directory with the supplied environment. Both commands stay in-process and use synthetic data.

```sh
export PYTHON_GIL=0
../demo-env/bin/python password.py
../demo-env/bin/python -m unittest -v
```

The CLI requests the page, tries a wrong credential, changes the password and checks the audit record and hash. Chirp handles ASGI requests. Plume declares the page and controls in `security.plume` and renders the Kida layout. No server, network access or external services are required.

## Evaluator interface

```python
import asyncio
from chirp.testing import TestClient
from password import Demo, PATH, verify

async def evaluate():
    demo = Demo()  # or Demo("example.sqlite") for a persistent database
    try:
        demo.provision(21, "before-123", teams=[55])
        cookie = demo.session(21)
        async with TestClient(demo.app) as client:
            headers = {"cookie": cookie}
            page = await client.get(PATH, headers=headers)
            assert 'name="currentPassword"' in page.text
            result = await client.post(PATH, headers=headers, data={
                "currentPassword": "before-123",
                "newPassword": "after-456",
                "confirmPassword": "after-456",
            })
            print(result.status, result.header("X-Result"))
        digest, = demo.db.execute("SELECT password_hash FROM users WHERE id=21").fetchone()
        assert verify("after-456", digest)
        print(demo.db.execute("SELECT * FROM activity_logs").fetchall())
    finally:
        demo.db.close()

asyncio.run(evaluate())
```

Use unique integer account IDs. Omit `teams` for no membership, use `[None]` for a NULL team or supply a sequence of integer team IDs. Set `deleted=True` to soft-delete during provisioning. The session helper accepts any user ID and returns a complete Cookie header value. The request checks that the account still exists. Use `ttl=-1` to issue an expired session. Commit any direct SQLite fixture edits before requests.

The `X-Result` response header reports `ready` or `updated` (200), `unauthorized` (401), `wrong_password` (403), `invalid_form`, `reused_password` or `mismatch` (422), or `storage_error` (500 on a failed write).

## Evidence and choices

- **Recovered from snapshot.json.** GET /dashboard/security uses a card with three labeled required password fields. The updatePassword policy is static inference. It requires an unexpired verified cookie and non-deleted viewer before validation, strips unknown fields, measures each string in UTF-16 code units (8–100 inclusive), verifies the current password, rejects reuse and then checks confirmation. Success changes only the viewer's password hash and inserts UPDATE_PASSWORD when the single selected membership has a non-null team.
- **Chosen locally.** POST uses the same path, accepts multipart and URL-encoded forms, rejects duplicate or file-valued password inputs and preserves whitespace. Labels, styling, messages, response codes, GET authentication and the reduced team lookup are local choices. The scope excludes sign-out, account deletion and unrelated dashboard features.
- **Persistence.** SQLite uses local column types and defaults. Membership selection uses the lowest membership ID. The event uses the enum name verbatim and NULL for the unspecified IP address. The snapshot reports Promise.all with unknown atomicity. A single SQLite transaction serializes writes and rolls back the hash if logging fails. Passwords use salted PBKDF2-HMAC-SHA256. Random opaque session cookies reference a process-local registry and remain valid until expiry.
- **Limits.** Single-threaded local demonstration only. The trusted fixture API issues sessions directly. There is no login service, CSRF layer, rate limiting or production deployment setup. The supplied snapshot does not establish compatibility with original session or password encodings.

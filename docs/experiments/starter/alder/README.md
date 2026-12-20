# Orbit

Orbit is a local reconstruction of the SaaS starter described by `snapshot.json`. Run it in this directory with the supplied free-threaded Python environment.

```sh
export PYTHON_GIL=0
../demo-env/bin/python app.py --port 8080
```

Open [the demo](http://127.0.0.1:8080) and use **Sign Up** with an invented email and password. The CLI creates `demo.sqlite3` here. Pass `--db :memory:` for a temporary run or `--db another.sqlite3` for a separate persistent demo. No credentials or services are required. Keep this confined to localhost and use fictional data.

- **Team** creates invitations. Copy the invitation link into a private window and sign up with its email to accept. Return to the first window and refresh to see the member. No email leaves your machine.
- **General** updates the account. **Security** changes the password or soft-deletes the user. **Activity** shows the viewer's latest ten events.
- **Pricing** starts simulated checkout. Signed-out visitors go through sign-in or signup. A completed checkout returns to Team. **Manage Subscription** opens a local portal to activate, switch or cancel the plan.

## Verification

```sh
PYTHON_GIL=0 ../demo-env/bin/python -m unittest -v
```

Tests exercise the Chirp app in-process, including invalid sessions, HTML controls, isolated team writes, validation order, rollback, invitation acceptance, password replacement, soft deletion, checkout and webhook handling. A temporary SQLite file verifies persistence across restarts. The CLI test intercepts the server launch to check its bind address without opening a socket. Browser appearance and an actual listening server were outside this offline check.

## Code and test interface

`home.plume` and `pricing.plume` declare the public pages. Plume checks the offer records at render time. `templates/layout.html` holds the Kida shell, navigation, auth and dashboard forms. Chirp registers the GET and POST handlers in `app.py`. A worker thread handles each request's synchronous work under a per-site lock, with one SQLite connection. `accounts.py` handles accounts and membership. `schema.sql` mirrors the five snapshot tables and adds sessions and local checkout state. `payments.py` simulates the catalog, subscription handling and signed callbacks. Static assets are local.

`Site()` uses a fresh memory database. `Site(path)` opens a file. Use `.app` with Chirp's TestClient and `.db` for SQLite inspection. `.provision(uid, email, password, *, team_id=None, role="owner")` seeds a user and membership without activity. It returns the given team ID or creates and returns one. `.session(uid)` issues a full Cookie header value. Use `.actions[name]` for URLs.

| POST action | URL-encoded fields |
| --- | --- |
| signIn, signUp | email, password, optional inviteId, redirect and priceId |
| signOut | none |
| updateAccount | name, email |
| updatePassword | currentPassword, newPassword, confirmPassword |
| deleteAccount | password |
| inviteTeamMember | email, role (member or owner) |
| removeTeamMember | memberId (membership ID) |
| checkoutAction | priceId (price_base or price_plus) |
| customerPortalAction | none |

Action paths are `/actions/<name>`. POSTs return `X-Result` with `success`, `unauthenticated`, `invalid`, `credentials`, `same_password`, `mismatch`, `duplicate`, `no_team`, `already_member`, `pending`, `invitation`, `invalid_signature` or `provider_error`. Form success uses 303 redirects. Validation failures render an error on the relevant screen. Anonymous protected requests redirect to sign-in. The JSON APIs return a camelCase object or JSON null.

## Simulate provider callbacks

The fake checkout redirects straight to a one-use token on `GET /api/stripe/checkout?session_id=…`. Following that URL sets the viewer cookie and writes the team's trial. A missing token redirects to pricing and an unknown or expired one redirects to the local error screen.

This runnable example drives the checkout and subscription update without a network connection.

```python
import asyncio
from app import Site
from chirp.testing import TestClient

async def demo():
    site = Site()
    site.provision(7, "demo@example.org", "local-pass")
    client = TestClient(site.app)
    auth = {"Cookie": site.session(7)}
    start = await client.post(site.actions["checkoutAction"], headers=auth,
                              data={"priceId": "price_plus"})
    await client.get(start.header("Location"))
    customer = site.team(7)["stripe_customer_id"]
    body, headers = site.webhook_event(customer, "active", "price_plus")
    reply = await client.post("/api/stripe/webhook", body=body, headers=headers)
    print(reply.json, site.team(7)["plan_name"])
    site.db.close()

asyncio.run(demo())
```

Use `active` or `trialing` to set a plan, and `canceled` or `unpaid` to clear it. Unknown customers and unrelated events are acknowledged without writes. The demo-only HMAC key is public and has no relationship to Stripe. Customer, product and subscription IDs are deterministic. Session and checkout tokens use fresh randomness. No money moves.

## Reconstruction choices

- The snapshot contains static hints and no original styling, runtime data or secrets. Orbit branding, descriptive copy, colors, icons, offer perks, CLI terminal and sidebar wording are inferred. Home preserves the original technology headings as sample marketing content. The preview actually uses Plume, Kida, Chirp and SQLite. Server-rendered forms replace client loading skeletons.
- Pricing advertises seven days while checkout records fourteen, matching the separate observations. The simulator does not advance a billing clock. The login handoff remembers the selected plan in a five-minute local cookie. The portal and error page are local stand-ins.
- Session identity uses an opaque token checked against a stored digest, expiry and live user. Valid GETs renew the one-day lifetime. Passwords use salted PBKDF2. API output omits hashes. Team membership role is separate from the recorded signup account role of owner. The first membership determines the active team.
- The observed server checks require a viewer and team for team actions. No owner-only rule was visible. This demo allows members to invite and remove within that team. The UI hides self-removal. A scoped delete with no matching row still records the observed removal action. Do not rely on these inferred permission rules for production.
- Text membership IDs are converted to decimal integers. Email comparison is exact. Form length checks count UTF-16 units and ignore unrelated inputs. Login HTML retains its 50-character email limit while sign-in validation accepts up to 255. Signup has no server password maximum in the snapshot, unlike sign-in. The HTML password fields cap entry at 100.
- Failed writes roll back as a unit, including an invalid invitation during signup. The snapshot left transaction boundaries unresolved. Team names use the email prefix. Deleted email addresses gain a unique suffix. Account changes and password changes retain active sessions. Deletion revokes all sessions.

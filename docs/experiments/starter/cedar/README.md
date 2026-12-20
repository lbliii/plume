# Orbit local SaaS demo

Use the supplied Python environment from this directory. No installation or external services are required.

```sh
export PYTHON_GIL=0
../demo-env/bin/python app.py --database demo.sqlite3 --port 8000
```

Visit http://127.0.0.1:8000/ and create a disposable account with an example.org email address. Open Dashboard to invite another address. Use its pending link in a second browser profile to register the invited member. Change settings, view recent activity or visit Pricing to start a simulated subscription. Manage Subscription opens a local portal with cancellation and a link to switch plans.

Run the in-process checks with `PYTHON_GIL=0 ../demo-env/bin/python -m unittest -q`. They exercise Chirp's ASGI interface without a listening socket. SQLite saves accounts, membership, invitations, activity and billing changes across restarts. Pending provider sessions and browser sessions expire on restart.

## Structure

- Plume owns the landing page and pricing declarations. Kida renders the application shell, session-dependent navigation, forms and dashboard. The shell marks only trusted Plume output as safe.
- Chirp registers the page and API routes and form POST handlers in `app.py`. The local demo uses one worker and serializes SQLite access. `schema.sql` reflects the observed tables, columns, defaults and references. `accounts.py` handles form validation and persistence.
- `Site()` creates an isolated in-memory app. Pass a database file to persist it. `site.provision(1, "person@example.org", "test pass")` returns a new team ID. Pass `team_id=...` to use an existing team or create a particular ID and `role="member"` for a member. Delete that user's membership in a test to simulate a teamless viewer.
- Use `async with TestClient(site.app) as client` and pass `headers={"cookie": site.session(1)}` to authenticate. For expired sessions use `"session=" + site.token(1, 1)`. POST URL-encoded form data to `site.actions["updateAccount"]` or the corresponding camelCase action name. A successful POST returns X-Result `success`. Rejections return `unauthenticated`, `validation`, `invalid_credentials`, `invalid_password`, `same_password`, `password_mismatch`, `duplicate_email`, `no_team`, `already_member`, `pending_invitation`, `invalid_invitation` or `invalid_event`. Read the Location header to follow a redirect. GETs refresh valid cookies.
- The APIs return JSON using the observed camelCase model properties. Anonymous reads return JSON null. Password hashes are omitted.

## Simulated callbacks

Authenticated `checkoutAction` takes `priceId=price_base` or `priceId=price_plus`. Follow its Location once with the same user's cookie to simulate returning from checkout. For guests a two-minute cookie carries the selected price through the sign-in redirect. The same flow works from `/sign-up?redirect=checkout&priceId=price_plus` or sign-in. An empty session ID returns to pricing and an unknown ID redirects to the local error screen.

Example inside an authenticated test after checkout, using Python's json module and the same TestClient. The signature is a deterministic local test fixture. It has no authority outside this demo.

```python
team = json.loads((await client.get("/api/team", headers=headers)).text)
subscription = {
    "id": team["stripeSubscriptionId"], "customer": team["stripeCustomerId"],
    "status": "active", "plan": {"product": {"id": "prod_plus", "name": "Plus"}}
}
body = json.dumps({"type": "customer.subscription.updated",
                   "data": {"object": subscription}}).encode()
response = await client.post("/api/stripe/webhook", body=body,
                             headers=site.webhook_headers(body))
```

Use customer.subscription.deleted with status canceled, or status unpaid, to clear subscription, plan and product IDs while retaining the customer. Active and trialing apply the supplied plan. Other states and unhandled signed event types leave the database unchanged.

## Reconstruction decisions and limits

The static snapshot omits visuals, runtime data, exact messages and some control flow. Orbit branding, typography, feature descriptions, pricing benefits, labels outside the observed set and landing page commands are illustrative. The landing page retains the observed product technology headings. The demo itself runs on Python and SQLite. The deployment and code links lead to local signup and the command panel. Invitations use local links. There is no email delivery, deployment service or payment collection.

- The observed pricing fallback says seven trial days. The checkout hint specifies fourteen. The demo preserves both values and records trialing status, with no clock-driven renewal.
- Form lengths use UTF-16 units. Email checks approximate the observed validator and respect the database limit. Login controls keep the observed 50-character email limit, while the server accepts 255. Membership IDs accept digit strings from hidden HTML controls.
- Signup assigns the observed user role of owner even when the invitation sets a different membership role. The user's first membership determines the team. Activity shows the viewer's latest ten events. A delete targeting a membership outside that team changes no membership and still records the observed removal attempt.
- The snapshot does not resolve role policy. For this local experiment authenticated members can use team actions within their own team. This is an assumption requiring review before any real deployment. The dashboard omits a self-removal control. Account deletion soft-deletes the record, changes the stored email and removes that team's membership.
- Each POST uses one SQLite transaction. Failed invitation acceptance rolls back the newly inserted user. The original failure boundary is unknown. Session cookies use locally signed, expiring IDs with a fresh process secret. PBKDF2 hashes replace the unspecified source hash format. Callback completion requires the originating signed-in user to prevent a predictable local checkout token from granting account access.
- Use only synthetic data and localhost. This demo omits production protections such as CSRF tokens and load controls. No secrets or real provider configurations are needed.

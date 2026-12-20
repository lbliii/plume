"""Independent replay. Run once per frozen build, in a fresh process."""

import argparse
import asyncio
from contextlib import closing
from html.parser import HTMLParser
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

from chirp.testing import TestClient

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "saas"))
from probe_inputs import grid

# Selected visible copy and form controls from the pinned JSX, kept out of both briefs.
LOGIN = "email password redirect priceId inviteId"
PAGES = {
    "/": (["Build Your SaaS", "Faster Than Ever"], ""),
    "/pricing": (["Base", "Plus"], "priceId"),
    "/sign-in": (["Sign in to your account"], LOGIN),
    "/sign-up": (["Create your account"], LOGIN),
    "/dashboard": (["Team Settings"], "email role memberId"),
    "/dashboard/security": (
        ["Security Settings"],
        "currentPassword newPassword confirmPassword password",
    ),
    "/dashboard/general": (["General Settings"], "name email"),
    "/dashboard/activity": (["Activity Log"], ""),
}
API = {"checkout", "webhook", "team", "user"}


class Markup(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.words = []
        self.fields = set()
        self.posts = set()
        self.enabled = set()
        self.form = None
        self.feed(source)

    def handle_data(self, text):
        self.words.extend(text.split())

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == "form" and attr.get("method", "").lower() == "post":
            self.form = attr.get("action")
            self.posts.add(self.form)
        if tag == "button" and "disabled" not in attr:
            self.enabled.add(self.form)
        if tag in ("input", "select", "textarea"):
            self.fields.add(attr.get("name"))

    def handle_endtag(self, tag):
        if tag == "form":
            self.form = None

    def missing(self, path):
        labels, fields = PAGES[path]
        text = " ".join(self.words).lower()
        return [s for s in labels if s.lower() not in text] + sorted(
            set(fields.split()) - self.fields
        )


def fixture(site):
    for uid, email, team, role in (
        (7, "owner@example.org", 1, "owner"),
        (8, "member@example.org", 1, "member"),
        (99, "other@example.org", 2, "owner"),
    ):
        site.provision(uid, email, "original123", team_id=team, role=role)
    site.db.commit()


def prepare(site, probe):
    with site.db as db:
        if probe["actor"] == "no-team":
            db.execute("DELETE FROM team_members WHERE user_id=7")
        if probe["seed"] == "paid":
            db.execute("""UPDATE teams SET stripe_customer_id='cus', stripe_product_id='old',
                stripe_subscription_id='old', plan_name='Plus', subscription_status='active' WHERE id=1""")
        if probe["seed"] == "pending":
            db.execute("""INSERT INTO invitations(id,email,team_id,role,invited_by,status)
                        VALUES (3,'fresh@example.org',1,'member',7,'pending')""")
    uid = {"owner": 7, "member": 8, "no-team": 7, "guest": None}[probe["actor"]]
    return {"Cookie": site.session(uid)} if uid else {}


def state(db, initial):
    def rows(table):
        return [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id")]

    return dict(
        users=[
            [
                u["id"],
                u["name"] or "",
                u["email"],
                bool(u["deleted_at"]),
                u["password_hash"] != initial.get(u["id"], u["password_hash"]),
                u["role"],
            ]
            for u in rows("users")
        ],
        teams=[
            [
                t["id"],
                bool(t["stripe_customer_id"]),
                bool(t["stripe_subscription_id"]),
                bool(t["stripe_product_id"]),
                t["plan_name"] or "",
                t["subscription_status"] or "",
            ]
            for t in rows("teams")
        ],
        members=[[m["user_id"], m["team_id"], m["role"]] for m in rows("team_members")],
        invites=[
            [i["email"], i["team_id"], i["invited_by"], i["role"], i["status"]]
            for i in rows("invitations")
        ],
        audit=[
            [l["action"], l["team_id"], l["user_id"]] for l in rows("activity_logs")
        ],
    )


def webhook(site, name):
    customer = "none" if name == "unknown-customer" else "cus"
    status = "active" if "-" in name else name
    if hasattr(site, "webhook_event"):
        body, headers = site.webhook_event(customer, status)
    else:
        kind = "deleted" if status == "canceled" else "updated"
        item = {"plan": {"product": {"id": "base", "name": "Base"}}}
        obj = {
            "customer": customer,
            "id": "sub",
            "status": status,
            "items": {"data": [item]},
        }
        body = json.dumps(
            {"type": "customer.subscription." + kind, "data": {"object": obj}}
        ).encode()
        headers = site.webhook_headers(body)
    if name == "invalid-signature":
        headers = {"Content-Type": "application/json", "stripe-signature": "bad"}
    return {"headers": headers, "body": body}


def location(response):
    return urlsplit(response.header("location") or "").path


def decision(response, action):
    result = response.header("x-result")
    target = location(response)
    if not result or response.status >= 500:
        return "unexpected"
    if action.endswith("Action") and target == "/sign-in":
        return target
    if result != "success":
        return "reject"
    if target == "/api/stripe/checkout":
        return "checkout"
    if target.endswith("/portal"):
        return "portal"
    if action in {
        "signIn",
        "signUp",
        "deleteAccount",
        "checkoutAction",
        "customerPortalAction",
    }:
        return target
    return "success"


async def observe(site, probe, screens, posts):
    headers = prepare(site, probe)
    initial = dict(site.db.execute("SELECT id,password_hash FROM users"))
    action, name, fields = (probe[k] for k in ("action", "name", "fields"))
    async with TestClient(site.app) as client:
        if action == "page":
            path = fields["route"]
            response = await client.get(path, headers=headers)
            outcome = (
                "render"
                if response.status == 200 and response.body
                else location(response)
            )
            if probe["actor"] == (
                "owner" if path.startswith("/dashboard") else "guest"
            ):
                markup = Markup(response.body.decode())
                screens[path] = markup.missing(path)
                posts.update(markup.posts)
        elif action in {"user", "team"}:
            response = await client.get("/api/" + action, headers=headers)
            outcome = [response.status, (json.loads(response.body) or {}).get("id")]
        elif action == "checkout":
            url = "/api/stripe/checkout"
            if name == "invalid":
                url += "?session_id=bad"
            if name == "complete":
                start = await client.post(
                    site.actions["checkoutAction"],
                    headers=headers,
                    data={"priceId": "price_base"},
                )
                url = start.header("location")
                assert location(start) == "/api/stripe/checkout"
            response = await client.get(url, headers=headers)
            outcome = location(response)
        elif action == "webhook":
            response = await client.post("/api/stripe/webhook", **webhook(site, name))
            outcome = response.status
        else:
            response = await client.post(
                site.actions[action], headers=headers, data=fields
            )
            outcome = decision(response, action)
    session = "none"
    # Exclude middleware cookie refresh. Measure action writes and successful callback issuance.
    if action not in API | {"page"} or (action == "checkout" and name == "complete"):
        cookie = response.header("set-cookie") or ""
        if "session=" in cookie:
            session = "clear" if "max-age=0" in cookie.lower() else "set"
    return dict(outcome=outcome, session=session, **state(site.db, initial))


async def passwords(Site):
    reference = json.loads((ROOT.parent / "saas/grid-reference.json").read_text())
    categories = {
        "validation": "invalid",
        "invalid_password": "wrong-password",
        "credentials": "wrong-password",
        "same_password": "reuse",
        "password_mismatch": "mismatch",
        "success": "updated",
    }
    errors = []
    for probe, expected in zip(grid(), reference, strict=True):
        site = Site()
        mode = probe["mode"]
        fields = probe["fields"]
        with closing(site.db) as db:
            original = (
                "intentionally-wrong"
                if mode == "wrong-password"
                else fields.get("currentPassword", "placeholder")
            )
            site.provision(7, "owner@example.org", original)
            if mode == "no-team":
                with db:
                    db.execute("DELETE FROM team_members")
            headers = {} if mode == "anonymous" else {"Cookie": site.session(7)}

            def credential():
                return db.execute(
                    "SELECT password_hash FROM users WHERE id=7"
                ).fetchone()[0]

            before = credential()
            async with TestClient(site.app) as client:
                response = await client.post(
                    site.actions["updatePassword"], headers=headers, data=fields
                )
            result = response.header("x-result")
            observed = dict(
                name=probe["name"],
                mode=mode,
                outcome=categories.get(result, result),
                update=credential() != before,
                audit=bool(
                    db.execute(
                        "SELECT 1 FROM activity_logs WHERE action='UPDATE_PASSWORD'"
                    ).fetchone()
                ),
            )
            if observed != expected:
                errors.append(observed)
    return {"cases": len(reference), "differences": errors}


async def replay(build):
    sys.path.insert(0, str(ROOT / build))
    from app import Site

    screens, posts, records = {}, set(), []
    base = Site()
    fixture(base)
    snapshot = json.loads((ROOT / "snapshot.json").read_text())
    model_gaps = []
    invite_controls = {}
    with closing(base.db):
        for models in snapshot["structure"]["models"].values():
            for model in models:
                table = model["name"]
                columns = {
                    r[0]
                    for r in base.db.execute(
                        "SELECT name FROM pragma_table_info(?)", (table,)
                    )
                }
                model_gaps.extend(
                    table + "." + c["name"]
                    for c in model["columns"]
                    if c["name"] not in columns
                )
        for role, uid in (("owner", 7), ("member", 8)):
            async with TestClient(base.app) as client:
                dashboard = await client.get(
                    "/dashboard", headers={"Cookie": base.session(uid)}
                )
                assert dashboard.status == 200
                invite_controls[role] = (
                    base.actions["inviteTeamMember"] in Markup(dashboard.text).enabled
                )
        for line in (ROOT / "oracle.ndjson").read_text().splitlines():
            row = json.loads(line)
            site = Site()
            with closing(site.db):
                base.db.backup(site.db)
                probe = row["probe"]
                actual = await observe(site, probe, screens, posts)
                delta = {k: v for k, v in actual.items() if row["expected"][k] != v}
                action = probe["action"]
                group = (
                    "access"
                    if action == "page"
                    else "api"
                    if action in API
                    else "actions"
                )
                records.append(
                    dict(
                        group=group,
                        action=action,
                        name=probe["name"],
                        differences=delta,
                    )
                )
    missing = sorted(k for k, v in base.actions.items() if v not in posts)
    return dict(
        build=build,
        missing_columns=model_gaps,
        invite_button_enabled=invite_controls,
        missing_screen_markers=screens,
        unseen_form_actions=missing,
        observations=records,
        passwords=await passwords(Site),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("build", choices=["cedar", "alder"])
    parser.add_argument(
        "--check", action="store_true", help="Compare to the archived run"
    )
    args = parser.parse_args()
    result = asyncio.run(replay(args.build))
    if args.check:
        if result != json.loads((ROOT / f"{args.build}.json").read_text()):
            raise SystemExit(
                "Replay changed. Run without --check to see the new observations."
            )
        for group in ("access", "api", "actions"):
            rows = [r for r in result["observations"] if r["group"] == group]
            matches = sum(not r["differences"] for r in rows)
            print(f"{args.build} {group} matches {matches}/{len(rows)}")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))

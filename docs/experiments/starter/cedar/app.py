"""Local reconstruction of the SaaS starter. Run app.py --help."""
import argparse
import hashlib
import hmac
import json
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import kida
import plume
from chirp import App, AppConfig, Request, Response

from accounts import Accounts, Rejected
from billing import Gateway, PLANS

ROOT = Path(__file__).resolve().parent
PAGES = {
    "/": "Build Your SaaS", "/pricing": "Pricing", "/sign-in": "Sign in to your account",
    "/sign-up": "Create your account", "/dashboard": "Team Settings",
    "/dashboard/general": "General Settings", "/dashboard/security": "Security Settings",
    "/dashboard/activity": "Activity Log", "/error": "Checkout failed",
    "/demo/portal": "Manage Subscription",
}
FORMS = {
    "signIn": "/sign-in", "signUp": "/sign-up", "signOut": "/",
    "updateAccount": "/dashboard/general", "updatePassword": "/dashboard/security",
    "deleteAccount": "/dashboard/security", "inviteTeamMember": "/dashboard",
    "removeTeamMember": "/dashboard", "checkoutAction": "/pricing",
    "customerPortalAction": "/dashboard", "cancelDemo": "/demo/portal",
}
NOTICES = {
    "updateAccount": "Your account information has been saved.",
    "updatePassword": "Your password has been updated.",
    "inviteTeamMember": "Invitation created. Share the local link below.",
    "removeTeamMember": "Team list updated.",
    "cancelDemo": "The demo subscription has been canceled.",
}
TTL = 86400


def json_response(obj, status=200):
    return Response(json.dumps(obj), status, "application/json")


def redirect(path):
    return Response("", 303).with_header("Location", path)


def public(row):
    """Use the snapshot's property names for API responses."""
    if row is None:
        return None
    result = {}
    for key in row.keys():
        if key != "password_hash":
            first, *rest = key.split("_")
            result[first + "".join(p.title() for p in rest)] = row[key]
    return result


def age(value):
    stamp = datetime.fromisoformat(value).replace(tzinfo=timezone.utc)
    seconds = int(time.time() - stamp.timestamp())
    for unit, scale in (("day", 86400), ("hour", 3600), ("minute", 60)):
        n = seconds // scale
        if n:
            return f"{n} {unit}{'s' if n != 1 else ''} ago"
    return "Just now"


class Site(Accounts):
    actions = {name: "/actions/" + name for name in FORMS if name != "cancelDemo"}
    webhook_headers = staticmethod(Gateway.headers)

    def __init__(self, path=":memory:", *, port=8000):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript((ROOT / "schema.sql").read_text())
        self.secret = secrets.token_bytes(32)
        self.revoked = {}
        self.gateway = Gateway()
        self.env = kida.Environment(loader=kida.FileSystemLoader(str(ROOT)), autoescape=True)
        self.marketing = {url: plume.Page.load(ROOT / filename).render()
                          for url, filename in (("/", "home.plume"), ("/pricing", "pricing.plume"))}
        self.app = App(AppConfig(host="127.0.0.1", port=port, workers=1, max_request_body_size=65536))
        for path in (*PAGES, "/api/user", "/api/team", "/api/stripe/checkout", "/style.css"):
            self.app.route(path, name="get_" + path.replace("/", "_").replace(".", "_"))(self.get)
        for name, path in {**self.actions, "cancelDemo": "/actions/cancelDemo",
                           "webhook": "/api/stripe/webhook"}.items():
            self.app.route(path, methods=["POST"], name=name)(self.post)

    def sign(self, text):
        return hmac.new(self.secret, text.encode(), hashlib.sha256).hexdigest()

    def token(self, uid, expires=None, *, family=None):
        value = f"{uid}.{int(time.time()) + TTL if expires is None else expires}.{family or secrets.token_hex(12)}"
        return value + "." + self.sign(value)

    def session(self, uid):
        return "session=" + self.token(uid)

    def viewer(self, token):
        if not token or not token.isascii():
            return None
        try:
            value, sig = token.rsplit(".", 1)
            uid, expires, family = value.split(".")
            if family in self.revoked:
                return None
            if not hmac.compare_digest(sig, self.sign(value)) or int(expires) <= time.time():
                return None
            return self.one("SELECT * FROM users WHERE id=? AND deleted_at IS NULL", int(uid))
        except (ValueError, OverflowError):
            return None

    def team(self, user):
        if user is None:
            return None
        team = self.one("""SELECT t.* FROM teams t JOIN team_members m ON m.team_id=t.id
                           WHERE m.user_id=? ORDER BY m.id LIMIT 1""", user["id"])
        if not team:
            return None
        info = public(team)
        members = []
        for row in self.run("SELECT * FROM team_members WHERE team_id=? ORDER BY id", team["id"]):
            member = public(row)
            member["user"] = public(self.one("SELECT id,name,email FROM users WHERE id=?", row["user_id"]))
            members.append(member)
        info["teamMembers"] = members
        return info

    def render(self, path, user, query, error="", status=200):
        team = self.team(user) if path.startswith(("/dashboard", "/demo/")) else None
        logs, pending = [], []
        if path == "/dashboard/activity" and user:
            rows = self.run("""SELECT action,timestamp FROM activity_logs WHERE user_id=?
                               ORDER BY timestamp DESC,id DESC LIMIT 10""", user["id"])
            logs = [(row["action"].replace("_", " ").title(), age(row["timestamp"])) for row in rows]
        if path == "/dashboard" and team:
            for inv in self.run("SELECT id,email FROM invitations WHERE team_id=? AND status='pending'", team["id"]):
                pending.append((inv["email"], "/sign-up?" + urlencode({"inviteId": inv["id"], "email": inv["email"]})))
        hidden = {name: query.get(name, "") for name in ("redirect", "priceId", "inviteId")}
        suffix = urlencode({k: v for k, v in hidden.items() if v})
        html = self.env.get_template("layout.html").render(
            path=path, title=PAGES[path], content=self.marketing.get(path, ""),
            user=public(user), team=team, logs=logs, pending=pending,
            hidden=hidden, email=query.get("email", ""), suffix="?" + suffix if suffix else "",
            error=error, notice=NOTICES.get(query.get("notice"), ""), actions=self.actions,
            dashboard=path.startswith("/dashboard"), login=path in ("/sign-in", "/sign-up"),
            nav=[("/dashboard", "Team"), ("/dashboard/general", "General"),
                 ("/dashboard/activity", "Activity"), ("/dashboard/security", "Security")])
        return Response(html, status)

    def logged_in(self, response, uid, family=None):
        return response.with_cookie("session", self.token(uid, family=family), max_age=TTL)

    async def get(self, request: Request):
        path, query = request.path, request.query
        if path == "/style.css":
            return Response((ROOT / "style.css").read_text(), content_type="text/css")
        token = request.cookies.get("session")
        with self.lock, self.db:
            user = self.viewer(token)
            if path.startswith(("/dashboard", "/demo/")) and not user:
                response = redirect("/sign-in")
            elif path == "/api/user":
                response = json_response(public(user))
            elif path == "/api/team":
                response = json_response(self.team(user))
            elif path == "/api/stripe/checkout":
                sid = query.get("session_id")
                if not sid:
                    response = redirect("/pricing")
                elif user and self.gateway.complete(self.db, sid, user["id"]):
                    response = redirect("/dashboard")
                else:
                    response = redirect("/error")
            elif (path == "/sign-in" and not query.get("redirect") and
                  request.cookies.get("demo_plan") in PLANS):
                # Retain the chosen plan across the observed /sign-in redirect.
                intent = {"redirect": "checkout", "priceId": request.cookies["demo_plan"]}
                response = self.render(path, user, intent).without_cookie("demo_plan")
            else:
                response = self.render(path, user, query)
            if user:
                response = self.logged_in(response, user["id"], token.split(".")[2])
            elif token:
                response = response.without_cookie("session")
            return response.with_header("Cache-Control", "private, no-store")

    def webhook(self, body, signature):
        try:
            with self.lock, self.db:
                self.gateway.receive(self.db, body, signature)
            return json_response({"received": True}).with_header("X-Result", "success")
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, sqlite3.IntegrityError):
            return json_response({"error": "Invalid local event or signature."}, 400).with_header("X-Result", "invalid_event")

    async def post(self, request: Request):
        if request.path == "/api/stripe/webhook":
            return self.webhook(await request.body(), request.headers.get("stripe-signature", ""))
        action = request.path.rsplit("/", 1)[-1]
        try:
            data = dict(await request.form())
        except ValueError:
            data = {}
        data = {k: v for k, v in data.items() if isinstance(v, str)}
        token = request.cookies.get("session")
        with self.lock:
            user = self.viewer(token)
            try:
                with self.db:
                    response = self.execute(action, data, user, token)
            except Rejected as error:
                if error.code == "unauthenticated":
                    response = redirect("/sign-in")
                    if action == "checkoutAction" and data.get("priceId") in PLANS:
                        response = response.with_cookie("demo_plan", data["priceId"], max_age=120)
                    if token:
                        response = response.without_cookie("session")
                else:
                    response = self.render(FORMS[action], user, data, str(error), error.status)
                return response.with_header("X-Result", error.code)
            return response.with_header("X-Result", "success")

    def execute(self, action, data, user, token):
        if action in ("signIn", "signUp"):
            uid, team_id = self.authenticate(data, action == "signUp")
            target = "/dashboard"
            if data.get("redirect") == "checkout" and team_id:
                price = data.get("priceId")
                target = self.gateway.create(uid, team_id, price) if price in PLANS else "/pricing"
            return self.logged_in(redirect(target), uid)
        if not user:
            raise Rejected("unauthenticated", "Please sign in.")
        if action in ("customerPortalAction", "checkoutAction", "cancelDemo"):
            team = self.team(user)
            if not team:
                raise Rejected("no_team", "A team is required to manage billing.", 403)
            if action == "checkoutAction":
                price = data.get("priceId")
                if price not in PLANS:
                    raise Rejected("validation", "Choose an available plan.")
                return redirect(self.gateway.create(user["id"], team["id"], price))
            if not team["stripeCustomerId"] or not team["stripeProductId"]:
                return redirect("/pricing")
            if action == "customerPortalAction":
                return redirect("/demo/portal")
            body = json.dumps({"type": "customer.subscription.deleted", "data": {"object": {
                "customer": team["stripeCustomerId"], "status": "canceled"}}}).encode()
            self.gateway.receive(self.db, body, self.webhook_headers(body)["Stripe-Signature"])
        else:
            self.edit(action, user, data)
        if action in ("signOut", "deleteAccount"):
            self.revoked = {k: t for k, t in self.revoked.items() if t > time.time()}
            self.revoked[token.split(".")[2]] = time.time() + TTL
            return redirect("/" if action == "signOut" else "/sign-in").without_cookie("session")
        return redirect(("/dashboard" if action == "cancelDemo" else FORMS[action]) + "?notice=" + action)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", default="demo.sqlite3")
    parser.add_argument("--port", type=int, default=8000)
    options = parser.parse_args()
    site = Site(options.database, port=options.port)
    try:
        site.app.run()
    finally:
        site.db.close()

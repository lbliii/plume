"""Run with PYTHON_GIL=0 python app.py. All data and billing stay on this machine."""
import argparse
import asyncio
import json
import sqlite3
import threading
import time
from urllib.parse import urlencode

import kida
from chirp import App, AppConfig, Request, Response
from plume import Page

from accounts import Accounts, DAY, ROOT, Reject, digest, public, require_team
from payments import LocalBilling, OFFERS, PRICES

SCREENS = {
    "/": "Build Your SaaS", "/pricing": "Pricing", "/sign-up": "Create an account",
    "/sign-in": "Sign in to your account", "/dashboard": "Team Settings",
    "/dashboard/activity": "Activity Log", "/dashboard/general": "General Settings",
    "/dashboard/security": "Security Settings", "/local/portal": "Manage Subscription",
    "/error": "Checkout unavailable",
}
NAV = {"/dashboard": "Team", "/dashboard/general": "General",
       "/dashboard/activity": "Activity", "/dashboard/security": "Security"}
FORMS = {
    "signIn": "/sign-in", "signUp": "/sign-up", "signOut": "/",
    "updateAccount": "/dashboard/general", "updatePassword": "/dashboard/security",
    "deleteAccount": "/dashboard/security", "inviteTeamMember": "/dashboard",
    "removeTeamMember": "/dashboard", "checkoutAction": "/pricing",
    "customerPortalAction": "/dashboard",
}
MESSAGES = {
    "updatePassword": "Your password was changed.", "updateAccount": "Account updated.",
    "inviteTeamMember": "Invitation created. Share the local link below.",
    "removeTeamMember": "Team list updated.", "portal": "Subscription updated.",
}
CALLBACK = "/api/stripe/checkout"
HOOK = "/api/stripe/webhook"


def redirect(target):
    return Response(status=303, headers=(("Location", target),))


def payload(data, status=200):
    return Response(json.dumps(data), status=status, content_type="application/json")


def cookie(response, token):
    return response.with_cookie("session", token, max_age=DAY, httponly=True, samesite="lax")


class Site(Accounts, LocalBilling):
    def __init__(self, path=":memory:"):
        super().__init__(path)
        self.lock = threading.Lock()
        self.actions = {name: "/actions/" + name for name in FORMS}
        self.routes = {path: name for name, path in self.actions.items()}
        self.views = kida.Environment(loader=kida.FileSystemLoader(str(ROOT / "templates")))
        self.pages = {"/": Page.load(ROOT / "home.plume"), "/pricing": Page.load(ROOT / "pricing.plume")}
        self.app = App(AppConfig(static_dir=ROOT / "static", template_dir=ROOT / "templates",
                                 workers=1, sse_lifecycle=False, max_request_body_size=65536), kida_env=self.views)
        for i, path in enumerate([*SCREENS, "/api/user", "/api/team", CALLBACK]):
            self.app.route(path, name="screen_" + str(i))(self.get)
        for i, path in enumerate([*self.routes, HOOK, "/local/portal"]):
            self.app.route(path, methods=["POST"], name="submit_" + str(i))(self.post)

    def render(self, path, user, params, error="", status=200):
        uid = user["id"] if user else None
        team = self.team_info(uid) if uid else None
        invites = []
        if team and path == "/dashboard":
            for row in self.run("""select * from invitations where team_id=? and status='pending'
                                  and invited_by=? order by id desc""", team["id"], uid):
                query = urlencode({"inviteId": row["id"], "email": row["email"]})
                invites.append({"email": row["email"], "url": "/sign-up?" + query})
        hidden = {key: params.get(key, "") for key in ("redirect", "priceId", "inviteId")}
        auth_query = urlencode({k: v for k, v in hidden.items() if v})
        inputs = {"offers": OFFERS, "authenticated": bool(uid)} if path == "/pricing" else {}
        body = self.pages[path].render(inputs) if path in self.pages else ""
        html = self.views.get_template("layout.html").render(
            title=SCREENS[path], path=path, actions=self.actions, nav=NAV,
            user=public(user), team=team, invites=invites, error=error,
            success=MESSAGES.get(params.get("saved")), content=kida.Markup(body),
            hidden=hidden, suffix="?" + auth_query if auth_query else "",
            email=params.get("email", ""), prices=PRICES,
            activity=self.activity(uid) if path == "/dashboard/activity" else [],
        )
        return Response(html, status=status)

    async def get(self, request: Request):
        return await asyncio.to_thread(self.handle, request, None)

    async def post(self, request: Request):
        data = await request.body() if request.path == HOOK else await request.form()
        return await asyncio.to_thread(self.handle, request, data)

    def handle(self, request, data):
        with self.lock:
            path = request.path
            token = request.cookies.get("session", "")
            viewer = self.viewer(token)
            try:
                with self.db:
                    if request.method in ("GET", "HEAD"):
                        query = dict(request.query.items())
                        plan = request.cookies.get("local_plan")
                        if path == "/sign-in" and plan in PRICES and not query.get("redirect"):
                            query.update(redirect="checkout", priceId=plan)
                            response = self.read(path, viewer, token, query).without_cookie("local_plan")
                        else:
                            response = self.read(path, viewer, token, query)
                    elif path == HOOK:
                        self.receive(data, request.headers.get("stripe-signature", ""))
                        response = payload({"received": True})
                    else:
                        response = self.submit(path, viewer, token, data)
                result = "success"
            except (Reject, sqlite3.IntegrityError) as exc:
                failure = exc if isinstance(exc, Reject) else Reject(
                    "duplicate", "That email is already in use.", 409)
                result = failure.category
                if path == HOOK:
                    response = payload({"error": failure.message}, 400)
                elif result == "unauthenticated":
                    response = redirect("/sign-in")
                    if path == self.actions["checkoutAction"] and data.get("priceId") in PRICES:
                        response = response.with_cookie("local_plan", data["priceId"], max_age=300)
                else:
                    page = FORMS.get(self.routes.get(path), "/local/portal")
                    response = self.render(page, viewer, data, failure.message, failure.status)
            if request.method == "POST":
                response = response.with_header("X-Result", result)
            return response.with_header("Cache-Control", "no-store")

    def read(self, path, user, token, query):
        if path == CALLBACK:
            session_id = query.get("session_id")
            if not session_id:
                return redirect("/pricing")
            uid = self.complete(session_id)
            return cookie(redirect("/dashboard"), self.issue(uid)) if uid else redirect("/error")
        if not user and (path.startswith("/dashboard") or path == "/local/portal"):
            response = redirect("/sign-in")
        elif path == "/api/user":
            response = payload(public(user))
        elif path == "/api/team":
            response = payload(self.team_info(user["id"]) if user else None)
        else:
            response = self.render(path, user, query)
        if user:
            self.run("update sessions set expires=? where digest=?", int(time.time()) + DAY, digest(token))
            return cookie(response, token)
        return response.without_cookie("session") if token else response

    def submit(self, path, user, token, data):
        action = self.routes.get(path)
        if action in ("signIn", "signUp"):
            uid = self.signin(data) if action == "signIn" else self.signup(data)
            target = "/dashboard"
            if data.get("redirect") == "checkout":
                target = self.checkout(uid, data.get("priceId"))
            return cookie(redirect(target), self.issue(uid))
        if not user:
            raise Reject("unauthenticated", "Sign in first.", 401)
        uid = user["id"]
        team = self.team(uid)
        if action == "signOut":
            self.log(uid, team["id"] if team else None, "SIGN_OUT")
            self.run("delete from sessions where digest=?", digest(token))
            return redirect("/").without_cookie("session")
        if action == "checkoutAction":
            return redirect(self.checkout(uid, data.get("priceId")))
        if action == "customerPortalAction":
            require_team(team)
            if not team["stripe_customer_id"] or not team["stripe_product_id"]:
                return redirect("/pricing")
            return redirect("/local/portal")
        if path == "/local/portal":
            require_team(team)
            if not team["stripe_customer_id"] or data.get("status") not in ("active", "canceled"):
                raise Reject("invalid", "Select a valid subscription change.")
            price = data.get("priceId")
            if price not in PRICES:
                raise Reject("invalid", "Choose an available plan.")
            raw, headers = self.webhook_event(team["stripe_customer_id"], data["status"], price)
            self.receive(raw, headers["stripe-signature"])
            return redirect("/dashboard?saved=portal")
        self.account_action(action, user, data)
        if action == "deleteAccount":
            return redirect("/sign-in").without_cookie("session")
        return redirect(FORMS[action] + "?saved=" + action)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="Loopback SaaS starter demo")
    cli.add_argument("--db", default=str(ROOT / "demo.sqlite3"))
    cli.add_argument("--port", type=int, default=8080)
    args = cli.parse_args()
    Site(args.db).app.run(host="127.0.0.1", port=args.port)

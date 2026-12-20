"""Black-box requests backed by isolated SQLite state."""
import unittest

from chirp.testing import TestClient

from app import SCREENS, Site


def cookie(response):
    return {"Cookie": response.header("Set-Cookie").split(";")[0]}


class Demo(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.site = Site()
        self.addCleanup(self.site.db.close)
        self.client = TestClient(self.site.app)
        self.tid = self.site.provision(41, "one@example.com", "password")
        self.auth = {"Cookie": self.site.session(41)}

    async def submit(self, action, result="success", headers=None, **fields):
        response = await self.client.post(self.site.actions[action], data=fields,
                                          headers=self.auth if headers is None else headers)
        self.assertEqual(response.header("X-Result"), result, (response.status, response.body[:150]))
        return response

    async def test_routes(self):
        for path, label in SCREENS.items():
            page = await self.client.get(path, headers=self.auth)
            self.assertEqual(page.status, 200, path)
            self.assertIn(label, page.text)
        for path in ("/static/style.css", "/static/ui.js"):
            self.assertEqual((await self.client.get(path)).status, 200)
        for path in ("/api/user", "/api/team"):
            self.assertIsNone((await self.client.get(path)).json)
            page = await self.client.get(path, headers=self.auth)
            self.assertNotIn("password", page.text.lower())
        self.assertIn("No activity yet", (await self.client.get("/dashboard/activity", headers=self.auth)).text)
        for path in ("/dashboard", "/dashboard/activity", "/dashboard/general", "/dashboard/security"):
            self.assertEqual((await self.client.get(path)).header("Location"), "/sign-in")
        self.site.db.execute("update sessions set expires=0")
        self.assertIsNone((await self.client.get("/api/user", headers=self.auth)).json)
        await self.submit("updateAccount", "unauthenticated")

    async def test_login(self):
        account = {"email": "new@example.com", "password": "passphrase"}
        signup = await self.submit("signUp", headers={}, **account)
        self.assertEqual(signup.header("Location"), "/dashboard")
        self.auth = cookie(signup)
        team = (await self.client.get("/api/team", headers=self.auth)).json
        self.assertEqual(team["teamMembers"][0]["role"], "owner")
        await self.submit("signUp", "duplicate", **account)
        await self.submit("signOut")
        await self.submit("updatePassword", "unauthenticated")
        await self.submit("signIn", "credentials", email=account["email"], password="not-correct")
        signed = await self.submit("signIn", headers={}, **account)
        self.auth = cookie(signed)
        await self.submit("deleteAccount", "credentials", password="not-correct")
        await self.submit("deleteAccount", password=account["password"])
        self.assertIsNone((await self.client.get("/api/user", headers=self.auth)).json)
        self.assertTrue(self.site.one("select * from users where deleted_at is not null"))
        self.assertFalse(self.site.one("select * from team_members where team_id=?", team["id"]))
        await self.submit("signUp", headers={}, **account)

    async def test_account(self):
        await self.submit("updateAccount", "invalid", name="🙂" * 51, email="a@host.io")
        await self.submit("updateAccount", name="<img src=x>", email="a@host.io", role="admin")
        user = (await self.client.get("/api/user", headers=self.auth)).json
        self.assertEqual(user["role"], "owner")
        self.assertIn("&lt;img", (await self.client.get("/dashboard/general", headers=self.auth)).text)
        await self.submit("updatePassword", "invalid", currentPassword="foo")
        await self.submit("updatePassword", "credentials", currentPassword="incorrect",
                          newPassword="incorrect", confirmPassword="mismatch")
        await self.submit("updatePassword", "same_password", currentPassword="password",
                          newPassword="password", confirmPassword="mismatch")
        await self.submit("updatePassword", "mismatch", currentPassword="password",
                          newPassword="different", confirmPassword="mismatch")
        await self.submit("updatePassword", currentPassword="password",
                          newPassword="different", confirmPassword="different")
        await self.submit("signIn", email="a@host.io", password="different")
        self.site.db.execute("delete from team_members")
        await self.submit("updateAccount", name="Ada", email="a@host.io")
        await self.submit("inviteTeamMember", "no_team", email="b@host.io", role="member")
        self.assertEqual(len(self.site.activity(41)), 3)

    async def test_team(self):
        invite = dict(email="guest@host.io", role="member")
        await self.submit("inviteTeamMember", "invalid", email="a@host.io", role="staff")
        await self.submit("inviteTeamMember", "already_member", email="one@example.com", role="member")
        await self.submit("inviteTeamMember", **invite)
        await self.submit("inviteTeamMember", "pending", **invite)
        await self.submit("signUp", "invitation", inviteId="1", email="wrong@host.io", password="password")
        self.assertIsNone(self.site.one("select * from users where email='wrong@host.io'"))
        joined = await self.submit("signUp", headers={}, inviteId="1", email=invite["email"], password="password")
        info = (await self.client.get("/api/team", headers=cookie(joined))).json
        guest = info["teamMembers"][1]
        self.assertEqual(guest["role"], "member")
        self.assertEqual(self.site.one("select status from invitations")[0], "accepted")
        self.site.provision(55, "other@example.com", "secretphrase")
        await self.submit("removeTeamMember", headers={"Cookie": self.site.session(55)}, memberId=str(guest["id"]))
        self.assertEqual(len(self.site.team_info(41)["teamMembers"]), 2)
        await self.submit("removeTeamMember", memberId=str(guest["id"]))
        self.assertIsNone((await self.client.get("/api/team", headers=cookie(joined))).json)
        for i in range(12):
            self.site.log(41, self.tid, "SIGN_IN")
        self.assertEqual(len(self.site.activity(41)), 10)
        self.assertNotIn("Invited a team member", (await self.client.get("/dashboard/activity", headers=self.auth)).text)

    async def test_billing(self):
        self.assertEqual((await self.submit("customerPortalAction")).header("Location"), "/pricing")
        self.assertEqual((await self.client.get("/api/stripe/checkout")).header("Location"), "/pricing")
        checkout = await self.submit("checkoutAction", priceId="price_base")
        target = checkout.header("Location")
        callback = await self.client.get(target)
        self.assertEqual(callback.header("Location"), "/dashboard")
        self.assertEqual((await self.client.get(target)).header("Location"), "/error")
        self.assertEqual(self.site.team(41)["subscription_status"], "trialing")
        portal = await self.submit("customerPortalAction")
        self.assertEqual(portal.header("Location"), "/local/portal")
        portal_response = await self.client.post("/local/portal", data={"priceId":"price_plus", "status":"active"},
                                                 headers=self.auth)
        self.assertEqual(portal_response.header("X-Result"), "success")
        self.assertEqual(self.site.team(41)["plan_name"], "Plus")
        body, headers = self.site.webhook_event(self.site.team(41)["stripe_customer_id"], "canceled")
        bad = await self.client.post("/api/stripe/webhook", body=body)
        self.assertEqual(bad.status, 400)
        self.assertEqual(self.site.team(41)["plan_name"], "Plus")
        ok = await self.client.post("/api/stripe/webhook", body=body, headers=headers)
        self.assertEqual(ok.json, {"received": True})
        self.assertIsNone(self.site.team(41)["stripe_subscription_id"])
        self.assertEqual(self.site.team(41)["subscription_status"], "canceled")
        account = await self.submit("signIn", headers={}, email="one@example.com", password="password",
                                    redirect="checkout", priceId="price_plus")
        self.assertIn("session_id=", account.header("Location"))

    async def test_guest_checkout(self):
        pricing = await self.client.get("/pricing")
        self.assertIn("$8", pricing.text)
        self.assertIn("$12", pricing.text)
        start = await self.submit("checkoutAction", "unauthenticated", headers={}, priceId="price_plus")
        self.assertEqual(start.header("Location"), "/sign-in")
        login = await self.client.get("/sign-in", headers=cookie(start))
        self.assertIn('name="priceId" value="price_plus"', login.text)
        self.assertIn('name="redirect" value="checkout"', login.text)
        self.assertIn('/sign-up?redirect=checkout', login.text)
        created = await self.submit("signUp", headers={}, email="pay@host.io", password="passphrase",
                                    redirect="checkout", priceId="price_plus")
        completed = await self.client.get(created.header("Location"))
        team = (await self.client.get("/api/team", headers=cookie(completed))).json
        self.assertEqual(team["planName"], "Plus")


class Launch(unittest.TestCase):
    def test_cli_is_loopback_only(self):
        import runpy
        from unittest.mock import patch

        with patch("sys.argv", ["app.py", "--db", ":memory:", "--port", "8749"]), patch("chirp.App.run") as run:
            runpy.run_path("app.py", run_name="__main__")
            run.assert_called_once_with(host="127.0.0.1", port=8749)

    def test_restart(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        with TemporaryDirectory(dir=".") as temp:
            path = Path(temp) / "test.sqlite3"
            first = Site(path)
            with first.db:
                user = first.signup({"email": "save@host.io", "password": "passphrase"})
            token = first.session(user).split("=")[1]
            first.db.close()
            second = Site(path)
            try:
                self.assertEqual(second.viewer(token)["email"], "save@host.io")
                self.assertEqual(second.team_info(user)["teamMembers"][0]["role"], "owner")
                self.assertEqual(second.activity(user)[0]["action"], "SIGN_UP")
            finally:
                second.db.close()

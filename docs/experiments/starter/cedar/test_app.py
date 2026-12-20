import json
import tempfile
import unittest
from pathlib import Path

from chirp.testing import TestClient

from app import PAGES, Site


def with_client(test):
    async def run(self):
        async with TestClient(self.site.app) as self.client:
            await test(self)
    return run


class DemoTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.site = Site()
        self.addCleanup(self.site.db.close)
        self.credentials = {"email": "person@example.org", "password": "long enough"}

    async def action(self, operation, result="success", cookie=None, **data):
        headers = {"cookie": cookie} if cookie else {}
        response = await self.client.post(self.site.actions[operation], data=data, headers=headers)
        self.assertEqual(response.header("x-result"), result, (operation, response.status))
        return response

    async def get(self, url, cookie=None):
        return await self.client.get(url, headers={"cookie": cookie} if cookie else {})

    @with_client
    async def test_routes(self):
        self.site.provision(40, **self.credentials)
        valid = self.site.session(40)
        for path, title in PAGES.items():
            response = await self.get(path, valid)
            self.assertEqual(response.status, 200, path)
            self.assertIn(title, response.text)
            if path.startswith("/dashboard"):
                self.assertEqual((await self.get(path)).header("location"), "/sign-in")
        self.assertIn("No activity yet", (await self.get("/dashboard/activity", valid)).text)
        self.assertIn("price_plus", (await self.get("/pricing")).text)
        self.assertIn('name="priceId" value="price_base"',
                      (await self.get("/sign-up?priceId=price_base")).text)
        for path in ("/api/team", "/api/user"):
            self.assertEqual((await self.get(path)).text, "null")
            self.assertNotIn("password", (await self.get(path, valid)).text)
        self.assertIn(".hero", (await self.get("/style.css")).text)

    @with_client
    async def test_account(self):
        signup = await self.action("signUp", **self.credentials)
        cookie = signup.header("set-cookie").split(";")[0]
        await self.action("signUp", "duplicate_email", **self.credentials)
        await self.action("updateAccount", "unauthenticated", cookie=cookie+"x")
        await self.action("updateAccount", "unauthenticated", cookie="session="+self.site.token(1, 1))
        await self.action("updateAccount", "validation", cookie, name="🚀"*51, email="new@example.org")
        await self.action("updateAccount", cookie=cookie, name="<script>x</script>", email="new@example.org", role="other")
        general = await self.get("/dashboard/general", cookie)
        self.assertNotIn("<script>x</script>", general.text)
        self.assertEqual(json.loads((await self.get("/api/user", cookie)).text)["role"], "owner")
        current = self.credentials["password"]
        args = {"currentPassword": current, "newPassword": current, "confirmPassword": "different"}
        await self.action("updatePassword", "invalid_password", cookie, **(args | {"currentPassword": "wrong one"}))
        await self.action("updatePassword", "same_password", cookie, **args)
        args["newPassword"] = "new secret"
        await self.action("updatePassword", "password_mismatch", cookie, **args)
        args["confirmPassword"] = args["newPassword"]
        await self.action("updatePassword", cookie=cookie, **args)
        renewed = general.header("set-cookie").split(";")[0]
        await self.action("signOut", cookie=cookie)
        self.assertEqual((await self.get("/api/user", renewed)).text, "null")
        self.assertEqual((await self.get("/api/user", cookie)).text, "null")
        await self.action("signIn", "invalid_credentials", email="new@example.org", password=current)
        login = await self.action("signIn", email="new@example.org", password="new secret")
        cookie = login.header("set-cookie").split(";")[0]
        await self.action("deleteAccount", "invalid_password", cookie, password=current)
        result = await self.action("deleteAccount", cookie=cookie, password="new secret")
        self.assertEqual(result.header("location"), "/sign-in")
        self.assertIsNone(self.site.membership(1))
        self.assertIsNotNone(self.site.one("SELECT deleted_at FROM users")[0])
        self.assertEqual((await self.get("/api/user", self.site.session(1))).text, "null")
        self.assertEqual([r[0] for r in self.site.run("SELECT action FROM activity_logs ORDER BY id")],
                         ["CREATE_TEAM", "SIGN_UP", "UPDATE_ACCOUNT", "UPDATE_PASSWORD", "SIGN_OUT", "SIGN_IN", "DELETE_ACCOUNT"])

    @with_client
    async def test_membership(self):
        team = self.site.provision(90, **self.credentials)
        self.site.provision(91, "other@example.org", "12345678")
        cookie = self.site.session(90)
        invitee = "invitee@example.org"
        await self.action("inviteTeamMember", "already_member", cookie, role="member", email=self.credentials["email"])
        await self.action("inviteTeamMember", cookie=cookie, role="member", email=invitee)
        await self.action("inviteTeamMember", "pending_invitation", cookie, role="member", email=invitee)
        self.assertIn("inviteId=1", (await self.get("/dashboard", cookie)).text)
        await self.action("signUp", "invalid_invitation", email="wrong@example.org", password="12345678", inviteId="1")
        self.assertEqual(self.site.one("SELECT count(*) FROM users")[0], 2)
        await self.action("signUp", email=invitee, password="12345678", inviteId="1")
        self.assertEqual(self.site.one("SELECT status FROM invitations")[0], "accepted")
        member = self.site.membership(92)
        self.assertEqual((member["role"], member["team_id"]), ("member", team))
        await self.action("removeTeamMember", cookie=cookie, memberId=str(self.site.membership(91)["id"]))
        self.assertIsNotNone(self.site.membership(91))
        await self.action("removeTeamMember", cookie=cookie, memberId=str(member["id"]))
        self.assertIsNone(self.site.membership(92))
        await self.action("inviteTeamMember", "no_team", self.site.session(92), role="member", email=invitee)
        await self.action("updateAccount", cookie=self.site.session(92), name="Guest", email=invitee)
        self.assertEqual(self.site.one("SELECT count(*) FROM activity_logs WHERE user_id=92")[0], 2)

    @with_client
    async def test_billing(self):
        self.site.provision(4, **self.credentials)
        cookie = self.site.session(4)
        guest = await self.action("checkoutAction", "unauthenticated", priceId="price_base")
        page = await self.get(guest.header("location"), guest.header("set-cookie").split(";")[0])
        self.assertIn('name="priceId" value="price_base"', page.text)
        self.assertEqual((await self.action("customerPortalAction", cookie=cookie)).header("location"), "/pricing")
        self.assertEqual((await self.get("/api/stripe/checkout")).header("location"), "/pricing")
        checkout = await self.action("checkoutAction", cookie=cookie, priceId="price_plus")
        url = checkout.header("location")
        self.assertEqual((await self.get(url, cookie)).header("location"), "/dashboard")
        self.assertEqual((await self.get(url, cookie)).header("location"), "/error")
        self.assertEqual((await self.action("customerPortalAction", cookie=cookie)).header("location"), "/demo/portal")
        team = self.site.one("SELECT * FROM teams")
        self.assertEqual(team["plan_name"], "Plus")
        data = {"id": "sub_test", "status": "active", "customer": team["stripe_customer_id"],
                "plan": {"product": {"id": "prod_base", "name": "Base"}}}
        body = json.dumps({"type": "customer.subscription.updated", "data": {"object": data}}).encode()
        path = "/api/stripe/webhook"
        self.assertEqual((await self.client.post(path, body=body)).status, 400)
        result = await self.client.post(path, body=body, headers=self.site.webhook_headers(body))
        self.assertEqual(json.loads(result.text), {"received": True})
        self.assertEqual(self.site.one("SELECT plan_name FROM teams")[0], "Base")
        await self.client.post("/actions/cancelDemo", headers={"cookie": cookie})
        team = self.site.one("SELECT * FROM teams")
        self.assertEqual(team["subscription_status"], "canceled")
        self.assertIsNone(team["stripe_product_id"])

    def test_persistence(self):
        with tempfile.TemporaryDirectory(dir=".") as directory:
            path = Path(directory) / "demo.db"
            first = Site(path)
            first.provision(8, **self.credentials)
            first.db.close()
            other = Site(path)
            try:
                self.assertIsNotNone(other.membership(8))
            finally:
                other.db.close()

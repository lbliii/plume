import asyncio
from functools import wraps
from unittest import TestCase

from chirp.testing import TestClient

if __package__:
    from .password import Demo, PATH, FIELDS, verify
else:
    from password import Demo, PATH, FIELDS, verify


def fields(current="old-demo", new="new-demo", confirm=None):
    return dict(zip(FIELDS, (current, new, new if confirm is None else confirm)))


def with_client(test):
    @wraps(test)
    def run(self):
        async def exercise():
            async with TestClient(self.demo.app) as self.client:
                await test(self)
        asyncio.run(exercise())
    return run


class PasswordTests(TestCase):
    def setUp(self):
        self.demo = Demo()
        self.db = self.demo.db
        self.addCleanup(self.db.close)
        self.demo.provision(15, "old-demo", teams=[42, 2])
        self.cookie = self.demo.session(15)

    def stored(self, uid):
        return self.db.execute("SELECT password_hash FROM users WHERE id=?", (uid,)).fetchone()[0]

    def logs(self):
        return self.db.execute("SELECT user_id, team_id, action FROM activity_logs").fetchall()

    async def post(self, expected, data, cookie=None):
        headers = {"cookie": self.cookie if cookie is None else cookie}
        response = await self.client.post(PATH, headers=headers, data=data)
        self.assertEqual(response.header("X-Result"), expected)
        self.assertNotIn("old-demo", response.text)
        self.assertNotIn("new-demo", response.text)

    @with_client
    async def test_authentication_before_validation(self):
        self.demo.provision(16, "deleted-user", deleted=True)
        before = self.db.total_changes
        for cookie in ["", self.cookie+"x", self.demo.session(15, ttl=-1),
                       self.demo.session(16), self.demo.session(999)]:
            await self.post("unauthorized", {"newPassword": "x"}, cookie)
        self.assertEqual(before, self.db.total_changes)

    @with_client
    async def test_validation_and_order(self):
        before = self.db.total_changes
        for field in FIELDS:
            for value in ["", "a"*7, "😀"*50+"a", ["old-demo", "old-demo"]]:
                await self.post("invalid_form", fields() | {field: value})
            await self.post("invalid_form", {k:v for k,v in fields().items() if k != field})
        await self.post("invalid_form", fields("incorrect", "tiny"))
        await self.post("wrong_password", fields("incorrect", "incorrect", "different"))
        await self.post("reused_password", fields("old-demo", "old-demo", "different"))
        await self.post("mismatch", fields(confirm="different"))
        self.assertEqual(before, self.db.total_changes)

    @with_client
    async def test_viewer_scope_and_session(self):
        self.demo.provision(16, "other-user", teams=[3])
        other = self.stored(16)
        before = self.db.execute("SELECT * FROM users WHERE id=15").fetchone()
        await self.post("updated", fields() | {"user_id": "16", "team_id": "3", "role": "owner"})
        after = self.db.execute("SELECT * FROM users WHERE id=15").fetchone()
        self.assertEqual(before[:3]+before[4:], after[:3]+after[4:])
        self.assertTrue(verify("new-demo", self.stored(15)))
        self.assertFalse(verify("old-demo", self.stored(15)))
        self.assertEqual(other, self.stored(16))
        await self.post("wrong_password", fields())
        self.assertEqual(self.logs(), [(15, 42, "UPDATE_PASSWORD")])

    @with_client
    async def test_boundaries_no_team(self):
        for uid, teams in [(16, []), (17, [None, 8])]:
            self.demo.provision(uid, "😀"*4, teams=teams)
            cookie = self.demo.session(uid)
            await self.post("updated", fields("😀"*4, "🌏"*50), cookie)
            await self.post("updated", fields("🌏"*50, " spaces "), cookie)
            self.assertTrue(verify(" spaces ", self.stored(uid)))
        self.assertEqual(self.logs(), [])

    @with_client
    async def test_page_and_multipart(self):
        headers = {"cookie": self.cookie}
        page = await self.client.get(PATH, headers=headers)
        self.assertEqual(page.status, 200)
        for key in FIELDS:
            self.assertIn(f'name="{key}"', page.text)
        self.assertEqual(page.text.count('type="password"'), 3)
        self.assertEqual(page.text.count('minlength="8" maxlength="100"'), 3)
        headers["content-type"] = "multipart/form-data; boundary=DemoBoundary"
        body = "".join(f'--DemoBoundary\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
                       for k,v in fields().items()) + "--DemoBoundary--\r\n"
        response = await self.client.post(PATH, headers=headers, body=body.encode())
        self.assertEqual(response.header("X-Result"), "updated")
        self.assertEqual(self.logs(), [(15, 42, "UPDATE_PASSWORD")])

    @with_client
    async def test_rollback_on_failed_log(self):
        self.db.execute("""CREATE TRIGGER fail BEFORE INSERT ON activity_logs
                           BEGIN SELECT raise(ABORT, 'forced'); END""")
        original = self.stored(15)
        await self.post("storage_error", fields())
        self.assertEqual(original, self.stored(15))
        self.assertEqual(self.logs(), [])

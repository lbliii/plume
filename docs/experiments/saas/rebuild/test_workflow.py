import asyncio
import unittest

from chirp.testing import TestClient


if __package__:
    from .workflow import FIELDS, PATH, Workflow, verify_password
else:
    from workflow import FIELDS, PATH, Workflow, verify_password

OLD = "start123"
NEW = "next 123"


def fields(current=OLD, new=NEW, confirm=NEW):
    return dict(zip(FIELDS, [current, new, confirm]))


class PasswordTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.flow = Workflow()
        self.db = self.flow.db
        self.addCleanup(self.db.close)
        self.flow.provision(9, OLD, email="<test>@example.test", teams=[0, 10])
        self.cookie = self.flow.session(9)
        self.client = TestClient(self.flow.app)

    def rows(self, table):
        return [dict(row) for row in self.db.execute(f"SELECT * FROM {table} ORDER BY id")]

    def state(self):
        return [self.rows(table) for table in ("users", "team_members", "teams", "activity_logs")]

    async def post(self, data, result, status=422, cookie=None):
        headers = {"cookie": self.cookie if cookie is None else cookie}
        before = self.state()
        response = await self.client.post(PATH, data=data, headers=headers)
        self.assertEqual(response.status, status)
        self.assertIn(f'data-result="{result}"', response.text)
        if status != 200:
            self.assertEqual(before, self.state())
        self.assertNotIn(OLD, response.text)
        self.assertNotIn(NEW, response.text)

    async def test_get(self):
        before = self.state()
        response = await self.client.get(PATH, headers={"cookie": self.cookie})
        self.assertEqual(response.status, 200)
        self.assertIn("&lt;test&gt;@example.test", response.text)
        self.assertEqual(response.text.count('type="password"'), 3)
        self.assertEqual(response.text.count('required minlength="8" maxlength="100"'), 3)
        for field in FIELDS:
            self.assertIn(f'name="{field}"', response.text)
        self.assertEqual(before, self.state())
        unauth = await self.client.get(PATH)
        self.assertEqual(unauth.status, 401)
        self.assertNotIn("<form", unauth.text)

    async def test_viewer_precedes_validation(self):
        self.flow.provision(8, OLD, deleted_at="yesterday")
        for cookie in ("", self.cookie + "x", self.flow.session(9, ttl=-1),
                       self.flow.session(8), self.flow.session(7)):
            await self.post({}, "unauthorized", 401, cookie)

    async def test_rejections_in_order(self):
        for field in FIELDS:
            values = fields("wrong123")
            del values[field]
            await self.post(values, "invalid")
            for bad in ["1234567", "😀" * 50 + "a", [OLD, OLD]]:
                await self.post({**values, field: bad}, "invalid")
        await self.post(fields("wrong123", "wrong123"), "incorrect", 403)
        await self.post(fields(OLD, OLD), "reused")
        await self.post(fields(OLD, NEW, "mismatch1"), "mismatch")

    async def test_target_and_log(self):
        self.flow.provision(6, OLD, teams=[5])
        before = self.state()
        await self.post(dict(fields(), user_id="6", team_id="5", role="owner"), "changed", 200)
        after = self.state()
        digest = after[0][1]["password_hash"]
        self.assertTrue(verify_password(NEW, digest))
        self.assertFalse(verify_password(OLD, digest))
        before[0][1]["password_hash"] = digest
        self.assertEqual(before[:3], after[:3])
        log, = after[3]
        self.assertEqual([log[k] for k in ("user_id", "team_id", "action", "ip_address")],
                         [9, 0, "UPDATE_PASSWORD", ""])
        await self.post(fields(), "incorrect", 403)

    async def test_utf16_limits_and_absent_team(self):
        for user, teams in [(10, []), (11, [None, 5])]:
            self.flow.provision(user, "😀" * 4, teams=teams)
            cookie = self.flow.session(user)
            new = "😀" * 50
            await self.post(fields("😀" * 4, new, new), "changed", 200, cookie)
            await self.post(fields(new, " " * 8, " " * 8), "changed", 200, cookie)
        self.assertEqual(self.rows("activity_logs"), [])

    async def test_multipart(self):
        body = "".join(f'--abc\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
                       for name, value in fields().items()) + "--abc--\r\n"
        headers = {"cookie": self.cookie, "content-type": "multipart/form-data; boundary=abc"}
        response = await self.client.post(PATH, body=body.encode(), headers=headers)
        self.assertEqual(response.status, 200)
        self.assertEqual(len(self.rows("activity_logs")), 1)

    async def test_rollback(self):
        self.db.execute("""CREATE TRIGGER fail BEFORE INSERT ON activity_logs
                           BEGIN SELECT RAISE(ABORT, 'fixture'); END""")
        await self.post(fields(), "failed", 500)

    async def test_concurrent_change_has_one_winner(self):
        async def submit():
            return await self.client.post(PATH, data=fields(), headers={"cookie": self.cookie})
        responses = await asyncio.gather(submit(), submit())
        self.assertEqual(sorted(r.status for r in responses), [200, 409])
        self.assertEqual(len(self.rows("activity_logs")), 1)

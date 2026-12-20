"""Snapshot reconstruction for synthetic accounts. Run directly for a local ASGI demo."""
import asyncio
import hashlib
from pathlib import Path
import secrets
import sqlite3
import time

from chirp import App, Request, Response
from chirp.testing import TestClient
from plume import Page

PATH = "/dashboard/security"
PAGE = Page.load(Path(__file__).with_name("security.plume"))
FIELDS = ("currentPassword", "newPassword", "confirmPassword")
RESULTS = {
    "ready": (200, ""),
    "unauthorized": (401, "Sign in to manage your password."),
    "invalid_form": (422, "Enter 8–100 characters in each password field."),
    "wrong_password": (403, "The current password is incorrect."),
    "reused_password": (422, "Choose a password different from the current one."),
    "mismatch": (422, "The new passwords do not match."),
    "updated": (200, "Password updated."),
    "storage_error": (500, "Could not save the change. Try again."),
}


def render(result, team=""):
    status, message = RESULTS[result]
    html = PAGE.render_document(dict(result=result, message=message, team=team))
    return Response(html, status).with_header("X-Result", result).with_header("Cache-Control", "no-store")


def valid_field(form, field):
    values = form.get_list(field)
    if field in form.files or len(values) != 1:
        return False
    units = len(values[0].encode("utf-16-le")) // 2
    return 8 <= units <= 100


def password_hash(password, salt=None):
    salt = salt if salt is not None else secrets.token_bytes(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600_000)
    return f"pbkdf2_sha256$600000${salt.hex()}${key.hex()}"


def verify(password, encoded):
    salt = bytes.fromhex(encoded.split("$")[2])
    return secrets.compare_digest(password_hash(password, salt), encoded)


class Demo:
    def __init__(self, path=":memory:"):
        self.sessions = {}
        self.db = sqlite3.connect(path)
        self.db.executescript("""
            PRAGMA foreign_keys = ON;
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY, name TEXT, email TEXT UNIQUE, password_hash TEXT NOT NULL,
                role TEXT DEFAULT 'member', created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP, deleted_at TEXT);
            CREATE TABLE IF NOT EXISTS teams (
                id INTEGER PRIMARY KEY, name TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP, plan_name TEXT, stripe_customer_id TEXT,
                stripe_product_id TEXT, stripe_subscription_id TEXT, subscription_status TEXT);
            CREATE TABLE IF NOT EXISTS team_members (
                id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users, team_id INTEGER REFERENCES teams,
                role TEXT DEFAULT 'member', joined_at TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS activity_logs (
                id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users, team_id INTEGER REFERENCES teams,
                action TEXT NOT NULL, ip_address TEXT, timestamp TEXT DEFAULT CURRENT_TIMESTAMP);
        """)
        self.app = App()

        @self.app.route(PATH, methods=["GET", "POST"])
        async def security(request: Request):
            token = request.cookies.get("session")
            viewer = self._viewer(token)
            if viewer is None:
                return render("unauthorized")
            if request.method == "GET":
                team = self.db.execute("""
                    SELECT t.name FROM team_members m LEFT JOIN teams t ON t.id=m.team_id
                    WHERE m.user_id=? ORDER BY m.id LIMIT 1
                """, (viewer[0],)).fetchone()
                return render("ready", team[0] if team and team[0] else "")
            try:
                form = await request.form()
            except ValueError:
                return render("invalid_form")
            try:
                result = self._change(token, form)
            except sqlite3.Error:
                result = "storage_error"
            return render(result)

    def provision(self, user_id, password, *, teams=(), deleted=False):
        with self.db:
            self.db.execute("""
                INSERT INTO users (id, email, password_hash, deleted_at)
                VALUES (?, ?, ?, CASE WHEN ? THEN CURRENT_TIMESTAMP END)
            """, (user_id, f"user{user_id}@example.invalid", password_hash(password), deleted))
            for team in teams:
                if team is not None:
                    self.db.execute("INSERT OR IGNORE INTO teams (id, name) VALUES (?, ?)",
                                    (team, f"Team {team}"))
                self.db.execute("INSERT INTO team_members (user_id, team_id) VALUES (?, ?)",
                                (user_id, team))

    def session(self, user_id, ttl=3600):
        token = secrets.token_urlsafe(32)
        self.sessions[token] = (user_id, time.time() + ttl)
        return f"session={token}"

    def _viewer(self, token):
        session = self.sessions.get(token)
        if session is None or session[1] <= time.time():
            return None
        return self.db.execute("SELECT id, password_hash FROM users WHERE id=? AND deleted_at IS NULL",
                               (session[0],)).fetchone()

    def _change(self, token, form):
        # Recheck the viewer after awaiting the body. No await inside this transaction.
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            viewer = self._viewer(token)
            if viewer is None:
                return "unauthorized"
            if not all(valid_field(form, field) for field in FIELDS):
                return "invalid_form"
            current, new, confirm = (form[field] for field in FIELDS)
            user_id, encoded = viewer
            if not verify(current, encoded):
                return "wrong_password"
            if current == new:
                return "reused_password"
            if confirm != new:
                return "mismatch"
            self.db.execute("UPDATE users SET password_hash=? WHERE id=?", (password_hash(new), user_id))
            self.db.execute("""
                INSERT INTO activity_logs (user_id, team_id, action, ip_address)
                SELECT ?, team_id, 'UPDATE_PASSWORD', NULL FROM
                (SELECT team_id FROM team_members WHERE user_id=? ORDER BY id LIMIT 1)
                WHERE team_id IS NOT NULL
            """, (user_id, user_id))
            return "updated"


async def main():
    demo = Demo()
    try:
        demo.provision(7, "old-demo", teams=[12])
        headers = {"cookie": demo.session(7)}
        async with TestClient(demo.app) as client:
            page = await client.get(PATH, headers=headers)
            print("GET", PATH, page.status, page.header("X-Result"))
            for current in ("incorrect", "old-demo"):
                fields = dict(currentPassword=current, newPassword="new-demo", confirmPassword="new-demo")
                reply = await client.post(PATH, data=fields, headers=headers)
                print("POST", PATH, reply.status, reply.header("X-Result"))
        print("Activity", demo.db.execute("SELECT user_id, team_id, action FROM activity_logs").fetchall())
        stored = demo.db.execute("SELECT password_hash FROM users WHERE id=7").fetchone()[0]
        print("New password verified", verify("new-demo", stored))
    finally:
        demo.db.close()


if __name__ == "__main__":
    asyncio.run(main())

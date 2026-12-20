"""Local, synthetic password change workflow. No HTTP server required."""

import asyncio
import hashlib
import hmac
import secrets
import sqlite3
import time
from pathlib import Path

import kida
from chirp import App, Request, Response
from chirp.testing import TestClient
from plume import Page

PATH = "/dashboard/security"
FIELDS = ("currentPassword", "newPassword", "confirmPassword")
PAGE = Page.load(Path(__file__).with_name("security.plume"))
TEMPLATE: kida.Template = PAGE.document_template()
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
  name TEXT, role TEXT DEFAULT 'member', deleted_at TEXT,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS teams(
  id INTEGER PRIMARY KEY, name TEXT
);
CREATE TABLE IF NOT EXISTS team_members(
  id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users, team_id INTEGER REFERENCES teams,
  role TEXT DEFAULT 'member', joined_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS activity_logs(
  id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users, team_id INTEGER REFERENCES teams,
  action TEXT NOT NULL, ip_address TEXT, timestamp TEXT DEFAULT CURRENT_TIMESTAMP
);
"""


def derive(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1, dklen=32)


def hash_password(password):
    salt = secrets.token_bytes(16)
    return f"scrypt1${salt.hex()}${derive(password, salt).hex()}"


def verify_password(password, stored):
    try:
        version, salt, digest = stored.split("$")
        return version == "scrypt1" and hmac.compare_digest(
            derive(password, bytes.fromhex(salt)), bytes.fromhex(digest)
        )
    except ValueError:
        return False


def render(result="", message="", status=200, email="", team=""):
    context = PAGE.context(dict(result=result, message=message, email=email, team=team))
    return Response(TEMPLATE.render(**context), status=status).with_header(
        "Cache-Control", "no-store"
    )


class Workflow:
    """One SQLite connection per single-event-loop demo."""

    def __init__(self, database=":memory:"):
        self.db = sqlite3.connect(database)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)
        self._secret = secrets.token_bytes(32)
        self.app = App()

        @self.app.route(PATH, methods=["GET", "POST"])
        async def security(request: Request):
            return await self.security(request)

    def provision(self, user_id, password, *, email=None, teams=(), deleted_at=None):
        """Synthetic fixture. Supply membership IDs in insertion order."""
        with self.db:
            self.db.execute(
                "INSERT INTO users(id,email,password_hash,deleted_at) VALUES (?,?,?,?)",
                (user_id, email or f"user{user_id}@example.test", hash_password(password), deleted_at),
            )
            for team_id in teams:
                if team_id is not None:
                    self.db.execute(
                        "INSERT OR IGNORE INTO teams(id,name) VALUES (?,?)",
                        (team_id, f"Team {team_id}"),
                    )
                self.db.execute(
                    "INSERT INTO team_members(user_id,team_id) VALUES (?,?)", (user_id, team_id)
                )

    def _signature(self, body):
        return hmac.digest(self._secret, body.encode(), "sha256").hex()

    def session(self, user_id, *, ttl=3600):
        """Return the complete Cookie header value for a synthetic user."""
        body = f"{user_id}.{int(time.time() + ttl)}.{secrets.token_hex(16)}"
        return f"session={body}.{self._signature(body)}"

    def viewer(self, token):
        body, _, signature = token.rpartition(".")
        if not signature.isascii() or not hmac.compare_digest(signature, self._signature(body)):
            return None
        user_id, expires, _ = body.split(".")
        if int(expires) <= time.time():
            return None
        return self.db.execute(
            "SELECT * FROM users WHERE id=? AND deleted_at IS NULL", (user_id,)
        ).fetchone()

    async def security(self, request):
        token = request.cookies.get("session", "")
        viewer = self.viewer(token)
        if viewer is None:
            return render("unauthorized", "Sign in to change your password.", 401)
        email = viewer["email"]
        if request.method == "GET":
            team = self.db.execute(
                """SELECT teams.name FROM team_members m LEFT JOIN teams ON teams.id=m.team_id
                   WHERE m.user_id=? ORDER BY m.id LIMIT 1""", (viewer["id"],)
            ).fetchone()
            return render(email=email, team=(team[0] if team else "") or "")

        try:
            form = await request.form()
        except ValueError:
            return render("invalid", "Submit the password form.", 422, email)
        values = []
        for field in FIELDS:
            entries = form.get_list(field)
            if (field in form.files or len(entries) != 1
                    or not 8 <= len(entries[0].encode("utf-16-le")) // 2 <= 100):
                return render("invalid", "Enter 8 to 100 characters in each field.", 422, email)
            values.append(entries[0])
        current, new, confirm = values
        if not await asyncio.to_thread(verify_password, current, viewer["password_hash"]):
            return render("incorrect", "Your current password is incorrect.", 403, email)
        if current == new:
            return render("reused", "Choose a different password.", 422, email)
        if confirm != new:
            return render("mismatch", "The new passwords do not match.", 422, email)

        replacement = await asyncio.to_thread(hash_password, new)
        try:
            with self.db:
                # Recheck identity after awaiting the body and password functions.
                if self.viewer(token) is None:
                    return render("unauthorized", "Sign in to change your password.", 401)
                changed = self.db.execute(
                    """UPDATE users SET password_hash=?
                       WHERE id=? AND deleted_at IS NULL AND password_hash=?""",
                    (replacement, viewer["id"], viewer["password_hash"]),
                )
                if not changed.rowcount:
                    return render("conflict", "Your account changed. Try again.", 409, email)
                membership = self.db.execute(
                    "SELECT team_id FROM team_members WHERE user_id=? ORDER BY id LIMIT 1",
                    (viewer["id"],),
                ).fetchone()
                if membership and membership[0] is not None:
                    self.db.execute(
                        """INSERT INTO activity_logs(user_id,team_id,action,ip_address)
                           VALUES (?,?,'UPDATE_PASSWORD','')""", (viewer["id"], membership[0]),
                    )
        except sqlite3.Error:
            return render("failed", "Could not save your new password.", 500, email)
        return render("changed", "Password updated.", 200, email)


async def demo():
    flow = Workflow()
    try:
        flow.provision(1, "demo-current", teams=[7])
        headers = {"cookie": flow.session(1)}
        async with TestClient(flow.app) as client:
            page = await client.get(PATH, headers=headers)
            print("Security form", page.status)
            form = dict(zip(FIELDS, ["demo-current", "demo-next", "demo-next"]))
            response = await client.post(PATH, headers=headers, data=form)
            print("Password change", response.status)
            if response.status != 200:
                raise SystemExit("Password change failed")
        stored = flow.db.execute("SELECT password_hash FROM users WHERE id=1").fetchone()[0]
        print("New password verified", verify_password("demo-next", stored))
        for row in flow.db.execute("SELECT * FROM activity_logs"):
            print(dict(row))
    finally:
        flow.db.close()


if __name__ == "__main__":
    asyncio.run(demo())

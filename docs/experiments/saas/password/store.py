"""Local SQLite adapter. The snapshot describes columns, not these policies."""

from contextlib import closing
from dataclasses import dataclass
from hashlib import scrypt, sha256
from secrets import compare_digest, token_bytes, token_urlsafe
import sqlite3
import time
from threading import BoundedSemaphore

LIFETIME = 900
# Bound memory across threads and event loops, including cancelled requests.
_SLOTS = BoundedSemaphore(2)


def derive(value, salt):
    with _SLOTS:
        return scrypt(
            value.encode(),
            salt=salt,
            n=2**15,
            r=8,
            p=3,
            maxmem=64 * 1024 * 1024,
            dklen=32,
        )


def encode(value):
    salt = token_bytes(16)
    return salt + derive(value, salt)


def matches(value, stored):
    return compare_digest(derive(value, stored[:16]), stored[16:])


def key(token):
    return sha256(token.encode()).digest()


@dataclass(frozen=True, repr=False)
class Viewer:
    session_id: bytes
    user_id: int
    csrf: str
    password_hash: bytes


class Store:
    def __init__(self, path):
        self.path = path
        with closing(self.connect()) as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS users(
                id INTEGER PRIMARY KEY, password_hash BLOB NOT NULL, deleted_at INTEGER);
            CREATE TABLE IF NOT EXISTS team_members(
                user_id INTEGER PRIMARY KEY REFERENCES users(id), team_id INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS activity_logs(
                team_id INTEGER NOT NULL, user_id INTEGER NOT NULL REFERENCES users(id),
                action TEXT NOT NULL, ip_address TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions(
                id BLOB PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
                csrf TEXT NOT NULL, expires INTEGER NOT NULL);
            """)

    def connect(self):
        db = sqlite3.connect(self.path)
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def enroll(self, user_id, password, team_id=None):
        value = encode(password)
        with closing(self.connect()) as db, db:
            db.execute(
                "INSERT INTO users(id,password_hash) VALUES (?,?)", (user_id, value)
            )
            if team_id is not None:
                db.execute("INSERT INTO team_members VALUES (?,?)", (user_id, team_id))

    def login(self, user_id, password):
        with closing(self.connect()) as db, db:
            row = db.execute(
                "SELECT password_hash FROM users WHERE id=? AND deleted_at IS NULL",
                (user_id,),
            ).fetchone()
            if not row or not matches(password, row[0]):
                return None
            token = token_urlsafe(32)
            db.execute("DELETE FROM sessions WHERE expires<=unixepoch()")
            # A concurrent password change must also invalidate an in-flight login.
            created = db.execute(
                """INSERT INTO sessions
                SELECT ?,id,?,? FROM users WHERE id=? AND password_hash=? AND deleted_at IS NULL""",
                (
                    key(token),
                    token_urlsafe(32),
                    int(time.time()) + LIFETIME,
                    user_id,
                    row[0],
                ),
            )
            return token if created.rowcount == 1 else None

    def viewer(self, token):
        if not token or len(token) != 43:
            return None
        with closing(self.connect()) as db:
            row = db.execute(
                """SELECT s.id,u.id,s.csrf,u.password_hash FROM sessions s
                  JOIN users u ON u.id=s.user_id WHERE s.id=? AND s.expires>unixepoch()
                  AND u.deleted_at IS NULL""",
                (key(token),),
            ).fetchone()
            return Viewer(*row) if row else None

    def change(self, contract, viewer, values):
        if not contract.valid(values):
            return "invalid"
        if not matches(values["currentPassword"], viewer.password_hash):
            return "wrong-password"
        if rejection := contract.rejection(values):
            return rejection
        replacement = encode(values["newPassword"])
        # No lock is held during either password derivation. Recheck the session,
        # active viewer and original hash under the same lock as the audit insert.
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            changed = db.execute(
                """UPDATE users SET password_hash=?
                WHERE id=? AND deleted_at IS NULL AND password_hash=?
                AND EXISTS(SELECT 1 FROM sessions WHERE id=? AND user_id=users.id
                    AND expires>unixepoch())""",
                (replacement, viewer.user_id, viewer.password_hash, viewer.session_id),
            )
            if changed.rowcount != 1:
                return "stale"
            db.execute(
                """INSERT INTO activity_logs(team_id,user_id,action,ip_address)
                SELECT team_id,user_id,'UPDATE_PASSWORD','' FROM team_members WHERE user_id=?""",
                (viewer.user_id,),
            )
            db.execute("DELETE FROM sessions WHERE user_id=?", (viewer.user_id,))
        return "updated"

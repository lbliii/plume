"""Relational application logic. Call account mutations inside a transaction."""
import hashlib
import hmac
import re
import secrets
import sqlite3
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DAY = 86400
EMAIL = re.compile(r"(?!\.)(?!.*\.\.)[A-Za-z0-9_'+.\-]*[A-Za-z0-9_+\-]@(?:[A-Za-z0-9][A-Za-z0-9-]*\.)+[A-Za-z]{2,}")
EVENTS = {
    "SIGN_UP": "Created your account",
    "CREATE_TEAM": "Created your team",
    "ACCEPT_INVITATION": "Accepted a team invitation",
    "SIGN_IN": "Signed in",
    "SIGN_OUT": "Signed out",
    "DELETE_ACCOUNT": "Deleted your account",
    "UPDATE_ACCOUNT": "Updated account information",
    "UPDATE_PASSWORD": "Changed your password",
    "INVITE_TEAM_MEMBER": "Invited a team member",
    "REMOVE_TEAM_MEMBER": "Removed a team member",
}


def now():
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def relative(stamp):
    date = datetime.fromisoformat(stamp)
    age = int((datetime.now(UTC) - date.replace(tzinfo=UTC)).total_seconds())
    for seconds, unit in [(86400, "day"), (3600, "hour"), (60, "minute")]:
        if age >= seconds:
            count = age // seconds
            return f"{count} {unit}{'s' if count > 1 else ''} ago"
    return "Just now"


def encode(password, salt=None):
    salt = salt or secrets.token_hex(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600000)
    return f"pbkdf2_sha256$600000${salt}${key.hex()}"


def verify(password, user):
    if not user or not hmac.compare_digest(
        encode(password, user["password_hash"].split("$")[2]), user["password_hash"]
    ):
        raise Reject("credentials", "Incorrect email or password.", 401)


class Reject(Exception):
    def __init__(self, category, message, status=400):
        self.category, self.message, self.status = category, message, status
        super().__init__(message)


def field(data, key, low=1, high=None):
    value = data.get(key)
    if isinstance(value, str):
        size = len(value.encode("utf-16-le")) // 2
        if size >= low and (high is None or size <= high):
            return value
    raise Reject("invalid", f"Check the {key} field.")


def email_field(data):
    email = field(data, "email", 3, 255)
    if not EMAIL.fullmatch(email):
        raise Reject("invalid", "Enter a valid email address.")
    return email


def number(data, key):
    value = field(data, key)
    if not re.fullmatch(r"[0-9]{1,18}", value):
        raise Reject("invalid", "Use a numeric identifier.")
    return int(value)


def public(row):
    """Map to the recorded model property names, withholding password material."""
    return {
        re.sub(r"_(\w)", lambda m: m[1].upper(), key): row[key]
        for key in row.keys() if key != "password_hash"
    } if row else None


class Accounts:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("pragma foreign_keys = on")
        self.db.executescript((ROOT / "schema.sql").read_text())

    def run(self, sql, *params):
        return self.db.execute(sql, params)

    def one(self, sql, *params):
        return self.run(sql, *params).fetchone()

    def create_team(self, email, team_id=None):
        return self.run("insert into teams(id,name) values(?,?)", team_id,
                        email.split("@")[0][:90] + "'s Team").lastrowid

    def join(self, uid, tid, role):
        self.run("insert into team_members(user_id,team_id,role) values(?,?,?)", uid, tid, role)

    def provision(self, uid, email, password, *, team_id=None, role="owner"):
        with self.db:
            self.run("insert into users(id,email,password_hash,role) values(?,?,?,?)",
                     uid, email, encode(password), role)
            if not self.one("select id from teams where id=?", team_id):
                team_id = self.create_team(email, team_id)
            self.join(uid, team_id, role)
        return team_id

    def issue(self, uid):
        token = secrets.token_urlsafe(32)
        self.run("delete from sessions where expires<=?", int(time.time()))
        self.run("insert into sessions values(?,?,?)", digest(token), uid, int(time.time()) + DAY)
        return token

    def session(self, uid):
        with self.db:
            return "session=" + self.issue(uid)

    def viewer(self, token):
        return self.one("""select u.* from users u join sessions s on s.user_id=u.id
                           where s.digest=? and s.expires>? and u.deleted_at is null""",
                        digest(token), int(time.time())) if token else None

    def team(self, uid):
        return self.one("""select t.* from teams t join team_members m on t.id=m.team_id
                           where m.user_id=? order by m.id limit 1""", uid)

    def team_info(self, uid):
        team = self.team(uid)
        if not team:
            return None
        members = []
        for row in self.run("""select m.*,u.email,u.name from team_members m join users u
                               on m.user_id=u.id where team_id=? order by m.id""", team["id"]):
            member = public(row)
            member["user"] = {"id": row["user_id"], "name": member.pop("name"), "email": member.pop("email")}
            members.append(member)
        return dict(public(team), teamMembers=members)

    def activity(self, uid):
        rows = self.run("""select * from activity_logs where user_id=?
                           order by timestamp desc,id desc limit 10""", uid)
        return [dict(row, label=EVENTS.get(row["action"], row["action"]),
                     when=relative(row["timestamp"])) for row in rows]

    def log(self, uid, tid, event):
        if tid is not None:
            self.run("insert into activity_logs(user_id,team_id,action,ip_address) values(?,?,?,'')",
                     uid, tid, event)

    def signup(self, data):
        email = email_field(data)
        password = field(data, "password", 8)
        if self.one("select id from users where email=?", email):
            raise Reject("duplicate", "An account already uses that email.", 409)
        uid = self.run("insert into users(email,password_hash,role) values(?,?,'owner')",
                       email, encode(password)).lastrowid
        if data.get("inviteId"):
            invite = self.one("""select * from invitations where id=? and email=?
                                 and status='pending'""", number(data, "inviteId"), email)
            if not invite:
                raise Reject("invitation", "This invitation is unavailable for your email.")
            tid, role = invite["team_id"], invite["role"]
            self.run("update invitations set status='accepted' where id=?", invite["id"])
            self.log(uid, tid, "ACCEPT_INVITATION")
        else:
            tid, role = self.create_team(email), "owner"
            self.log(uid, tid, "CREATE_TEAM")
        self.join(uid, tid, role)
        self.log(uid, tid, "SIGN_UP")
        return uid

    def signin(self, data):
        email = email_field(data)
        password = field(data, "password", 8, 100)
        user = self.one("select * from users where email=? and deleted_at is null", email)
        verify(password, user)
        uid = user["id"]
        team = self.team(uid)
        self.log(uid, team["id"] if team else None, "SIGN_IN")
        return uid

    def account_action(self, action, user, data):
        uid = user["id"]
        team = self.team(uid)
        tid = team["id"] if team else None
        if action == "updateAccount":
            name, email = field(data, "name", 1, 100), email_field(data)
            self.run("update users set name=?,email=? where id=?", name, email, uid)
            self.log(uid, tid, "UPDATE_ACCOUNT")
        elif action == "updatePassword":
            current, new, confirm = (field(data, key, 8, 100) for key in
                                     ("currentPassword", "newPassword", "confirmPassword"))
            verify(current, user)
            if current == new:
                raise Reject("same_password", "Choose a different password.")
            if confirm != new:
                raise Reject("mismatch", "The new passwords don’t match.")
            self.run("update users set password_hash=? where id=?", encode(new), uid)
            self.log(uid, tid, "UPDATE_PASSWORD")
        elif action == "deleteAccount":
            verify(field(data, "password", 8, 100), user)
            self.log(uid, tid, "DELETE_ACCOUNT")
            self.run("update users set email=?,deleted_at=? where id=?",
                     user["email"][:215] + f"-{uid}-deleted", now(), uid)
            self.run("delete from team_members where team_id=? and user_id=?", tid, uid)
            self.run("delete from sessions where user_id=?", uid)
        elif action == "inviteTeamMember":
            email, role = email_field(data), field(data, "role")
            if role not in ("member", "owner"):
                raise Reject("invalid", "Choose a member or owner role.")
            require_team(team)
            if self.one("""select 1 from team_members m join users u on u.id=m.user_id
                           where email=? and team_id=?""", email, tid):
                raise Reject("already_member", "That person is already on this team.", 409)
            if self.one("select 1 from invitations where email=? and team_id=? and status='pending'",
                        email, tid):
                raise Reject("pending", "An invitation is already pending.", 409)
            self.run("""insert into invitations(team_id,email,role,invited_by,status)
                        values(?,?,?,?,'pending')""", tid, email, role, uid)
            self.log(uid, tid, "INVITE_TEAM_MEMBER")
        elif action == "removeTeamMember":
            member = number(data, "memberId")
            require_team(team)
            self.run("delete from team_members where id=? and team_id=?", member, tid)
            self.log(uid, tid, "REMOVE_TEAM_MEMBER")


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def require_team(team):
    if not team:
        raise Reject("no_team", "A team membership is required.", 403)

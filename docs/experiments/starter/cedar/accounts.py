"""Form rules and account mutations. Callers own transaction boundaries."""
import hashlib
import hmac
import re
import secrets


class Rejected(Exception):
    def __init__(self, code, message, status=422):
        super().__init__(message)
        self.code = code
        self.status = status


def digest(password, salt=None):
    salt = salt or secrets.token_hex(16)
    result = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 600_000)
    return salt + "$" + result.hex()


def verify(user, password):
    saved = user["password_hash"]
    if not hmac.compare_digest(saved, digest(password, saved.split("$")[0])):
        raise Rejected("invalid_password", "The password is incorrect.")


def field(data, name, minimum=1, maximum=None):
    value = data.get(name)
    length = len(value.encode("utf-16-le")) // 2 if isinstance(value, str) else 0
    if length < minimum or (maximum and length > maximum):
        raise Rejected("validation", f"Check the length of {name}.")
    return value


def email(data):
    address = field(data, "email", 3, 255)
    if not re.fullmatch(r"(?!\.)(?!.*\.\.)[a-zA-Z0-9_+'%.\-]+(?<!\.)@(?:[\w-]+\.)+[a-zA-Z]{2,}", address):
        raise Rejected("validation", "Enter a valid email address.")
    return address


def identifier(raw):
    if not isinstance(raw, str) or not re.fullmatch(r"[0-9]{1,18}", raw):
        raise Rejected("validation", "Expected a numeric ID.")
    return int(raw)


class Accounts:
    def run(self, sql, *params):
        return self.db.execute(sql, params)

    def one(self, sql, *params):
        return self.run(sql, *params).fetchone()

    def membership(self, uid):
        return self.one("SELECT * FROM team_members WHERE user_id=? ORDER BY id LIMIT 1", uid)

    def log(self, uid, tid, event):
        if tid is not None:
            self.run("INSERT INTO activity_logs(user_id,team_id,action,ip_address) VALUES(?,?,?,'')",
                     uid, tid, event)

    def provision(self, uid, email, password, *, team_id=None, role="owner"):
        with self.lock, self.db:
            self.run("INSERT INTO users(id,email,password_hash,role) VALUES(?,?,?,?)",
                     uid, email, digest(password), role)
            if team_id is None or not self.one("SELECT id FROM teams WHERE id=?", team_id):
                team_id = self.run("INSERT INTO teams(id,name) VALUES(?,?)", team_id, email[:93] + "'s Team").lastrowid
            self.run("INSERT INTO team_members(user_id,team_id,role) VALUES(?,?,?)", uid, team_id, role)
            return team_id

    def authenticate(self, data, signup):
        address = email(data)
        password = field(data, "password", 8, None if signup else 100)
        existing = self.one("SELECT * FROM users WHERE email=?", address)
        if not signup:
            if existing is None or existing["deleted_at"] is not None:
                raise Rejected("invalid_credentials", "Check your email and password.")
            try:
                verify(existing, password)
            except Rejected as exc:
                raise Rejected("invalid_credentials", "Check your email and password.") from exc
            uid = existing["id"]
            member = self.membership(uid)
            tid = member["team_id"] if member else None
            self.log(uid, tid, "SIGN_IN")
            return uid, tid
        if existing:
            raise Rejected("duplicate_email", "That email is already registered.", 409)
        uid = self.run("INSERT INTO users(email,password_hash,role) VALUES(?,?,'owner')",
                       address, digest(password)).lastrowid
        if data.get("inviteId"):
            invite = self.one("SELECT * FROM invitations WHERE id=? AND email=? AND status='pending'",
                              identifier(data["inviteId"]), address)
            if not invite:
                raise Rejected("invalid_invitation", "Check the invitation link and email address.")
            tid, role = invite["team_id"], invite["role"]
            self.run("UPDATE invitations SET status='accepted' WHERE id=?", invite["id"])
            self.log(uid, tid, "ACCEPT_INVITATION")
        else:
            role = "owner"
            tid = self.run("INSERT INTO teams(name) VALUES(?)", address[:93] + "'s Team").lastrowid
            self.log(uid, tid, "CREATE_TEAM")
        self.run("INSERT INTO team_members(user_id,team_id,role) VALUES(?,?,?)", uid, tid, role)
        self.log(uid, tid, "SIGN_UP")
        return uid, tid

    def edit(self, action, user, data):
        uid = user["id"]
        member = self.membership(uid)
        tid = member["team_id"] if member else None
        if action == "updateAccount":
            name, address = field(data, "name", 1, 100), email(data)
            if self.one("SELECT id FROM users WHERE email=? AND id<>?", address, uid):
                raise Rejected("duplicate_email", "That email is already registered.", 409)
            self.run("UPDATE users SET name=?,email=? WHERE id=?", name, address, uid)
            self.log(uid, tid, "UPDATE_ACCOUNT")
        elif action == "updatePassword":
            current, new, confirm = (field(data, key, 8, 100)
                                     for key in ("currentPassword", "newPassword", "confirmPassword"))
            verify(user, current)
            if current == new:
                raise Rejected("same_password", "Use a different password.")
            if new != confirm:
                raise Rejected("password_mismatch", "The new passwords do not match.")
            self.run("UPDATE users SET password_hash=? WHERE id=?", digest(new), uid)
            self.log(uid, tid, "UPDATE_PASSWORD")
        elif action == "deleteAccount":
            verify(user, field(data, "password", 8, 100))
            self.log(uid, tid, "DELETE_ACCOUNT")
            self.run("UPDATE users SET deleted_at=CURRENT_TIMESTAMP,email=? WHERE id=?",
                     f"{user['email'][:220]}-{uid}-deleted", uid)
            self.run("DELETE FROM team_members WHERE user_id=? AND team_id=?", uid, tid)
        elif action == "signOut":
            self.log(uid, tid, "SIGN_OUT")
        elif action in ("inviteTeamMember", "removeTeamMember"):
            if action == "inviteTeamMember":
                address = email(data)
                role = data.get("role")
                if role not in ("member", "owner"):
                    raise Rejected("validation", "Choose a role.")
            else:
                mid = identifier(data.get("memberId"))
            if tid is None:
                raise Rejected("no_team", "Your account has no team.", 403)
            if action == "removeTeamMember":
                self.run("DELETE FROM team_members WHERE id=? AND team_id=?", mid, tid)
                self.log(uid, tid, "REMOVE_TEAM_MEMBER")
                return
            if self.one("""SELECT m.id FROM team_members m JOIN users u ON m.user_id=u.id
                           WHERE m.team_id=? AND u.email=?""", tid, address):
                raise Rejected("already_member", "This person is on your team.", 409)
            if self.one("SELECT id FROM invitations WHERE team_id=? AND email=? AND status='pending'",
                        tid, address):
                raise Rejected("pending_invitation", "This invitation is already pending.", 409)
            self.run("INSERT INTO invitations(team_id,email,role,invited_by) VALUES(?,?,?,?)",
                     tid, address, role, uid)
            self.log(uid, tid, "INVITE_TEAM_MEMBER")
        else:
            raise ValueError(action)

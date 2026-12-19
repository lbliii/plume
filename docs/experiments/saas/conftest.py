"""A replacement-side example. Only input validation is in scope."""

import re
import pytest


def valid_email(value):
    return re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}", value) is not None


def valid(action, form):
    name = action.split(":")[-1]

    def password(k):
        return 8 <= len(form.get(k, "")) <= 100

    email = form.get("email", "")
    if name == "signIn":
        return valid_email(email) and 3 <= len(email) <= 255 and password("password")
    if name == "signUp":
        return valid_email(email) and len(form.get("password", "")) >= 8
    if name == "updatePassword":
        return all(
            password(k) for k in ("currentPassword", "newPassword", "confirmPassword")
        )
    if name == "deleteAccount":
        return password("password")
    if name == "updateAccount":
        return 1 <= len(form.get("name", "")) <= 100 and valid_email(email)
    if name == "removeTeamMember":
        return type(form.get("memberId")) in (int, float)
    if name == "inviteTeamMember":
        return valid_email(email) and form.get("role") in ("member", "owner")
    raise ValueError(action)


@pytest.fixture
def validate_form():
    return valid


@pytest.fixture
def validate_comparisons():
    def check(action, fields):
        assert action == "server_action:updatePassword"
        return (
            fields["currentPassword"] != fields["newPassword"]
            and fields["confirmPassword"] == fields["newPassword"]
        )

    return check

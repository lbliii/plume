"""Provide a pure validate_comparisons(action_id, fields) -> bool fixture."""
import json
import pytest

PLAN = json.loads('{"cases": [{"accept": true, "action": "server_action:updatePassword", "case": "consistent fields", "form": {"confirmPassword": "AAAAAAAA", "currentPassword": "BBBBBBBB", "newPassword": "AAAAAAAA"}}, {"accept": false, "action": "server_action:updatePassword", "case": "currentPassword must differ from newPassword", "form": {"confirmPassword": "AAAAAAAA", "currentPassword": "AAAAAAAA", "newPassword": "AAAAAAAA"}}, {"accept": false, "action": "server_action:updatePassword", "case": "confirmPassword must match newPassword", "form": {"confirmPassword": "AAAAAAAA", "currentPassword": "BBBBBBBB", "newPassword": "CCCCCCCC"}}], "review": [{"action": "server_action:checkoutAction", "reason": "no verified validation boundary"}, {"action": "server_action:customerPortalAction", "reason": "no verified validation boundary"}, {"action": "server_action:deleteAccount", "reason": "no supported field comparisons"}, {"action": "server_action:inviteTeamMember", "reason": "no supported field comparisons"}, {"action": "server_action:removeTeamMember", "reason": "no supported field comparisons"}, {"action": "server_action:signIn", "reason": "no supported field comparisons"}, {"action": "server_action:signOut", "reason": "no verified validation boundary"}, {"action": "server_action:signUp", "reason": "no supported field comparisons"}, {"action": "server_action:updateAccount", "reason": "no supported field comparisons"}], "scope": "comparisons", "version": 1}')


@pytest.mark.parametrize("probe", PLAN["cases"], ids=lambda p: p["action"] + " " + p["case"])
def test_validation(probe, validate_comparisons):
    actual = validate_comparisons(probe["action"], dict(probe["form"]))
    assert actual is probe["accept"]

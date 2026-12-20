"""The sole source-app input is the saved snapshot. Bind one supported workflow."""

from dataclasses import dataclass
import json
from pathlib import Path

ACTION = "server_action:updatePassword"
LABELS = {
    "currentPassword": "Current password",
    "newPassword": "New password",
    "confirmPassword": "Confirm new password",
}
WRITES = {
    "users.password_hash",
    "activity_logs.action",
    "activity_logs.ip_address",
    "activity_logs.team_id",
    "activity_logs.user_id",
}


@dataclass(frozen=True)
class Field:
    name: str
    minimum: int
    maximum: int

    def control(self):
        return dict(
            name=self.name,
            label=LABELS[self.name],
            minimum=self.minimum,
            maximum=self.maximum,
            autocomplete=(
                "current-password" if self.name == "currentPassword" else "new-password"
            ),
        )


@dataclass(frozen=True)
class Contract:
    path: str
    fields: tuple[Field, ...]
    comparisons: tuple[tuple[str, str, str], ...]

    def valid(self, values):
        # JavaScript length and HTML min/max count UTF-16 code units.
        return set(values) == LABELS.keys() and all(
            f.minimum <= len(values[f.name].encode("utf-16-le")) // 2 <= f.maximum
            for f in self.fields
        )

    def rejection(self, values):
        for left, op, right in self.comparisons:
            if (values[left] == values[right]) != (op == "equal"):
                return "mismatch" if op == "equal" else "reuse"
        return None


def load(path: Path):
    s = json.loads(path.read_bytes())
    if s["format"] != "plume.application" or s["version"] != 1:
        raise ValueError("Unsupported snapshot")
    action = s["behavior"]["actions"][ACTION]
    (form,) = [f for f in s["presentation"]["forms"] if f["action"] == ACTION]
    (route,) = [
        r["route"]
        for r in s["structure"]["routes"].values()
        if ACTION in r["actions"] and form["view"] in r["views"]
    ]
    if route != "GET /dashboard/security":
        raise ValueError("Review the route before mounting")
    effects = action["effects"]
    if (
        effects["partial"] is not False
        or effects["deletes"]
        or set(effects["writes"]) != WRITES
        or set(effects["write_tables"]) != {"users", "activity_logs"}
        or not {
            "users.id",
            "users.password_hash",
            "team_members.user_id",
            "team_members.team_id",
        }
        <= set(effects["reads"])
    ):
        raise ValueError("Review the persistence adapter")
    validation = action["validation"]
    if validation["partial"] is not False or validation["transport"] != "form-data":
        raise ValueError("Unsupported input contract")
    fields = []
    for control in form["controls"]:
        name = control["name"]
        (spec,) = [f for f in validation["fields"] if f["name"] == name]
        lo, hi = spec["min"], spec["max"]
        if (
            name not in LABELS
            or spec != dict(name=name, type="string", min=lo, max=hi)
            or type(lo) is not int
            or type(hi) is not int
            or not 8 <= lo <= hi <= 256
            or control["type"] != "password"
            or control["required"] is not True
            or (lo, hi) != (control["minLength"], control["maxLength"])
        ):
            raise ValueError("Unsupported password control")
        fields.append(Field(name, lo, hi))
    if (
        len(validation["fields"]) != 3
        or len(fields) != 3
        or [f.name for f in fields] != list(LABELS)
    ):
        raise ValueError("Incomplete password fields")
    rules = tuple((r["left"], r["require"], r["right"]) for r in action["comparisons"])
    if len(rules) != 2 or set(rules) != {
        ("currentPassword", "different", "newPassword"),
        ("confirmPassword", "equal", "newPassword"),
    }:
        raise ValueError("Missing or unreviewed password rule")
    return Contract(route.removeprefix("GET "), tuple(fields), rules)

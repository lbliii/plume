"""Generate transport-level validator probes from inert JSON. No app import."""

import json

_LIMIT = 2048
_MAX_FIELDS = 64


def _require(ok):
    if not ok:
        raise ValueError("Invalid or oversized Plume validation contract")


def _text(s):
    return isinstance(s, str) and 0 < len(s) <= 256 and s.isprintable()


def _validate(field):
    _require(isinstance(field, dict) and _text(field.get("name")))
    kind = field.get("type")
    _require(kind in ("enum", "string", "number"))
    allowed = {"type", "name", "optional"}
    if kind == "string":
        allowed.update(("email", "min", "max"))
    if kind == "enum":
        allowed.add("choices")
        options = field.get("choices")
        _require(
            isinstance(options, list)
            and 1 <= len(options) <= 64
            and all(_text(x) for x in options)
        )
    _require(field.keys() <= allowed)
    for flag in ("optional", "email"):
        _require(type(field.get(flag, False)) is bool)
    for bound in ("min", "max"):
        value = field.get(bound, 0)
        _require(type(value) is int and 0 <= value <= _LIMIT)
    _require(field.get("min", 0) <= field.get("max", _LIMIT))


def _sample(field, size=None):
    if field["type"] == "enum":
        return field["choices"][0]
    suffix = "@example.org" if field.get("email") else ""
    if size is None:
        size = max(len(suffix) + 1, field.get("min", 0))
        size = min(size, field.get("max", _LIMIT))
    if size < len(suffix) + 1 and suffix:
        return None
    return "a" * (size - len(suffix)) + suffix


def _probes(fields):
    valid = {}
    numeric = []
    for field in fields:
        name = field["name"]
        if field["type"] == "number":
            if not field.get("optional"):
                numeric.append(name)
            continue
        value = _sample(field)
        if value is None:
            return [], "no safe passing sample for email length"
        valid[name] = value

    if numeric:
        # FormData entries are text or files. Neither is a strict JS number.
        return [
            ("numeric text", valid | dict.fromkeys(numeric, "1"), False)
        ], "required numeric field has no passing text input"

    rows = [("valid", valid, True)]
    for field in fields:
        name = field["name"]
        rows.append(
            (
                name + " omitted",
                {k: v for k, v in valid.items() if k != name},
                field.get("optional", False),
            )
        )
        if field["type"] == "enum":
            for i, choice in enumerate(field["choices"][1:], 1):
                rows.append((f"{name} option {i}", valid | {name: choice}, True))
            other = "outside"
            while other in field["choices"]:
                other += "_"
            rows.append((name + " invalid choice", valid | {name: other}, False))
        elif field["type"] == "number":
            rows.append((name + " numeric text", valid | {name: "1"}, False))
        else:
            if field.get("email"):
                rows.append(
                    (
                        name + " invalid email",
                        valid | {name: "x" * len(valid[name])},
                        False,
                    )
                )
            for limit, delta in (("min", -1), ("max", 1)):
                if limit not in field:
                    continue
                for n in (field[limit], field[limit] + delta):
                    if n < 0:
                        continue
                    value = _sample(field, n)
                    if value is not None and value != valid[name]:
                        rows.append(
                            (
                                f"{name} {limit} length {n}",
                                valid | {name: value},
                                n == field[limit],
                            )
                        )
    return rows, None


def _relationships(fields, rules):
    """Find one witness per comparison that violates only that rule."""
    _require(isinstance(rules, list) and len(rules) <= 64)
    by_name = {f["name"]: f for f in fields}
    names = set()
    for rule in rules:
        _require(isinstance(rule, dict) and set(rule) == {"left", "right", "require"})
        _require(rule["require"] in ("equal", "different"))
        for key in ("left", "right"):
            _require(_text(rule[key]) and rule[key] in by_name)
            names.add(rule[key])
    if not names:
        return [], "no supported field comparisons"
    if any(
        by_name[n]["type"] != "string"
        or by_name[n].get("email")
        or by_name[n].get("optional")
        for n in names
    ):
        return [], "comparisons require plain required strings"

    # Collapse equality classes. Assign distinct synthetic strings per class.
    def sample(invert):
        groups = {n: n for n in sorted(names)}
        separate = []
        for i, rule in enumerate(rules):
            a, b = rule["left"], rule["right"]
            if (rule["require"] == "equal") != (invert == i):
                x, y = groups[a], groups[b]
                groups = {n: x if g == y else g for n, g in groups.items()}
            else:
                separate.append((a, b))
        if any(groups[a] == groups[b] for a, b in separate):
            return None
        form = {}
        for index, group in enumerate(sorted(set(groups.values()))):
            members = [n for n, g in groups.items() if g == group]
            length = max(1, max(by_name[n].get("min", 0) for n in members))
            if any(length > by_name[n].get("max", _LIMIT) for n in members):
                return None
            for n in members:
                form[n] = chr(65 + index) * length
        return form

    passing = sample(None)
    if not passing:
        return [], "no compatible sample for field comparisons"
    probes = [("consistent fields", passing, True)]
    warning = None
    for index, rule in enumerate(rules):
        failing = sample(index)
        if not failing:
            warning = "not every comparison can be isolated"
            continue
        relation = "match" if rule["require"] == "equal" else "differ from"
        label = f"{rule['left']} must {relation} {rule['right']}"
        probes.append((label, failing, False))
    return probes, warning


def contracts(snapshot, *, cross_field=False):
    """Return deterministic cases and explicit omissions for a v1 snapshot."""
    _require(
        isinstance(snapshot, dict) and snapshot.get("format") == "plume.application"
    )
    _require(type(snapshot.get("version")) is int and snapshot["version"] == 1)
    _require(isinstance(snapshot.get("behavior"), dict))
    actions = snapshot["behavior"].get("actions")
    _require(
        isinstance(actions, dict)
        and len(actions) <= 2048
        and all(_text(k) for k in actions)
    )
    cases = []
    review = []
    budget = 8_000_000
    for action, record in sorted(actions.items()):
        _require(isinstance(record, dict))
        validation = record.get("validation")
        if validation is None:
            review.append(dict(action=action, reason="no verified validation boundary"))
            continue
        _require(
            isinstance(validation, dict) and validation.get("transport") == "form-data"
        )
        _require(
            set(validation) == {"transport", "partial", "fields"}
            and type(validation["partial"]) is bool
        )
        fields = validation["fields"]
        _require(isinstance(fields, list) and len(fields) <= _MAX_FIELDS)
        if validation["partial"] or not fields:
            review.append(dict(action=action, reason="partial or empty schema"))
            continue
        for field in fields:
            _validate(field)
        _require(len({field["name"] for field in fields}) == len(fields))
        rows, warning = (
            _relationships(fields, record.get("comparisons", []))
            if cross_field
            else _probes(fields)
        )
        if warning:
            review.append(dict(action=action, reason=warning))
        for label, form, accept in rows:
            budget -= len(json.dumps(form)) + len(action) + len(label)
            _require(budget >= 0 and len(cases) < 10000)
            cases.append(dict(action=action, case=label, form=form, accept=accept))
    return {
        "version": 1,
        "scope": "comparisons" if cross_field else "schema",
        "cases": cases,
        "review": review,
    }


def pytest_source(snapshot, *, cross_field=False):
    """Render test data only as a quoted JSON literal inside a fixed module."""
    plan = contracts(snapshot, cross_field=cross_field)
    fixture = "validate_comparisons" if cross_field else "validate_form"
    if not plan["cases"]:
        raise ValueError("No supported form validation cases")
    payload = ascii(json.dumps(plan, ensure_ascii=True, sort_keys=True))
    return f'''"""Provide a pure {fixture}(action_id, fields) -> bool fixture."""
import json
import pytest

PLAN = json.loads({payload})


@pytest.mark.parametrize("probe", PLAN["cases"], ids=lambda p: p["action"] + " " + p["case"])
def test_validation(probe, {fixture}):
    actual = {fixture}(probe["action"], dict(probe["form"]))
    assert actual is probe["accept"]
'''

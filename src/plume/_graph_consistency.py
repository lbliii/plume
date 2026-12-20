"""Cross-check joined snapshot evidence. Findings are static review prompts."""

from collections import Counter
import re


_GUIDANCE = {
    "form-text-to-number": "The browser submits text to a strict numeric validator. Verify conversion before validation.",
    "different-min": "The form and handler specify different lower bounds. Check the intended minimum.",
    "different-max": "The form and handler specify different upper bounds. Check whether the narrower limit is intentional.",
    "write-before-rejection": "An awaited insert precedes a lookup whose missing result can reject the request. Check whether the earlier write persists.",
    "role-control-without-observed-check": "The form restricts controls to owners. Plume found a viewer check but could not establish the same role condition on the write. Review other policy layers.",
    "trial-duration": "The displayed trial fallback differs from checkout. Check the offer when price metadata is missing.",
    "undeclared-form-read": "The form and handler share a field outside the declared model. Check alternate forms and intentional extra inputs.",
    "missing-form-field": "A required input has no matching named control here. Check generated fields and alternate sources.",
    "length-units": "The HTML and Python length limits count differently. Try an emoji at the boundary.",
    "form-method": "The local path is registered for a different HTTP method. Check the route and the form.",
}


def _limits(control, field, counts):
    if control["tag"] != "textarea" and not (
        control["tag"] == "input"
        and control.get("type", "text") in {"text", "email", "password"}
    ):
        return
    for bound, attr in (("min", "minLength"), ("max", "maxLength")):
        if attr not in control or bound not in field:
            continue
        counts["length_pairs"] += 1
        line = field[bound + "_line"]
        if field[bound] != control[attr]:
            yield (
                line,
                dict(
                    reason="different-" + bound,
                    form=control[attr],
                    validator=field[bound],
                ),
            )
        elif control.get("type") != "email" and field[bound] > 0:
            yield (
                line,
                dict(
                    reason="length-units",
                    bound=bound,
                    limit=field[bound],
                    form_units="utf16",
                    validator_units="code_points",
                ),
            )


def _site(node, line=None):
    return dict(file=node.get("file"), line=line or node.get("line"))


def _helpers(graph, action):
    """Only follow resolved call edges, never global function-name matches."""
    pending = [action]
    visited = set()
    while pending:
        key = pending.pop()
        if key in visited:
            continue
        visited.add(key)
        yield graph.nodes[key]
        pending.extend(
            x
            for x in sorted(graph.reverse.get(key, ()))
            if graph.nodes[x]["kind"] == "helper"
        )


def _owner_condition(control):
    # A comparison elsewhere in the component doesn't establish a form restriction.
    condition = control["condition"]
    comparisons = control.get("local_comparisons", {})
    tests = (
        condition.get("any", [condition])
        if isinstance(condition, dict)
        else [condition]
    )
    for test in tests:
        if not isinstance(test, dict):
            continue
        negated = test.get("absent_or_false")
        value = (
            comparisons.get(negated, negated) if isinstance(negated, str) else negated
        )
        if not isinstance(value, dict):
            continue
        left, right = value.get("equals", (None, None))
        if (
            isinstance(left, str)
            and left.endswith(".role")
            and right == {"literal": "owner"}
        ):
            return left


def _role_evidence(event):
    if event["op"] == "role_condition":
        return True
    if event["op"] == "call" and re.search(
        "role|owner|permission|authoriz|access", event["name"], re.I
    ):
        return True

    def mentions(value):
        if isinstance(value, dict):
            return any(mentions(x) for x in value.values())
        if isinstance(value, list):
            return any(mentions(x) for x in value)
        return isinstance(value, str) and value.endswith(".role")

    return mentions(event.get("predicate")) or mentions(event.get("when"))


def _early_write(events):
    # Require an unconditional, awaited insert and a later filtered lookup
    # before a conditional rejection. Ignore the immediate failed-insert check.
    for i, event in enumerate(events):
        if (
            event["op"] != "insert"
            or not event.get("table")
            or not event.get("direct")
            or event.get("when")
        ):
            continue
        for j, lookup in enumerate(events[i + 1 :], i + 1):
            if lookup["op"] != "filter" or not lookup.get("lookup"):
                continue
            scope = lookup.get("when", [])
            name = lookup["lookup"]
            missing = [
                {"otherwise": name},
                {"absent_or_false": name},
                {"absent_or_false": name + ".length"},
                {"equals": [name + ".length", 0]},
            ]
            for reject in events[j + 1 :]:
                branch = reject.get("when", [])
                if (
                    reject["op"] == "reject"
                    and branch
                    and branch[: len(scope)] == scope
                    and any(test in missing for test in branch[len(scope) :])
                ):
                    return event, lookup, reject
    return None


def _bound(graph, route, form):
    handlers = [
        h for h in graph.reverse.get(route, ()) if graph.nodes[h]["kind"] == "handler"
    ]
    if len(handlers) != 1:
        return
    handler = handlers[0]
    yield handler
    for key in sorted(graph.reverse[handler]):
        node = graph.nodes[key]
        if node["kind"] == "form_action" and node["name"] in form["dispatch"]:
            yield key


def _native(graph, ids, owner, line, target, forms, requests, checks, counts):
    route = ids[target]
    for item in graph.route_forms.get((owner, line, target), ()):
        form = dict(view=ids[owner], route=route, line=line, controls=item["controls"])
        forms.append(form)
        if item["partial"] or not item["closed"]:
            form["partial"] = True
        names = {c["name"]: c for c in item["controls"]}
        method, path = graph.nodes[target]["name"].split(" ", 1)
        path_params = set(re.findall(r"{(\w+)(?::[^}]+)?}", path))
        compared = False
        for handler in _bound(graph, target, item):
            node = graph.nodes[handler]
            fields = {
                k: v
                for k, v in graph.request_fields.get(handler, {}).items()
                if (v["source"] == "parameter" and k not in path_params)
                or v["source"] == ("query" if method == "GET" else "form")
            }
            key = ids[handler]
            model = graph.form_models.get(handler) if method == "POST" else None
            if model:
                requests[route]["form_model"] = dict(**model, file=node["file"])
                counts["model_forms"] += 1
                for name, control in names.items():
                    if name in model["fields"]:
                        compared = True
                        counts["model_fields"] += 1
                    elif control["tag"] == "button" or control.get("type") == "submit":
                        # A submitter can select an operation outside the payload model.
                        counts["submitters_outside_model"] += 1
                    elif name in fields and not name.startswith("_"):
                        checks.append(
                            dict(
                                reason="undeclared-form-read",
                                view=ids[owner],
                                route=route,
                                handler=key,
                                field=name,
                                model=model["model"],
                                line=control["line"],
                                confidence="review",
                                sites=[
                                    _site(graph.nodes[owner], control["line"]),
                                    _site(node, model["line"]),
                                    _site(node, fields[name]["line"]),
                                ],
                            )
                        )
            if node["kind"] == "form_action":
                form.setdefault("dispatch", []).append(key)
            if not fields:
                continue
            requests[route].setdefault("inputs", {})[key] = {
                "site": _site(node),
                "fields": fields,
            }
            for name, field in fields.items():
                control = names.get(name)
                if control:
                    compared = True
                    counts["matched_fields"] += 1
                    issues = _limits(control, field, counts)
                elif field.get("required") and not form.get("partial"):
                    compared = True
                    issues = [(field["line"], dict(reason="missing-form-field"))]
                else:
                    continue
                for used_line, issue in issues:
                    at = control["line"] if control else line
                    checks.append(
                        dict(
                            **issue,
                            view=ids[owner],
                            route=route,
                            handler=key,
                            field=name,
                            line=at,
                            confidence="review",
                            sites=[
                                _site(graph.nodes[owner], at),
                                _site(node, used_line),
                            ],
                        )
                    )
        if compared:
            counts["forms_compared"] += 1


def assess(graph, ids, forms, requests, actions, checks, evidence):
    counts = Counter(
        forms_compared=0,
        matched_fields=0,
        model_fields=0,
        model_forms=0,
        submitters_outside_model=0,
        length_pairs=0,
        role_controls=0,
        trial_offers=0,
        write_flows=0,
    )
    flows = {
        (file, f["name"]): f["events"]
        for file, items in graph.portable.get("flows", {}).items()
        for f in items
    }
    views = graph.portable.get("views", {})

    def events(node):
        return flows.get((node.get("file"), node["name"]), ())

    for check in checks:
        validation = evidence[check["action"]]["validation"]
        check.update(
            confidence="direct"
            if check["reason"] == "form-text-to-number"
            else "review",
            sites=[
                _site(evidence[check["view"]], check["line"]),
                _site(validation, validation["lines"].get(check["field"])),
            ],
        )

    for key, action in sorted(actions.items()):
        node = evidence[key]
        body = flows.get((node.get("file"), action["name"]), ())
        effects = action.get("effects") or {}
        if body and effects.get("write_tables"):
            counts["write_flows"] += 1
            if match := _early_write(body):
                write, lookup, reject = match
                checks.append(
                    dict(
                        action=key,
                        reason="write-before-rejection",
                        confidence="review",
                        table=write["table"],
                        rollback="unknown",
                        line=write["line"],
                        sites=[_site(node, e["line"]) for e in match],
                    )
                )

    for (owner, line, target), controls in sorted(graph.form_controls.items()):
        key = ids[target]
        action = actions[key]
        validation = action["validation"]
        if validation:
            fields = {f["name"] for f in validation["fields"]}
            matched = sum(c["name"] in fields for c in controls)
            counts["matched_fields"] += matched
            counts["forms_compared"] += bool(matched)
        view = graph.nodes[owner]
        local = views.get(view.get("file"), ())
        dependencies = list(_helpers(graph, target))
        behavior = [(node, e) for node in dependencies for e in events(node)]
        for v in local:
            if v["name"] == view["name"]:
                restricted = [
                    c
                    for c in v.get("disabled", ())
                    if c.get("form_line") == line and _owner_condition(c)
                ]
                if restricted:
                    counts["role_controls"] += 1
                    policy = action.get("policy") or {}
                    if (
                        policy.get("viewer")
                        and (action.get("effects") or {}).get("write_tables")
                        and not any(_role_evidence(e) for _, e in behavior)
                    ):
                        checks.append(
                            dict(
                                view=ids[owner],
                                action=key,
                                reason="role-control-without-observed-check",
                                confidence="review",
                                line=line,
                                role="owner",
                                server="viewer",
                                sites=[
                                    *(_site(view, c["line"]) for c in restricted),
                                    _site(evidence[key]),
                                    evidence[key]["policy"]["gate"],
                                ],
                            )
                        )
            for offer in v["offers"]:
                if offer.get("component") != view["name"] or "trialDays" not in offer:
                    continue
                for node, event in behavior:
                    if (
                        event.get("service") != "stripe.checkout.sessions.create"
                        or "trial_days" not in event
                    ):
                        continue
                    counts["trial_offers"] += 1
                    if offer["trialDays"] != event["trial_days"]:
                        checks.append(
                            dict(
                                view=ids[owner],
                                action=key,
                                reason="trial-duration",
                                confidence="conditional",
                                line=offer["line"],
                                fallback_days=offer["trialDays"],
                                checkout_days=event["trial_days"],
                                sites=[
                                    _site(view, offer["line"]),
                                    _site(evidence[key]),
                                    _site(node, event["line"]),
                                ],
                            )
                        )
    for owner, rel, target, line, _ in sorted(
        {r for rows in graph.references.values() for r in rows}
    ):
        if rel != "submits_to" or ids[target] not in requests:
            continue
        if (owner, line, target) in graph.route_forms:
            _native(graph, ids, owner, line, target, forms, requests, checks, counts)
        else:
            forms.append(
                dict(view=ids[owner], route=ids[target], line=line, controls=[])
            )
    for finding in graph.findings:
        if finding["rule"] == "form-method":
            site = finding["sites"][0]
            checks.append(
                dict(
                    view=ids[site["node"]],
                    reason="form-method",
                    line=site["line"],
                    confidence="review",
                    sites=[_site(site)],
                    routes=[ids[r] for r in finding["routes"]],
                )
            )
    for check in checks:
        check["message"] = _GUIDANCE[check["reason"]]
    counts["forms"] = len(forms)
    counts["forms_with_controls"] = sum(bool(f["controls"]) for f in forms)
    return dict(
        coverage=dict(counts),
        by_reason=dict(sorted(Counter(c["reason"] for c in checks).items())),
        limits="Static comparisons only. Unmatched or dynamic evidence is unknown. Review permissions and rollback at runtime.",
    )

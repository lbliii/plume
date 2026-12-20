"""Resolve conservative compiler facts through imports and Drizzle bindings."""


def infer(file, body, wrapper, defs, orm):
    bind = orm.binding

    def resolve(origin, name):
        site = bind(origin, name)
        return site[0], defs.get(site, {})

    def table(origin, name):
        return orm.tables.get(bind(origin, name), (None, {}))

    def connected(origin, name):
        return bind(origin, name) in orm.connections

    def location(origin, row):
        return dict(file=origin, line=row["line"])

    guard = defs[wrapper]["policy"].get("guard")
    if not guard:
        return None
    auth_file, provider = resolve(wrapper[0], guard["provider"])
    session = provider.get("policy", {}).get("session")
    if not session or not connected(auth_file, session["db"]):
        return None
    token_file, verifier = resolve(auth_file, session["provider"])
    if verifier.get("policy", {}).get("primitive") != "verified-payload":
        return None
    users, columns = table(auth_file, session["table"])
    if not users or not columns.get("id") or not columns.get("deletedAt"):
        return None

    sources = dict(
        gate=location(wrapper[0], guard),
        viewer=location(auth_file, session),
        token=location(token_file, verifier),
    )
    order = ["require_viewer", "validate_form"]
    policy = dict(
        basis="static_inference",
        viewer=dict(
            source="verified_session_cookie",
            expires_checked=True,
            table=users,
            identity=columns["id"],
            require_null=columns["deletedAt"],
            on_missing="reject_before_validation",
        ),
        form=dict(unknown_fields="strip", string_length="utf16_code_units"),
        order=order,
        transaction=None,
        unresolved=["session_changes", "failure_rollback", "isolation_level"],
    )
    callback = body["policy"].get("callback")
    if not callback:
        policy["unresolved"].append("callback")
        return policy, sources
    if check := callback["credential"]:
        helper_file, helper = resolve(file, check["fn"])
        if helper.get("policy", {}).get("primitive") != "verify" or not columns.get(
            check["column"]
        ):
            policy["unresolved"].append("credential_guard")
            return policy, sources
        policy["credential"] = dict(
            operation="verify_password",
            field=check["input"],
            against="viewer." + columns[check["column"]],
            on_false="reject",
        )
        sources["credential"] = location(file, check)
        sources["verifier"] = location(helper_file, helper)
        order.append("verify_password")

    if not (group := callback["group"]):
        policy["unresolved"].append("write_group")
        return policy, sources
    boundary = group["boundary"]
    if boundary and not connected(file, boundary["db"]):
        policy["unresolved"].append("transaction_receiver")
        return policy, sources

    def mutation(item):
        if "helper" not in item:
            if boundary:
                if item["db"] != boundary["handle"]:
                    return None
            elif not connected(file, item["db"]):
                return None
            if bind(file, item["table"]) != bind(auth_file, session["table"]):
                return None
            values = {}
            for col in item["columns"]:
                column = columns.get(col["key"])
                if not column or column in values:
                    return None
                if transform := col.get("transform"):
                    hf, helper = resolve(file, transform["fn"])
                    if helper.get("policy", {}).get("primitive") != "hash":
                        return None
                    values[column] = dict(
                        field=transform["input"], transform="password_hash"
                    )
                elif col.get("input"):
                    values[column] = dict(field=col["input"])
                else:
                    return None
            return dict(
                operation="update",
                table=users,
                values=values,
                where={columns["id"]: "viewer." + columns["id"]},
                when="checks_pass",
            ), {}
        # A helper using a global database is not covered by a transaction handle.
        if boundary:
            return None
        af, helper = resolve(file, item["helper"])
        lf, lookup = resolve(file, item["lookup"])
        log = helper.get("policy", {}).get("audit")
        membership = lookup.get("policy", {}).get("membership")
        if (
            not log
            or not membership
            or not connected(af, log["db"])
            or not connected(lf, membership["db"])
            or membership["key"] != item["key"]
            or bind(lf, membership["users"]) != bind(auth_file, session["table"])
        ):
            return None
        relation, keys = table(lf, membership["table"])
        target, fields = table(af, log["table"])
        if (
            not keys.get("teamId")
            or not keys.get("userId")
            or not all(fields.get(k) for k in log["keys"])
        ):
            return None
        team, user, event = [fields[k] for k in log["keys"]]
        defaults = {}
        evidence = dict(lookup=location(lf, membership), insert=location(af, log))
        for entry in log["defaults"]:
            column = fields.get(entry["key"])
            if not column or column in (team, user, event) or column in defaults:
                return None
            defaults[column] = dict(literal=entry["literal"])
            evidence.setdefault("defaults", {})[column] = location(af, entry)
        return dict(
            operation="insert",
            table=target,
            when="checks_pass_and_membership_team_not_null",
            membership=dict(
                table=relation,
                where={keys["userId"]: "viewer." + columns["id"]},
                column=keys["teamId"],
                limit=1,
            ),
            values={
                team: "membership." + keys["teamId"],
                user: "viewer." + columns["id"],
                event: dict(enum_member=item["event"]),
                **defaults,
            },
        ), evidence

    writes = []
    evidence = []
    for item in group["writes"]:
        if not (result := mutation(item)):
            policy["unresolved"].append("write_binding")
            return policy, sources
        write, origin = result
        writes.append(write)
        evidence.append(dict(call=location(file, item), **origin))
    if not writes:
        policy["unresolved"].append("empty_group")
        return policy, sources
    if body["comparisons"]:
        order.append("comparisons_in_order")
    order.append("writes")
    policy["transaction"] = dict(
        boundary="explicit_callback" if boundary else "no_explicit_boundary_observed",
        scheduling="promise_all" if group["parallel"] else "await",
        atomicity="unknown" if not boundary else "requested",
        writes=writes,
    )
    sources["transaction"] = dict(group=location(file, group), writes=evidence)
    return policy, sources

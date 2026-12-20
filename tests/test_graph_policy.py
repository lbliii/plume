"""Static policy requires cross-file evidence, not action or helper names."""

import json
import os
import shutil

import pytest
from plume.graph import ApplicationGraph, build


SCHEMA = """
import {drizzle} from 'drizzle-orm/postgres-js'
import {pgTable,integer,text} from 'drizzle-orm/pg-core'
export const database=drizzle(conn)
export const staff=pgTable('staff',{id:integer('key'),deletedAt:text('inactive'),secret:text('digest')})
export const links=pgTable('links',{teamId:integer('group'),userId:integer('person')})
export const events=pgTable('journal',{a:integer('group'),b:integer('person'),c:text('event')})
"""
GUARD = """
import {database,staff} from './models'
import {cookies as jar} from 'next/headers'
import {jwtVerify as checkToken} from 'jose'
import {and,eq,isNull} from 'drizzle-orm'
async function read(value) {
    const {payload}=await checkToken(value, key)
    return payload
}
async function lookup(){
    const bit=(await jar()).get('DO_NOT_EXPORT')
    if(!bit) return null
    const claims=await read(bit.value)
    if(!claims) return null
    if(new Date(claims.expires)<new Date()) return null
    const rows=await database.select().from(staff)
        .where(and(eq(staff.id,claims.user.id),isNull(staff.deletedAt))).limit(1)
    if(!rows.length) return null
    return rows[0]
}
export function checked(schema,execute) {
    return async (_,data)=>{
        const actor=await lookup()
        if(!actor) throw new Error("DO_NOT_EXPORT")
        const parsed=schema.safeParse(Object.fromEntries(data))
        if(!parsed.success)return {error:true}
        return execute(parsed.data,data,actor)
    }
}
"""
WRITE = "database.update(staff).set({secret:encoded}).where(same(staff.id,account.id))"
ACTION = """
'use server'
import {checked as protect} from './gate'
import {database,staff,events,links} from './models'
import {eq as same} from 'drizzle-orm'
import {compare as verify,hash} from 'bcryptjs'
import {z} from 'zod'
async function test(a,b){return verify(a,b)}
async function encode(a){return hash(a,10)}
async function team(who){
    const rows=await database.select({group:links.teamId}).from(staff)
       .leftJoin(links,same(staff.id,links.userId)).where(same(staff.id,who)).limit(1)
    return rows[0]
}
async function log(a,b,c){
    if(a===null||a===undefined) return
    const entry={a,b,c}
    await database.insert(events).values(entry)
}
const schema=z.object({old:z.string(),next:z.string()})
export const change=protect(schema,async (fields,_,account)=>{
    const {old:before,next}=fields
    const ok=await test(before,account.secret)
    if(!ok)return {error:"DO_NOT_EXPORT"}
    if(before===next)return {error:"DO_NOT_EXPORT"}
    const encoded=await encode(next)
    const membership=await team(account.id)
    await Promise.all([WRITE,log(membership?.group,account.id,Kind.CHANGE)])
    return {success:true}
})
""".replace("WRITE", WRITE)


@pytest.fixture
def inspect_policy(tmp_path):
    if not shutil.which("node") or not (
        os.environ.get("PLUME_TYPESCRIPT") or shutil.which("tsc")
    ):
        pytest.skip("Node and TypeScript required")
    app = tmp_path / "app"
    app.mkdir()
    (app / "page.tsx").write_text("""import {change} from './action'
    export default function Page(){return <form action={change}/>}""")
    (app / "models.ts").write_text(SCHEMA)

    def inspect(action=ACTION, guard=GUARD):
        (app / "action.ts").write_text(action)
        (app / "gate.ts").write_text(guard)
        s = build(tmp_path).snapshot()
        assert "DO_NOT_EXPORT" not in json.dumps(s)
        name = "server_action:change"
        return s["behavior"]["actions"][name].get("policy"), s["evidence"][name].get(
            "policy"
        )

    with ApplicationGraph.script_session():
        yield inspect


def test_policy_uses_resolved_bindings(inspect_policy):
    p, src = inspect_policy()
    assert (
        p["viewer"]["identity"] == "key" and p["viewer"]["require_null"] == "inactive"
    )
    assert p["order"] == [
        "require_viewer",
        "validate_form",
        "verify_password",
        "comparisons_in_order",
        "writes",
    ]
    assert (
        p["credential"]["against"] == "viewer.digest"
        and p["credential"]["field"] == "old"
    )
    group = p["transaction"]
    assert group["atomicity"] == "unknown" and group["scheduling"] == "promise_all"
    assert group["boundary"] == "no_explicit_boundary_observed"
    update, insert = group["writes"]
    assert update["where"] == {"key": "viewer.key"}
    assert update["values"] == {
        "digest": {"field": "next", "transform": "password_hash"}
    }
    assert insert["membership"]["where"] == {"person": "viewer.key"}
    assert insert["values"]["event"] == {"enum_member": "CHANGE"}
    assert src["gate"]["file"] == "app/gate.ts"
    assert src["transaction"]["writes"][1]["insert"]["file"] == "app/action.ts"


def test_lookalikes_cannot_supply_authority(inspect_policy):
    for old, new in [
        ("!actor", "actor"),
        ("function read(value)", "function read(value,checkToken)"),
        ("data,actor", "data,other"),
        ("from 'jose'", "from 'fake'"),
        ("claims.user.id", "form.id"),
        ("isNull(staff.deletedAt)", "isNull(staff.secret)"),
        ("<new Date()", ">new Date()"),
    ]:
        assert old in GUARD
        assert inspect_policy(guard=GUARD.replace(old, new)) == (None, None)
    for old, new in [
        ("staff.id,account.id", "staff.id,before"),
        ("!ok", "ok"),
        ("test(a,b)", "test(a,b,verify)"),
        ("from 'bcryptjs'", "from 'fake'"),
        ("await test(", "await fake("),
        ("team(account.id)", "team(next)"),
        ("a===null", "a!==null"),
        ("membership?.group", "unknown?.group"),
        ("from 'drizzle-orm'", "from 'fake'"),
    ]:
        assert old in ACTION
        policy, _ = inspect_policy(ACTION.replace(old, new))
        assert policy["transaction"] is None
        assert "writes" not in policy["order"]


def test_explicit_transaction_requires_bound_handle(inspect_policy):
    original = (
        "Promise.all([" + WRITE + ",log(membership?.group,account.id,Kind.CHANGE)])"
    )
    tx = (
        "database.transaction(async t=>{await "
        + WRITE.replace("database.", "t.")
        + "})"
    )
    policy, _ = inspect_policy(ACTION.replace(original, tx))
    group = policy["transaction"]
    assert (
        group["boundary"] == "explicit_callback" and group["atomicity"] == "requested"
    )
    assert group["scheduling"] == "await" and len(group["writes"]) == 1
    unsafe, _ = inspect_policy(
        ACTION.replace(original, tx.replace("t.update", "database.update"))
    )
    assert unsafe["transaction"] is None


def test_frozen_policy_is_an_additive_projection():
    from pathlib import Path

    kit = Path(__file__).resolve().parents[1] / "docs" / "experiments" / "saas"
    enriched = json.loads((kit / "policy-snapshot.json").read_bytes())
    actions = enriched["behavior"]["actions"]
    policies = {k: v.pop("policy") for k, v in actions.items() if "policy" in v}
    anchors = {
        k: v.pop("policy") for k, v in enriched["evidence"].items() if "policy" in v
    }
    assert policies.keys() == anchors.keys()
    assert len(policies) == 5
    assert sum("credential" in policy for policy in policies.values()) == 2
    assert sum(policy["transaction"] is not None for policy in policies.values()) == 2
    password = policies["server_action:updatePassword"]
    assert password["transaction"]["atomicity"] == "unknown"
    assert password["form"]["unknown_fields"] == "strip"
    assert enriched == json.loads((kit / "snapshot.json").read_bytes())


def test_insert_defaults_are_limited_to_omitted_parameters(inspect_policy, tmp_path):
    models = tmp_path / "app" / "models.ts"
    models.write_text(
        SCHEMA.replace("c:text('event')", "c:text('event'),info:text('detail')")
    )
    action = ACTION.replace("function log(a,b,c)", "function log(a,b,c,extra)").replace(
        "entry={a,b,c}", "entry={a,b,c,info:extra ?? ''}"
    )
    for fallback, expected in [
        ("''", {"literal": ""}),
        ("null", {"literal": None}),
        ("'DO_NOT_EXPORT'", None),
    ]:
        policy, evidence = inspect_policy(
            action.replace("extra ?? ''", "extra ?? " + fallback)
        )
        insert = policy["transaction"]["writes"][1]
        assert insert["values"].get("detail") == expected
        if expected:
            assert (
                evidence["transaction"]["writes"][1]["defaults"]["detail"]["file"]
                == "app/action.ts"
            )
    for changed in (
        action.replace("Kind.CHANGE)", "Kind.CHANGE, next)"),
        action.replace("c,extra)", "c,extra='DO_NOT_EXPORT')"),
    ):
        policy, _ = inspect_policy(changed)
        assert policy["transaction"] is None


def test_insert_default_is_the_only_snapshot_change():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "docs" / "experiments" / "saas"
    current = json.loads((root / "rebuild" / "snapshot.json").read_bytes())
    for name in ("server_action:updatePassword", "server_action:updateAccount"):
        writes = current["behavior"]["actions"][name]["policy"]["transaction"]["writes"]
        assert writes[1]["values"].pop("ip_address") == {"literal": ""}
        sources = current["evidence"][name]["policy"]["transaction"]["writes"]
        assert sources[1].pop("defaults")["ip_address"]["line"] > 0
    assert current == json.loads((root / "policy-snapshot.json").read_bytes())


def test_control_condition_matches_its_own_action(inspect_policy, tmp_path):
    view = tmp_path / "app/page.tsx"
    source = """import {change} from './action'
    export default function Page(){
      const editor = viewer?.role === 'owner'
      return <form action={change}><button disabled={!editor}>Save</button></form>
    }"""
    view.write_text(source)
    inspect_policy()

    def review():
        return build(tmp_path).snapshot()["consistency"]["by_reason"]

    assert review() == {"role-control-without-observed-check": 1}
    inspect_policy(
        ACTION.replace(
            "const ok=", "if(account.role!=='owner') return {error:true}; const ok="
        )
    )
    assert not review()
    inspect_policy()
    view.write_text(source.replace("disabled={!editor}", "disabled={pending}"))
    assert not review()


def test_awaited_insert_before_conditional_rejection(inspect_policy, tmp_path):
    insert = "await database.insert(events).values({a:1})"
    lookup = "const rows=await database.select().from(links).where(same(links.userId,account.id))"
    check = "if(!rows.length) return {error:true}"

    def reasons(block):
        inspect_policy(ACTION.replace("const ok=", block + "; const ok="))
        return build(tmp_path).snapshot()["consistency"]["by_reason"]

    assert reasons(f"{insert}; {lookup}; {check}") == {"write-before-rejection": 1}
    assert not reasons(f"{lookup}; {check}; {insert}")
    assert not reasons(f"if(next){{{insert}}}; {lookup}; {check}")
    assert not reasons(f"{insert}; {lookup}; const cb=()=>{{{check}}}")

"""Snapshots join separately reviewable facts without importing the source."""

import json
import os
import shutil

import pytest
from plume.cli import main
from plume.graph import build


@pytest.fixture
def scripts():
    if not shutil.which("node") or not (
        os.environ.get("PLUME_TYPESCRIPT") or shutil.which("tsc")
    ):
        pytest.skip("Node and TypeScript required")


def project(tmp_path):
    folder = tmp_path / "app"
    folder.mkdir()
    (folder / "page.tsx").write_text("""
    import {save} from './actions'
    export default function Page(){return <form action={save}>
      <input name="email" maxLength={40} defaultValue="PRIVATE_EMAIL" />
      <input type="hidden" name="id" value="PRIVATE_VALUE" />
      </form>}
    """)
    (folder / "actions.ts").write_text("""
    'use server'
    import {z as check} from "zod"
    import {wrapped as validate} from "./guard"
    const input=check.object({
      email:check.string().email('PRIVATE_ERROR').min(3).max(255),
      id:check.number(), role:check.enum(['member','owner']).optional()
    })
    export const save=validate(input,async data=>data)
    throw new Error("must not run")
    """)
    (folder / "guard.ts").write_text("""
    export function wrapped(schema, execute){
      return async (prev, values) => {
        const r=schema.safeParse(Object.fromEntries(values))
        if (!r.success) return {error: true}
        return execute(r.data)
      }
    }""")
    return folder


def test_joined_snapshot(tmp_path, scripts, capsys):
    project(tmp_path)
    assert main(["snapshot", str(tmp_path)]) == 0
    raw = capsys.readouterr().out
    s = json.loads(raw)
    assert s == build(tmp_path).snapshot()
    assert "PRIVATE" not in raw and str(tmp_path) not in raw
    assert s["version"] == 1 and s["format"] == "plume.application"
    action = "server_action:save"
    page = s["structure"]["routes"]["route:GET /"]
    assert page["actions"] == [action]
    (form,) = s["presentation"]["forms"]
    assert form["action"] == action and form["view"] in page["views"]
    assert s["evidence"][action]["validation"]["guard_file"] == "app/guard.ts"
    assert s["behavior"]["actions"][action]["validation"]["fields"] == [
        dict(type="string", name="email", min=3, max=255, email=True),
        dict(type="number", name="id"),
        dict(type="enum", name="role", choices=["member", "owner"], optional=True),
    ]
    assert {issue["reason"] for issue in s["review"]} == {
        "form-text-to-number",
        "different-max",
    }


@pytest.mark.parametrize(
    "name,old,new",
    [
        ("actions.ts", 'from "zod"', 'from "other"'),
        ("guard.ts", "!r.success", "r.success"),
        ("guard.ts", "Object.fromEntries(values)", "coerce(values)"),
        ("guard.ts", "execute(r.data)", "execute(values)"),
    ],
)
def test_unverified_validation_is_unknown(tmp_path, scripts, name, old, new):
    f = project(tmp_path) / name
    f.write_text(f.read_text().replace(old, new))
    s = build(tmp_path).snapshot()
    assert s["behavior"]["actions"]["server_action:save"]["validation"] is None
    assert not s["review"]


def test_partial_rules_and_separate_presentation(tmp_path, scripts):
    folder = project(tmp_path)
    before = build(tmp_path).snapshot()
    p = folder / "page.tsx"
    p.write_text(p.read_text().replace("{40}", "{255}"))
    after = build(tmp_path).snapshot()
    assert before["behavior"] == after["behavior"]
    assert before["presentation"] != after["presentation"]
    p = folder / "actions.ts"
    p.write_text(p.read_text().replace("check.number()", "check.coerce.number()"))
    s = build(tmp_path).snapshot()
    assert s["behavior"]["actions"]["server_action:save"]["validation"]["partial"]
    assert not s["review"] and s["gaps"]


def test_python_snapshot(tmp_path):
    (tmp_path / "app.py").write_text("""
from chirp import App
app=App()
@app.route("/")
def page():
    return "PRIVATE_VALUE"
    """)
    s = build(tmp_path).snapshot()
    assert "route:GET /" in s["structure"]["routes"]
    assert "PRIVATE_VALUE" not in json.dumps(s)


def test_comparisons_from_callback(tmp_path, scripts, capsys):
    folder = project(tmp_path)
    (folder / "actions.ts").write_text("""
    'use server'
    import {z} from 'zod'
    import {wrapped} from './guard'
    const values=z.object({first:z.string().min(3),second:z.string().min(4),third:z.string().min(5)})
    export const save=wrapped(values,async data=>{
      const {first,second,third:confirm}=data
      if(first===second)return {error:'PRIVATE'}
      if(confirm!==second){return {error:'PRIVATE'}}
      if(first===confirm)return {ok:true}
      if(first==confirm)return {error:'loose'}
      if(first===confirm)return {error:'unknown',...other}
      if(first!==other)return {error:'unbound'}
      return {ok:true}
    })
    """)
    snapshot = build(tmp_path).snapshot()
    action = "server_action:save"
    item = snapshot["behavior"]["actions"][action]
    assert item["comparisons"] == [
        dict(left="first", right="second", require="different"),
        dict(left="third", right="second", require="equal"),
    ]
    assert snapshot["evidence"][action]["validation"]["comparison_lines"] == [8, 9]
    path = tmp_path / "app.json"
    path.write_text(json.dumps(snapshot))
    args = ["contracts", str(path), "--cross-field"]
    assert main(args) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["scope"] == "comparisons" and plan["review"] == []

    def matches(fields):
        a, b, c = (fields[k] for k in ("first", "second", "third"))
        assert len(a) >= 3 and len(b) >= 4 and len(c) >= 5
        return a != b, b == c

    assert [matches(c["form"]) for c in plan["cases"]] == [
        (True, True),
        (False, True),
        (True, False),
    ]
    assert main([*args, "--pytest"]) == 0
    module = {}
    exec(capsys.readouterr().out, module)
    assert module["PLAN"] == plan
    for case in plan["cases"]:
        module["test_validation"](
            case, lambda key, fields: key == action and all(matches(fields))
        )
    item["comparisons"].append(dict(left="first", right="third", require="equal"))
    path.write_text(json.dumps(snapshot))
    assert main(args) == 0
    plan = json.loads(capsys.readouterr().out)
    assert not plan["cases"] and "no compatible" in plan["review"][0]["reason"]
    item["comparisons"][0]["left"] = "missing"
    path.write_text(json.dumps(snapshot))
    assert main(args) == 1
    assert "Invalid" in capsys.readouterr().err


def test_linked_trial_and_portable_agreement(tmp_path, scripts):
    from plume._graph_portable import export

    folder = tmp_path / "app"
    folder.mkdir()
    (folder / "actions.ts").write_text("""'use server'
    import {start} from './provider'
    export async function purchase(data){await start(data)}
    export async function unrelated(data){return null}
    """)
    (folder / "provider.ts").write_text("""export async function start(data){
        await stripe.checkout.sessions.create({subscription_data:{trial_period_days:14}})
    }""")
    source = """import {purchase,unrelated} from './actions'
    function Card(){return <form action={purchase}><button>Buy</button></form>}
    export default function Page(){
      return <Card name={plan.name || 'Base'} price={plan.price || 42} trialDays={plan.days || 7}/>
    }"""

    def inspect(text):
        (folder / "page.tsx").write_text(text)
        s = build(tmp_path).snapshot()
        assert "view_hints" not in s["presentation"]
        assert export(tmp_path)["review"] == s["review"]
        return s["review"]

    (issue,) = inspect(source)
    assert (issue["reason"], issue["fallback_days"], issue["checkout_days"]) == (
        "trial-duration",
        7,
        14,
    )
    assert not inspect(source.replace("|| 7", "|| 14"))
    assert not inspect(source.replace("action={purchase}", "action={unrelated}"))

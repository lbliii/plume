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

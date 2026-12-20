"""Portable observations extend the review snapshot without executing the app."""

import json
import os
from pathlib import Path
import shutil

import pytest
from plume.cli import main


def test_portable_is_additive_and_contains_all_entrypoints():
    root = Path(__file__).resolve().parents[1] / "docs" / "experiments"
    s = json.loads((root / "starter" / "snapshot.json").read_bytes())
    assert s.pop("portable")["version"] == 1
    models = s["structure"].pop("models")
    assert len(models["lib/db/schema.ts"]) == 5
    flows = s["behavior"].pop("flow_hints")
    assert all(
        any(x["name"] == action["name"] for v in flows.values() for x in v)
        for action in s["behavior"]["actions"].values()
    )
    views = s["presentation"].pop("view_hints")
    assert len(views["app/(dashboard)/pricing/page.tsx"][0]["offers"]) == 2
    assert s == json.loads((root / "saas" / "rebuild" / "snapshot.json").read_bytes())


def test_opt_in_static_observations(tmp_path, capsys):
    if not shutil.which("node") or not (
        os.environ.get("PLUME_TYPESCRIPT") or shutil.which("tsc")
    ):
        pytest.skip("Node and TypeScript required")
    app = tmp_path / "app"
    app.mkdir()
    (app / "page.tsx").write_text("""import {send} from './ops'
    export default function Home(){
      const allowed = viewer?.role === "owner";
      return <main><h1>Account <span>details</span></h1><Link href="/inbox">Inbox</Link>
      <form action={send}><input name="email" defaultValue="PRIVATE_PAYLOAD" disabled={!allowed}/>
      <button disabled={pending || !allowed}>{pending ? "Waiting" : "Send"}</button>
      <input disabled/><input disabled={process.env.PRIVATE_PAYLOAD}/></form></main>
    }""")
    (app / "ops.ts").write_text("""'use server'
    import {pgTable, integer} from 'drizzle-orm/pg-core'
    const receipts=pgTable("receipts",{id:integer("id").primaryKey(),owner:integer("owner").notNull()})
    export async function send(form){
      const key=process.env.PRIVATE_PAYLOAD
      if(!form) return {error:"PRIVATE_PAYLOAD"}
      await db.insert(receipts).values({owner:actor.id,secret:"PRIVATE_PAYLOAD"})
      redirect("/inbox")
    }
    throw Error("must never execute")
    """)
    (app / "unused.tsx").write_text(
        "export function Extra(){return <h1>PRIVATE_PAYLOAD</h1>}"
    )
    (tmp_path / "middleware.ts").write_text("""
    const prefix='/area'
    export function middleware(req) {
      const inside=req.path.startsWith(prefix)
      if(inside && !token) return NextResponse.redirect(new URL('/login',req.url))
    }""")

    def run(*flags):
        assert main(["snapshot", *flags, str(tmp_path)]) == 0
        raw = capsys.readouterr().out
        assert "PRIVATE_PAYLOAD" not in raw and "must never execute" not in raw
        return json.loads(raw)

    ordinary = run()
    s = run("--portable")
    assert s == run("--portable")
    view = s["presentation"].pop("view_hints")["app/page.tsx"][0]
    assert view["labels"] == ["Account", "details", "Inbox", "Waiting", "Send"]
    email, button, bare, unknown = view["disabled"]
    assert email["field"] == "email"
    assert email["condition"] == {"absent_or_false": "allowed"}
    assert button["condition"] == {"any": ["pending", email["condition"]]}
    assert button["local_comparisons"] == {
        "allowed": {"equals": ["viewer.role", {"literal": "owner"}]}
    }
    assert bare["condition"] is True
    assert unknown["condition"] == "?"
    assert s["structure"].pop("models")["app/ops.ts"][0]["columns"][0]["primaryKey"]
    hints = s["behavior"].pop("flow_hints")
    assert "app/unused.tsx" not in hints
    assert hints["middleware.ts"][0]["events"][0]["prefix"] == "/area"
    assert hints["app/ops.ts"][0]["events"][1]["values"] == {
        "owner": "actor.id",
        "secret": "?",
    }
    assert hints["app/ops.ts"][0]["events"][-1]["to"] == "/inbox"
    s.pop("portable")
    assert s == ordinary


def test_starter_replay_covers_snapshot():
    """Tie the published scores to the recorded inputs and observed deltas."""
    root = Path(__file__).resolve().parents[1] / "docs/experiments/starter"
    snapshot = json.loads((root / "snapshot.json").read_text())
    reference = [
        json.loads(line) for line in (root / "oracle.ndjson").read_text().splitlines()
    ]
    keys = [(r["probe"]["action"], r["probe"]["name"]) for r in reference]
    assert len(keys) == len(set(keys)) == 89
    actions = {a["name"] for a in snapshot["behavior"]["actions"].values()}
    routes = {"GET " + key.split(":")[0] for action, key in keys if action == "page"}
    routes.update(
        {
            "GET /api/user",
            "GET /api/team",
            "GET /api/stripe/checkout",
            "POST /api/stripe/webhook",
        }
    )
    assert routes == {r["route"] for r in snapshot["structure"]["routes"].values()}
    assert {a for a, _ in keys} == actions | {
        "page",
        "user",
        "team",
        "checkout",
        "webhook",
    }
    for name in ("cedar", "alder"):
        report = json.loads((root / f"{name}.json").read_text())
        records = report["observations"]
        assert [(r["action"], r["name"]) for r in records] == keys
        assert not report["missing_columns"] and not report["unseen_form_actions"]
        assert report["passwords"] == {"cases": 112, "differences": []}
        changed = [r for r in records if r["differences"]]
        assert [r["action"] for r in changed] == ["signUp"] * 2 + [
            "removeTeamMember"
        ] * 3
        assert sum("outcome" in r["differences"] for r in changed) == 3
        assert report["invite_button_enabled"] == {"owner": True, "member": True}

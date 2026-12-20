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
      return <main><h1>Account</h1><Link href="/inbox">Inbox</Link>
      <form action={send}><input name="email" defaultValue="PRIVATE_PAYLOAD"/></form></main>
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
    assert s["presentation"].pop("view_hints")["app/page.tsx"][0]["labels"] == [
        "Account",
        "Inbox",
    ]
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

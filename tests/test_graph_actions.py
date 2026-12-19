"""Evidence from source only. The scanner never imports the tested app."""

import os
import shutil
import json

import pytest
from plume.graph import ApplicationGraph, build


@pytest.fixture(scope="module", autouse=True)
def compiler():
    if not shutil.which("node") or not (
        os.getenv("PLUME_TYPESCRIPT") or shutil.which("tsc")
    ):
        pytest.skip("Requires Node and a trusted TypeScript compiler")
    with ApplicationGraph.script_session():
        yield


def project(root, sources):
    for name, s in sources.items():
        p = root / name
        p.parent.mkdir(exist_ok=True, parents=True)
        p.write_text(s)
    return build(root)


schema = """
import {pgTable as create,text,integer} from 'drizzle-orm/pg-core'
import {drizzle as connect} from 'drizzle-orm/postgres-js'
export const db=connect(client)
export const jobs=create('print_jobs',{id:integer('id'), title:text('job_title'),owner:integer('owner_id')})
export const people=create('people',{id:integer('id'),name:text('display_name')})
throw Error('must not run')
"""


def actions(g, path):
    return [
        v.split("#")[-1]
        for v in g.report("GET " + path, brief=True).get("server_actions", ())
    ]


def test_wrapped_actions_and_prop_dispatch(tmp_path):
    sources = {
        "src/store.ts": schema,
        "src/lib/actions.ts": """
      "use server";
      import {db as store,jobs} from "@/store"
      import {wrap} from "./wrap"
      export const save=wrap(async(data)=>{
        const row={title:data.title,owner:1}
        await store.insert(jobs).values(row)
      })
      export async function drop(){ await store.delete(jobs).where(eq(jobs.id,id)) }
    """,
        "src/lib/wrap.ts": """
        import {db,people} from '../store'
        export function wrap(fn){return async v=>{await db.select().from(people);return fn(v)}}
    """,
        "src/Editor.tsx": """
        'use client'
        import {useActionState as useAction} from 'react'
        import {save as add,drop} from './lib/actions'
        export function Editor({mode}) {
            const [s,dispatch]=useAction(mode==='new'?add:drop,{})
            return <form action={dispatch}><button>Submit</button></form>
        }
    """,
        "src/app/page.tsx": "import {Editor} from '@/Editor'; export default ()=> <Editor mode='new'/>",
        "src/app/remove/page.tsx": "import {Editor} from '@/Editor'; export default ()=> <Editor mode='remove'/>",
    }
    g = project(tmp_path, sources)
    assert not g.gaps
    assert actions(g, "/") == ["save"]
    assert actions(g, "/remove") == ["drop"]
    assert "database" not in g.report("GET /")
    assert g.report("save")["sql_columns"]["writes"] == [
        "print_jobs.job_title",
        "print_jobs.owner_id",
    ]
    assert g.report("save")["database"]["reads"] == ["people"]
    assert g.report("drop")["sql_columns"]["row_deletes"] == ["print_jobs"]
    g = project(
        tmp_path,
        {"src/app/page.tsx": sources["src/app/page.tsx"].replace("'new'", "{choice}")},
    )
    assert not actions(g, "/") and actions(g, "/remove") == ["drop"]
    assert any("conditional server action" in m for _, m in g.gaps)


def test_shared_layout_delegation_and_joins(tmp_path):
    g = project(
        tmp_path,
        {
            "db.ts": schema,
            "logout.ts": """
    'use server'
    import {db,jobs,people} from './db'
    export async function end(){
        const list = await db.select({who:people.name,title:jobs.title}).from(jobs).leftJoin(people,eq(jobs.owner,people.id))
        await db.update(jobs).set({title:'do-not-persist'}).where(eq(jobs.id,1))
    }
    """,
            "app/layout.tsx": """import {end} from '../logout'
      export default function Shell({children}) {
        async function close(){await end()}
        return <><form action={close}/>{children}</>
      }""",
            "app/page.tsx": "export default ()=>null",
            "app/docs/page.tsx": "export default ()=>null",
            "app/api/route.ts": "export function POST(){return new Response()}",
        },
    )
    assert not g.gaps and actions(g, "/") == actions(g, "/docs") == ["end"]
    assert not g.report("POST /api").get("server_actions")
    assert g.report("end")["database"]["reads"] == ["people", "print_jobs"]
    assert g.report("end")["sql_columns"]["writes"] == ["print_jobs.job_title"]
    assert "do-not-persist" not in json.dumps(g.report())


def test_spread_and_relational_query(tmp_path):
    g = project(
        tmp_path,
        {
            "db.ts": schema
            + """
    import {relations} from 'drizzle-orm'
    export const jobOwners=relations(jobs,({one})=>({owner:one(people)}))
    export function rename(id,data){ return db.update(jobs).set({...data}).where(eq(jobs.id,id)) }
    """,
            "app/api/route.ts": """
    import {db,rename} from '../../db'
    export async function GET(){return db.query.jobs.findMany({with:{owner:{columns:{name:true}}}})}
    export async function PATCH(){await rename(1,{title:'a'});await rename(2,{title:'b'})}
    """,
        },
    )
    cols = g.report("GET /api")["sql_columns"]["reads"]
    assert "people.display_name" in cols and "people.id" not in cols
    result = g.report("PATCH /api")
    assert result["sql_columns"]["writes"] == ["print_jobs.job_title"]
    assert result["sql_columns"]["incomplete_sites"] == 1 and result["gaps"]


def test_unsupported_or_ambiguous(tmp_path):
    g = project(
        tmp_path,
        {
            "db.ts": schema,
            "src/db.ts": schema,
            "app/page.tsx": """import {db} from '@/db'; export default function Home(){
       const fake={}; fake.insert(jobs).values({title:1});return <form action={other}/> }""",
            "app/api/route.ts": """import {db} from '../../db'
    export function DELETE(){db.delete(resolveTable())}
    export function POST(db){db.update(jobs).set({title:1})}""",
        },
    )
    assert any("alias" in s for _, s in g.gaps)
    assert not actions(g, "/") and not g.report("GET /").get("database")
    assert g.report("DELETE /api")["database"]["gaps"] == 1
    assert not g.report("POST /api").get("database")
    assert any("ambiguous Drizzle" in s for _, s in g.gaps)


def test_inline_action_is_separate_from_render(tmp_path):
    g = project(
        tmp_path,
        {
            "db.ts": schema,
            "app/page.tsx": """import {db,jobs} from '../db'
        export default function Queue(){
            async function clear(){
                'use server'
                await db.delete(jobs)
            }
            return <form action={clear}/>
        }""",
        },
    )
    assert actions(g, "/") == ["clear"]
    assert g.report("clear")["database"]["writes"] == ["print_jobs"]
    assert "database" not in g.report("GET /")

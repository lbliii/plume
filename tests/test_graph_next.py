"""Standalone Next projects with no npm metadata, installed app code or config."""

import os
import shutil

import pytest
from plume.graph import build, ApplicationGraph


@pytest.fixture(scope="module", autouse=True)
def compiler():
    if not shutil.which("node") or not (
        os.getenv("PLUME_TYPESCRIPT") or shutil.which("tsc")
    ):
        pytest.skip("Requires Node and a trusted TypeScript compiler")
    with ApplicationGraph.script_session():
        yield


def files(root, items):
    for name, source in items.items():
        p = root / name
        p.parent.mkdir(exist_ok=True, parents=True)
        p.write_text(source)


def test_app_router_without_dependencies(tmp_path):
    files(
        tmp_path,
        {
            "src/app/(shop)/items/[id]/page.tsx": """
    import Details from '../../../../widgets/Details'
    import {find as lookup} from '../../../../db'
    export default async function Page() { return <Details row={lookup()}/> }
    """,
            "src/widgets/Details.tsx": """
    'use client'
    import Go from 'next/link'
    export default ({row}) => <><Go href={"/?tab=home"}>Home</Go>
        <form action={`/api/items/${row.id}`} method="post"/>
        </>""",
            "src/app/page.jsx": "export default () => <h1>Hello</h1>",
            "src/app/layout.tsx": """import './global.css'
    export default function Root({children}) { return <html><body>{children}</body></html> }""",
            "src/app/global.css": "body { color: red }",
            "src/app/(shop)/layout.jsx": "export default function Shop({children}){return <div>{children}</div>}",
            "src/app/api/items/[id]/route.ts": """
    export const POST=async (req:Request)=>db.prepare("UPDATE items SET title=? WHERE id=?").run()
    function DELETE() {}
    function patch() {return new Response('ok')}
    export {patch as PATCH}""",
            "src/db.ts": """throw new Error('must not run')
    db.exec("CREATE TABLE items (id INTEGER PRIMARY KEY, title TEXT)")
    export function find(){return db.prepare('SELECT title FROM items WHERE id=?').get()}""",
            "src/app/_private/page.tsx": "export default function Hide(){}",
            ".next/app/page.js": "export default () => null",
            "node_modules/app/page.js": "export default () => null",
        },
    )
    g = build(tmp_path)
    assert not g.gaps
    item = "GET /items/{id}"
    post = "POST /api/items/{id}"
    assert g.report(brief=True)["routes"] == [
        "GET /",
        item,
        "PATCH /api/items/{id}",
        post,
    ]
    assert g.report("src/app/global.css", brief=True)["routes"] == ["GET /", item]
    assert g.report("Shop", brief=True)["routes"] == [item]
    assert g.report("src/widgets/Details.tsx", brief=True)["routes"] == [item]
    component = next(k for k, n in g.nodes.items() if n["kind"] == "component")
    assert g.nodes[component]["client_boundary"]
    assert {(rel, dst) for src, rel, dst, *_ in g.references[component]} == {
        ("links_to", "route:GET /"),
        ("submits_to", "route:" + post),
    }
    assert g.report(item, brief=True)["sql_columns"]["reads"] == [
        "items.id",
        "items.title",
    ]
    assert g.report(post, brief=True)["sql_columns"]["writes"] == ["items.title"]


def test_dynamic_and_private_routes(tmp_path):
    files(
        tmp_path,
        {
            "app/page.tsx": "export default () => <><form action={submit} /><a href={url}>Go</a><Unknown/></>",
            "app/[...slug]/page.tsx": "export default () => null",
            "app/@panel/page.tsx": "export default () => null",
            "app/api/route.ts": "const GET = () => null",
            "app/fail/page.tsx": "export default makePage(opts)",
        },
    )
    g = build(tmp_path)
    assert not g.observation_inputs(
        {"app/page.tsx": b" "}, isolated_handlers=True
    ).complete
    assert not g.references.get("route:GET /")
    assert "route:GET /api" not in g.nodes
    assert "route:GET /{...slug}" not in g.nodes
    gaps = " ".join(msg for key, msg in g.gaps)
    for label in (
        "dynamic JSX form",
        "dynamic JSX a",
        "unsupported Next route",
        "unresolved Next export",
        "unresolved JSX component",
        "no supported HTTP method",
    ):
        assert label in gaps


def test_scope_changes(tmp_path):
    source = {
        "app/layout.jsx": "import Nav from './Nav'; export default ({children}) => <><Nav/>{children}</>",
        "app/Nav.jsx": "// 🪶\nexport default function Nav(){return <a href='/'>Home</a>}",
        "app/page.jsx": "export default ()=> <div>Welcome</div>",
        "app/other/page.jsx": "export default ()=> <div>Other</div>",
        "app/api/route.js": "export function GET(){return 1} export function POST(){return 2}",
    }

    def capture(updates):
        contents = source | updates
        files(tmp_path, contents)
        g = build(tmp_path)
        data = {name: s.encode() for name, s in contents.items()}
        f = g.observation_inputs(data, isolated_handlers=True)
        assert f.complete
        return f, g.observation_inputs(data)

    a, global_a = capture({})
    for file, old, new, expected in [
        ("app/Nav.jsx", "Home", "All", ["GET /", "GET /other"]),
        ("app/page.jsx", "Welcome", "Hi", ["GET /"]),
        ("app/api/route.js", "return 2", "return 3", ["POST /api"]),
    ]:
        b, global_b = capture({file: source[file].replace(old, new)})
        assert global_a.shared != global_b.shared
        assert a.shared == b.shared
        assert sorted(r for r in a.routes if a.routes[r] != b.routes[r]) == expected


def test_duplicate_group_route_and_unknown_alias(tmp_path):
    files(
        tmp_path,
        {
            "app/(a)/page.tsx": "export default () => <div/>",
            "app/(b)/page.tsx": "import {box} from '@/lib'; export default () => box()",
        },
    )
    g = build(tmp_path)
    assert any("duplicate Next route" in s for _, s in g.gaps)
    assert any("alias" in s for _, s in g.gaps)


def test_template_expression_may_hit_static_sibling(tmp_path):
    files(
        tmp_path,
        {
            "app/page.tsx": "export default () => <a href={`/posts/${slug}`}>Go</a>",
            "app/posts/[slug]/page.tsx": "export default ()=>null",
            "app/posts/new/page.tsx": "export default ()=>null",
        },
    )
    g = build(tmp_path)
    assert any("ambiguous JSX substitution" in msg for _, msg in g.gaps)
    assert not g.references.get("route:GET /posts/{slug}")

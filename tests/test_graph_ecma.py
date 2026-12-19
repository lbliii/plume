"""Source-only Express inference. No npm project or server is needed."""

import json
import os
import shutil
import pytest
from plume.graph import ApplicationGraph, build
from plume.cli import main


@pytest.fixture
def compiler():
    if not shutil.which("node") or not (
        os.getenv("PLUME_TYPESCRIPT") or shutil.which("tsc")
    ):
        pytest.skip("Requires a trusted TypeScript installation and Node")
    with ApplicationGraph.script_session():
        yield


def test_absent_compiler_is_explicit(tmp_path, monkeypatch):
    monkeypatch.delenv("PLUME_TYPESCRIPT", raising=False)
    monkeypatch.setenv("PATH", "")
    script = tmp_path / "app.ts"
    script.write_text("app.get('/', (req, res) => res.send('hello'));")
    with pytest.raises(ValueError, match="TypeScript"):
        build(script)
    assert build(tmp_path).gaps


@pytest.mark.parametrize("ext", ["js", "ts", "mts", "cjs"])
def test_no_execution_or_lookalikes(tmp_path, compiler, ext):
    f = tmp_path / ("app." + ext)
    f.write_text("""throw new Error("never run me")
// app.delete('/ignored', no)
const sample = "router.get('/fake', run)"
const cache = new Map()
cache.get('/not-a-route')
app.post('/items/:id', (req, res) => {
  const s = db.prepare("UPDATE items SET title = ? WHERE id = ?")
  s.run(req.body.title, req.params.id)
})
db.exec('CREATE TABLE items(id INTEGER PRIMARY KEY, title TEXT)')
""")
    g = build(f)
    assert [n["name"] for n in g.nodes.values() if n["kind"] == "route"] == [
        "POST /items/{id}"
    ]
    report = g.report("POST /items/{id}", brief=True)
    assert report["sql_columns"]["writes"] == ["items.title"]
    assert "never run me" not in json.dumps(report)


def test_mounted_router_alias_and_helper(tmp_path, compiler):
    (tmp_path / "index.ts").write_text("""
        import express from 'express'
        import api from './routes.js'
        const app=express()
        app.use('/v1', api)
    """)
    (tmp_path / "routes.ts").write_text("""
        import {Router} from 'express'
        import {list as show} from './handlers'
        const r=Router()
        r.get('/items',show)
        export default r
    """)
    (tmp_path / "handlers.ts").write_text("""
        type Row = {name:string}
        db.exec('CREATE TABLE items(name TEXT)')
        function query():Row[] {return db.prepare('SELECT name FROM items').all()}
        export async function list(req:Request,res:Response):Promise<void>{
            res.render('items.html',{rows:query()})
        }
    """)
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates/items.html").write_text("<h1>Items</h1>")
    g = build(tmp_path)
    assert not g.gaps
    assert g.report("GET /v1/items", brief=True)["sql_columns"]["reads"] == [
        "items.name"
    ]
    assert g.report("templates/items.html")["routes"] == ["GET /v1/items"]


def test_dynamic_syntax_fails_closed(tmp_path, compiler):
    p = tmp_path / "routes.ts"
    p.write_text(
        "app.get(prefix, handler); app.post('/jobs', (req,res)=>{db.prepare(req.body.sql); res.render(name)})"
    )
    g = build(p)
    assert len(g.gaps) >= 3
    assert not g.observation_inputs(
        {"routes.ts": p.read_bytes()}, isolated_handlers=True
    ).complete
    p.write_text("app.get('/jobs', (req => {")
    assert build(p).gaps


def test_esm_default_and_scoped_edits(tmp_path, compiler, capsys):
    p = tmp_path / "routes.mjs"
    f = tmp_path / "handlers.mjs"
    p.write_text(
        "import act from './handlers.mjs'; app.get('/a',act); app.get('/b', (req,res)=>res.send('other'))"
    )

    def versions(word):
        f.write_text(
            "// 🪶\nexport default function read(req,res){res.send('" + word + "')}"
        )
        g = build(tmp_path)
        return g.observation_inputs(
            {file.name: file.read_bytes() for file in [p, f]}, isolated_handlers=True
        )

    a, b = versions("one"), versions("two")
    assert a.complete and a.shared == b.shared
    assert a.routes["GET /b"] == b.routes["GET /b"]
    assert a.routes["GET /a"] != b.routes["GET /a"]
    assert main(["graph", str(tmp_path), "--brief"]) == 0
    assert set(json.loads(capsys.readouterr().out)["routes"]) == {"GET /a", "GET /b"}


def test_dynamic_mount_does_not_invent_an_unprefixed_route(tmp_path, compiler):
    (tmp_path / "api.js").write_text("""
    const child=express.Router()
    child.get('/shown',(req,res)=>res.send('ok'))
    app.use(process.env.BASE,child)
    """)
    g = build(tmp_path)
    assert g.gaps and "route:GET /shown" not in g.nodes


def test_file_scope_and_missing_import(tmp_path, compiler):
    app = tmp_path / "app.mjs"
    app.write_text("import show from './missing.mjs'; app.get('/',show)")
    (tmp_path / "unrelated.js").write_text("app.get('/elsewhere',(req,res)=>res.end())")
    g = build(app)
    assert "route:GET /elsewhere" not in g.nodes
    assert any("unresolved local import" in why for _, why in g.gaps)
    assert "route:GET /elsewhere" in build(tmp_path).nodes


def test_no_local_compiler_import(tmp_path, monkeypatch):
    (tmp_path / "app.ts").write_text("app.get('/',show)")
    compiler = tmp_path / "untrusted.js"
    compiler.write_text("throw new Error()")
    monkeypatch.setenv("PLUME_TYPESCRIPT", str(compiler))
    with pytest.raises(ValueError, match="trusted"):
        build(tmp_path)

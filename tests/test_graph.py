"""Change context is source-addressed, conservative and independent of viewer data."""

import json
from pathlib import Path

import pytest

from plume.cli import main
from plume.graph import build
from plume.routes import RouteTree

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_live_impact_is_scoped_to_the_affected_block_and_topic():
    g = build(EXAMPLES / "live/runs")
    r = g.report("Run.status")
    assert r["ok"] and r["routes"] == ["GET /runs/{run_id}"]
    assert "topic:runs/{run_id}/status" in r["context"]
    assert all("terminal" not in k for k in r["nodes"])
    assert any(e["relation"] == "reads" and e["target"].endswith("#status")
               and e["evidence"] == "kida" and e["line"] == 30 for e in r["edges"])
    assert g.report("Line.text", brief=True)["live"][0]["mode"] == "append"
    assert len(g.report("/runs/{run_id}", brief=True)["live"]) == 2
    assert r["gaps"] and not any("r1" in k for k in r["nodes"])


def test_nested_records_collisions_and_precise_focus():
    wiki = build(EXAMPLES / "gaps/wiki")
    r = wiki.report("Fact.v")
    assert any(e["relation"] == "reads" and e["line"] == 33 for e in r["edges"])
    assert r["routes"] == ["GET /w/{slug}"]
    g = build(EXAMPLES / "routes/store")
    assert g.report("Product.price")["routes"] == ["GET /", "GET /products/{id}"]
    assert g.report("field:page.plume#Product.price")["routes"] == ["GET /"]
    assert g.report("products/{id}/products.json")["routes"] == ["GET /products/{id}"]
    assert len(g.report("Product.price")["focus"]) == 2
    with pytest.raises(ValueError, match="Unknown focus"):
        g.report("NoSuch.field")


def test_layout_propagates_to_descendants_not_siblings():
    g = build(EXAMPLES / "nested/workspace")
    r = g.report("field:projects/{project}/_layout.plume#Project.name")
    assert r["routes"] == ["GET /projects/{project}", "GET /projects/{project}/runs"]
    assert "projects/{project}/_layout.plume" in g.report("/projects/{project}")["files"]


def test_static_mode_does_not_import_render_or_expose_values(tmp_path, monkeypatch, capsys):
    marker = tmp_path / "marker"
    (tmp_path / "loaders.py").write_text(f"open({str(marker)!r}, 'w').close()")
    (tmp_path / "page.plume").write_text("""@plume 1
title = "PRIVATE_TITLE"

@data
[x]
type = "str"
load = "example"

@layout
<p>PRIVATE_MARKUP {{ x }}</p>
""")
    monkeypatch.setattr(RouteTree, "render", lambda *a, **kw: pytest.fail("rendered"))
    assert main(["graph", str(tmp_path), "--focus", "x", "--json"]) == 0
    result = capsys.readouterr().out
    assert "PRIVATE" not in result and str(tmp_path) not in result and not marker.exists()
    assert json.loads(result)["gaps"][0]["node"] == "loader:example"
    assert main(["graph", str(tmp_path), "--focus", "missing", "--brief"]) == 1
    assert not json.loads(capsys.readouterr().out)["ok"]


def test_component_dependencies_and_dynamic_reads(tmp_path):
    folder = tmp_path / "_components"
    folder.mkdir()
    for name, body in (("label", "{{ text }}"), ("card", "{{ label(text) }}")):
        (folder / f"{name}.plume").write_text(
            '@plume 1\ntitle = "Component"\n\n@layout\n{% def ' + name + '(text) %}' + body + '{% end %}\n'
        )
    page = tmp_path / "page.plume"
    page.write_text("""@plume 1
title = "Test"

@data
[types.Row]
body = "str"
[rows]
type = "list[Row]"
value = [{body = "NEVER_SHOW_THIS"}]
[key]
type = "str"
value = "body"

@layout
{% for row in rows %}
  {{ card(row.body) }}
  {{ row[key] }}
{% end %}
""")
    graph = build(tmp_path)
    result = graph.report("Row.body")
    assert result["ok"] and "NEVER_SHOW_THIS" not in json.dumps(result)
    assert "component:label" in result["context"]
    assert graph.report("component:label")["routes"] == ["GET /"]
    assert any("dynamic Row" in gap["reason"] for gap in result["gaps"])
    assert graph.report("Row.body") == result
    result["nodes"].clear()
    assert graph.report("Row.body")["nodes"]


def test_invalid_source_is_a_partial_graph_and_diagnostics_are_redacted(tmp_path, capsys):
    path = tmp_path / "bad.plume"
    path.write_text('@plume 1\ntitle="x"\n\n@layout\n{{ SECRET }}\n')
    assert main(["graph", str(path), "--json"]) == 1
    output = capsys.readouterr().out
    assert "SECRET" not in output and json.loads(output)["diagnostics"]


def test_registered_host_uses_real_mount_and_never_opens_factory(tmp_path):
    pytest.importorskip("chirp")
    from test_burrow import Host, route_app, setup

    root, path = setup(tmp_path)
    host = Host(path)
    app = route_app(root, prefix="/desk", **host.options())
    graph = build(app)
    r = graph.report("Note.body")
    assert r["ok"] and r["nodes"]["route:GET /desk/{tenant}"]["registered"]
    assert "policy:live_authorize" in r["context"]
    assert r["nodes"]["watch:notes/{tenant}"]["partition"] == "room"
    assert any(e["source"].endswith("#notes.body") and e["evidence"] == "inferred"
               and e["target"].endswith("#Note.body") for e in r["edges"])
    assert graph.report("notes.body")["routes"] == ["GET /desk/{tenant}"]
    assert graph.report("notes.tenant")["routes"] == ["GET /desk/{tenant}"]
    assert graph.report("Note.body", brief=True)["columns"] == ["notes.body"]
    assert graph.report("Note.body", brief=True)["live"][0]["updates"] == "row-eligible"
    assert not host.opened
    assert not any(word in json.dumps(r) for word in ("notes/a", "notes/b", str(tmp_path), "SELECT "))


def test_opaque_watch_and_private_fallback(tmp_path):
    pytest.importorskip("chirp")
    from test_burrow import PAGE, TOPIC, BurrowSource, setup, route_app

    root, _ = setup(tmp_path, PAGE.replace("{{ note.body }}", "{{ tenant }} {{ note.body }}"))

    async def factory(topic):
        raise AssertionError("must not be called")

    r = build(route_app(root, burrow={TOPIC: BurrowSource(factory)},
                        live_authorize=lambda *_: False)).report("Note.body", brief=True)
    assert r["live"][0]["updates"] == "private-block"
    assert any(g["reason"] == "window unresolved" for g in r["gaps"])


def test_real_loader_and_action_registrations(tmp_path):
    pytest.importorskip("chirp")
    from plume.actions import Actions
    from plume.chirp_plugin import route_app
    from plume.loaders import Loaders

    actions = Actions()
    loaders = Loaders()

    @actions.post("/send")
    def send(form, ctx):
        pytest.fail("action ran")

    @loaders.get("inbox")
    def inbox():
        pytest.fail("loader ran")

    page = (Path(__file__).parent / "form_app/page.plume").read_text()
    (tmp_path / "page.plume").write_text(page.replace("input = true\ndefault = []", 'load = "inbox"'))
    g = build(route_app(tmp_path, prefix="/inbox", actions=actions, loaders=loaders))
    result = g.report("loader:inbox")
    assert result["ok"] and result["nodes"]["loader:inbox"]["line"]
    assert result["nodes"]["post:/inbox/send"]["registered"]
    assert result["routes"] == ["GET /inbox"]
    assert any("writes unknown" in gap["reason"] for gap in result["gaps"])


def test_trusted_cli_and_mount_selection(tmp_path, capsys):
    pytest.importorskip("chirp")
    host = tmp_path / "host.py"
    host.write_text(f"""from chirp import App
from plume.chirp_plugin import PlumeRoutes
app = App()
app.mount("/one", PlumeRoutes({str(EXAMPLES / "live/runs")!r}))
app.mount("/two", PlumeRoutes({str(EXAMPLES / "routes/store")!r}))
""")
    args = ["graph", "--trust-host", f"{host}:app", "--brief"]
    assert main(args) == 1
    assert "--mount" in json.loads(capsys.readouterr().out)["error"]
    assert main([*args, "--mount", "/one", "--focus", "Run.status"]) == 0
    assert json.loads(capsys.readouterr().out)["routes"] == ["GET /one/runs/{run_id}"]


def test_typed_arguments_reach_local_defs_without_invoking_them(tmp_path):
    page = tmp_path / "page.plume"
    page.write_text("""@plume 1
title = "Test"

@data
[types.Note]
body = "str"
[types.Author]
name = "str"
[notes]
type = "list[Note]"
value = []
[item]
type = "Author"
value = {name = "Private"}

@layout
{% def render_note(item) %}{{ item.body }}{% end %}
{% for n in notes %}{{ render_note(item=n) }}{% end %}
{{ item.name }}
""")
    graph = build(tmp_path)
    report = graph.report("Note.body")
    assert report["ok"]
    assert any(e["source"].endswith("#Note.body") and e["target"].endswith("#render_note")
               and e["relation"] == "reads" for e in report["edges"])
    assert not any(e["source"].endswith("#Author.name") and e["target"].endswith("#render_note")
                   for e in graph.report()["edges"])

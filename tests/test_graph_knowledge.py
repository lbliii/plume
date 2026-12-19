"""Documentation links are bounded observations, with explicit review for unknowns."""

import json
import pytest
from plume.graph import draft, build
from plume.cli import main

pytest.importorskip("patitas")


def graph():
    return draft(
        dict(
            version=1,
            routes=[
                dict(route="GET /", file="home.py"),
                dict(route="GET /runs", file="runs.py"),
            ],
        )
    )


def test_page_dependencies_and_missing_evidence():
    g = graph()
    docs = {
        "one": "Open [Runs](/runs).\n\nPress **Start**.",
        "two": "`GET /` returns 200.",
    }
    obs = {"GET /runs": dict(labels=["Start"]), "GET /": dict(status=200)}
    old = g.documentation(docs, observations=obs)
    assert all(
        c["status"] == "supported" for rows in old.report().values() for c in rows
    )
    obs["GET /runs"]["labels"].append("Help")
    new = g.documentation(docs, observations=obs, previous=old)
    assert new.rebuilt == ()
    obs["GET /runs"]["labels"].remove("Start")
    bad = g.documentation(docs, observations=obs, previous=new)
    assert bad.rebuilt == ("one",)
    assert bad.report()["one"][-1]["status"] == "contradicted"
    assert bad.pages == g.documentation(docs, observations=obs).pages
    missing = g.documentation({"one": docs["one"]}, previous=bad)
    assert missing.removed == ("two",)
    assert missing.report()["one"][-1]["status"] == "review"
    assert missing.pages == g.documentation({"one": docs["one"]}).pages


def test_changes_in_aliases_and_source():
    g = graph()
    docs = {"guide": "The overview lists runs in ascending name order."}
    first = g.documentation(docs)
    assert first.report()["guide"][0]["status"] == "review"
    obs = {"GET /": {"alias": "Overview", "sort:runs": "ascending name"}}
    second = g.documentation(docs, observations=obs, previous=first)
    assert second.report()["guide"][0]["status"] == "supported"
    obs["GET /runs"] = {"alias": "overview"}
    third = g.documentation(docs, observations=obs, previous=second)
    assert third.report()["guide"][0]["status"] == "review"
    docs["guide"] += " Other advice."
    assert g.documentation(docs, observations=obs, previous=third).rebuilt == ("guide",)


def test_no_inference_from_code_negation_or_absence():
    g = graph()
    doc = "~~~\n`GET /` returns 200.\n~~~\n\n`GET /` never returns 200.\n\n`GET /removed` returns 200."
    rows = g.documentation(
        {"x": doc}, observations={"GET /": {"status": 200}}
    ).report()["x"]
    assert [(c["status"], c["line"]) for c in rows] == [("review", 5), ("review", 7)]
    for facts in [
        {"GET /removed": {}},
        {"GET /": {"reads": []}},
        {"GET /": {"labels": "Start"}},
    ]:
        with pytest.raises(ValueError):
            g.documentation({}, observations=facts)


def test_cli_and_graph_evidence(tmp_path, capsys):
    root = tmp_path / "app"
    root.mkdir()
    (root / "app.py").write_text(
        'from chirp import App, AppConfig\napp=App(config=AppConfig(template_dir="views"))\n@app.route("/")\ndef index():\n    return db.execute("SELECT title FROM items").fetchall()\n'
    )
    doc = tmp_path / "guide.md"
    doc.write_text("`GET /` reads `items.title`.\n\n`GET /` returns 200.")
    incomplete = build(root).documentation({"guide": doc.read_text()})
    assert incomplete.report()["guide"][0]["status"] == "review"
    app = root / "app.py"
    app.write_text(
        app.read_text()
        + 'SCHEMA="CREATE TABLE items(id INTEGER PRIMARY KEY, title TEXT);"\n'
    )
    args = ["graph", str(root), "--claims", str(doc)]
    assert main(args) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["counts"] == dict(supported=1, review=1, contradicted=0)
    evidence = tmp_path / "facts.json"
    evidence.write_text(json.dumps({"GET /": dict(status=200)}))
    assert main(args + ["--claim-evidence", str(evidence)]) == 0
    assert json.loads(capsys.readouterr().out)["ok"]
    assert main(["graph", "--claims", str(doc), "--trust-host", "boom.py:app"]) == 1
    assert "static" in capsys.readouterr().out
    assert build(root).documentation({}).pages == {}

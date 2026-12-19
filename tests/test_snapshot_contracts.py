"""A replacement can check validators using only a snapshot and pytest."""

import json
import pytest

from plume.contracts import contracts, pytest_source
from plume.cli import main


def spec(*fields, partial=False, action="server_action:save"):
    validation = {"transport": "form-data", "fields": list(fields), "partial": partial}
    return {
        "version": 1,
        "format": "plume.application",
        "behavior": {"actions": {action: {"validation": validation}}},
    }


def test_boundary_coverage():
    s = spec(
        dict(name="title", type="string", min=1, max=32),
        dict(name="kind", type="enum", choices=["A", "B"]),
        dict(name="other", type="string", optional=True),
    )
    plan = contracts(s)
    assert not plan["review"]
    by_case = {c["case"]: c for c in plan["cases"]}
    assert by_case["valid"]["accept"]
    assert not by_case["title min length 0"]["accept"]
    assert by_case["title max length 32"]["accept"]
    assert not by_case["title max length 33"]["accept"]
    assert by_case["kind option 1"]["form"]["kind"] == "B"
    assert not by_case["kind invalid choice"]["accept"]
    assert by_case["other omitted"]["accept"]
    assert not by_case["title omitted"]["accept"]
    assert all(isinstance(v, str) for c in plan["cases"] for v in c["form"].values())


def test_text_transport_and_unsupported_schema():
    s = spec(dict(type="number", name="id"))
    plan = contracts(s)
    assert plan["review"] and len(plan["cases"]) == 1
    assert plan["cases"][0]["form"] == {"id": "1"} and not plan["cases"][0]["accept"]
    partial = spec(dict(type="string", name="role"), partial=True)
    assert not contracts(partial)["cases"]
    with pytest.raises(ValueError):
        pytest_source(partial)
    assert not contracts(spec(dict(name="email", type="string", email=True, max=3)))[
        "cases"
    ]


def test_module_roundtrip_and_inert_data(tmp_path, capsys):
    marker = tmp_path / "ran"
    value = f"'); open({str(marker)!r},'w'); #"
    s = spec(dict(name="role", type="enum", choices=[value, "member"]), action=value)
    src = tmp_path / "snapshot.json"
    src.write_text(json.dumps(s))
    assert main(["contracts", str(src)]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert main(["contracts", str(src), "--pytest"]) == 0
    module = capsys.readouterr().out
    assert "import plume" not in module
    scope = {}
    exec(compile(module, "contract.py", "exec"), scope)
    assert scope["PLAN"] == plan and not marker.exists()
    with pytest.raises(AssertionError):
        scope["test_validation"](plan["cases"][0], lambda *_: False)


@pytest.mark.parametrize(
    "bad",
    [
        {"version": True},
        {"version": 2},
        {"behavior": None},
        {"format": "fake"},
        spec({"name": "x", "type": "string", "min": -1}),
        spec({"name": "x", "type": "string", "max": 1000000000}),
        spec({"name": "x", "type": "enum", "choices": []}),
        spec({"name": "x", "type": "string", "refinement": 1}),
        spec({"name": "x", "type": "string"}, {"name": "x", "type": "number"}),
    ],
)
def test_reject_unsafe_or_malformed_data(bad):
    with pytest.raises(ValueError):
        contracts(spec() | bad)


def test_cli_reports_malformed_snapshot(tmp_path, capsys):
    path = tmp_path / "bad.json"
    path.write_text("[]")
    assert main(["contracts", str(path), "--pytest"]) == 1
    assert not capsys.readouterr().out


@pytest.mark.parametrize(
    "target, flags",
    [("test_replacement.py", []), ("test_relationships.py", ["--cross-field"])],
)
def test_research_example_regenerates(target, flags, capsys):
    from pathlib import Path

    kit = Path(__file__).resolve().parents[1] / "docs" / "experiments" / "saas"
    assert main(["contracts", str(kit / "snapshot.json"), "--pytest", *flags]) == 0
    assert capsys.readouterr().out == (kit / target).read_text()

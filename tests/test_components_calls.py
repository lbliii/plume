"""Shared components, part two: a missing component is caught when the tree loads, and the values passed can be type-checked."""

from pathlib import Path

import pytest

from plume.cli import main
from plume.routes import RouteTree

from test_components import CARD, make, page

TYPED = '''@plume 1
title = "Meter"

@layout
{% def meter(label: str, value: int, ratio: float = 0.5, tags: list = [], note: str | None = none, raw = 1) %}<p>{{ label }}={{ value }}</p>{% end %}
'''


def tree_of(tmp_path: Path, body: str, data: str = "", **kw) -> RouteTree:
    for rel, text in {"_components/meter.plume": TYPED, "page.plume": page(body, data)}.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return RouteTree.load(tmp_path, **kw)


def found(tree: RouteTree, code: str):
    return [i for i in tree.issues if i.code == code]


# --- a missing component is caught at load, not at render ---------------------


def test_calling_a_component_that_does_not_exist_is_caught_at_load(tmp_path):
    tree = make(tmp_path, {"_components/card.plume": CARD, "page.plume": page('{{ cardd(title="x") }}')})
    hits = found(tree, "BNG-542")  # tree.issues, before check() renders anything
    assert hits and hits[0].severity == "error"
    assert "cardd" in hits[0].message and "card" in (hits[0].hint or "")
    assert hits[0].line == 5 and hits[0].file == "page.plume"


def test_calling_a_missing_component_without_any_components_folder(tmp_path):
    tree = make(tmp_path, {"page.plume": page('{{ card(title="x") }}')})
    hits = found(tree, "BNG-542")
    assert hits and "_components/card.plume" in (hits[0].hint or "")


def test_a_missing_component_inside_another_component_is_caught_in_that_file(tmp_path):
    panel = '@plume 1\ntitle = "P"\n\n@layout\n{% def panel(h: str) %}{{ nothere(h=h) }}{% end %}\n'
    tree = make(tmp_path, {"_components/panel.plume": panel, "page.plume": page('{{ panel(h="x") }}')})
    assert [i.file for i in found(tree, "BNG-542")] == ["_components/panel.plume"]


def test_the_chirp_check_hook_sees_the_same_issue(tmp_path):
    tree = make(tmp_path, {"_components/card.plume": CARD, "page.plume": page('{{ cardd(title="x") }}')})
    assert not tree.ok


# --- type checks -------------------------------------------------------------


def test_a_good_call_passes(tmp_path):
    tree = tree_of(tmp_path, '{{ meter(label="a", value=3, ratio=1, tags=[1], note=none) }}')
    assert [i for i in tree.check() if i.severity == "error"] == []
    assert "<p>a=3</p>" in tree.render("/")


def test_a_literal_of_the_wrong_type_is_an_error(tmp_path):
    tree = tree_of(tmp_path, '{{ meter(label=5, value=3) }}')
    hits = found(tree, "BNG-543")
    assert hits and hits[0].severity == "error" and "label" in hits[0].message and "int" in hits[0].message
    assert "_components/meter.plume" in (hits[0].hint or "")
    assert not tree.ok


def test_a_bool_is_not_an_int(tmp_path):
    assert found(tree_of(tmp_path, '{{ meter(label="a", value=true) }}'), "BNG-543")


def test_an_int_is_accepted_where_a_float_is_declared(tmp_path):
    assert not found(tree_of(tmp_path, '{{ meter(label="a", value=1, ratio=2) }}'), "BNG-543")


def test_a_float_is_not_an_int(tmp_path):
    assert found(tree_of(tmp_path, '{{ meter(label="a", value=1.5) }}'), "BNG-543")


def test_a_literal_list_must_go_to_a_list(tmp_path):
    assert found(tree_of(tmp_path, '{{ meter(label="a", value=1, tags="x") }}'), "BNG-543")


def test_positional_arguments_are_checked_too(tmp_path):
    assert found(tree_of(tmp_path, '{{ meter(7, 3) }}'), "BNG-543")


def test_a_declared_data_value_of_the_wrong_type_is_an_error(tmp_path):
    tree = tree_of(tmp_path, '{{ meter(label=n, value=3) }}', data='[n]\ntype = "int"\nvalue = 4')
    assert found(tree, "BNG-543")


def test_a_declared_data_value_of_the_right_type_passes(tmp_path):
    tree = tree_of(tmp_path, '{{ meter(label=s, value=n) }}', data='[s]\ntype = "str"\nvalue = "x"\n\n[n]\ntype = "int"\nvalue = 4')
    assert not found(tree, "BNG-543") and not found(tree, "BNG-544")


def test_none_into_a_required_param_is_an_error_and_into_an_optional_one_is_fine(tmp_path):
    assert found(tree_of(tmp_path, '{{ meter(label=none, value=1) }}'), "BNG-543")
    assert not found(tree_of(tmp_path / "b", '{{ meter(label="a", value=1, note=none) }}'), "BNG-543")


def test_optional_data_into_a_required_param_is_a_warning(tmp_path):
    tree = tree_of(tmp_path, '{{ meter(label=s, value=1) }}', data='[s]\ntype = "str?"\nvalue = "x"')
    hits = found(tree, "BNG-544")
    assert hits and hits[0].severity == "warning" and tree.ok


def test_a_param_without_an_annotation_is_not_checked(tmp_path):
    assert not found(tree_of(tmp_path, '{{ meter(label="a", value=1, raw="anything") }}'), "BNG-543")


def test_values_plume_cannot_see_are_not_checked(tmp_path):
    tree = tree_of(tmp_path, '{% for i in [1, 2] %}{{ meter(label=i, value=i) }}{% end %}')
    assert not found(tree, "BNG-543")  # a loop variable has no type Plume knows


def test_type_checks_can_be_a_warning(tmp_path):
    tree = tree_of(tmp_path, '{{ meter(label=5, value=3) }}', component_types="warn")
    hits = found(tree, "BNG-543")
    assert hits and hits[0].severity == "warning" and tree.ok


def test_type_checks_can_be_switched_off(tmp_path):
    tree = tree_of(tmp_path, '{{ meter(label=5, value=3) }}', component_types="off")
    assert not found(tree, "BNG-543") and not found(tree, "BNG-544")


def test_cli_component_types_flag(tmp_path, capsys):
    tree_of(tmp_path, '{{ meter(label=5, value=3) }}')
    assert main(["check", str(tmp_path)]) == 1
    assert "BNG-543" in capsys.readouterr().out
    assert main(["check", str(tmp_path), "--component-types", "off"]) == 0
    assert main(["check", str(tmp_path), "--component-types", "warn"]) == 0


def test_checked_calls_inside_a_component_file(tmp_path):
    outer = '@plume 1\ntitle = "O"\n\n@layout\n{% def outer(x: str) %}{{ meter(label=1, value=2) }}{% end %}\n'
    tree = make(tmp_path, {"_components/meter.plume": TYPED, "_components/outer.plume": outer, "page.plume": page('{{ outer(x="a") }}')})
    assert [i.file for i in found(tree, "BNG-543")] == ["_components/outer.plume"]


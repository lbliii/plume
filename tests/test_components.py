"""Shared components: .plume files in <app>/_components/, pulled into pages and layouts when Kida compiles them.

A component file is an ordinary Plume file whose layout holds {% def name(...) %} blocks. The file
stem is the component name (card.plume defines card). Pages and layouts just call it; Plume adds the
import itself. plume check compares each call with the declared parameters.
"""

from pathlib import Path

import pytest

from plume.cli import main
from plume.components import ComponentCatalog
from plume.routes import RouteTree

CARD = '''@plume 1
title = "Card"

@layout
{% def card(title: str, tone: str = "calm") %}<section class="card {{ tone }}"><h3>{{ title }}</h3>{% slot %}</section>{% end %}
'''


def page(body: str, data: str = "") -> str:
    d = f"\n@data\n{data}\n" if data else ""
    return f'@plume 1\ntitle = "T"\n{d}\n@layout\n<main>{body}</main>\n'


LAYOUT = '@plume 1\ntitle = "L"\n\n@layout\n<div class="chrome">{{ card(title="Chrome") }}{% block content %}{% end %}</div>\n'


def make(root: Path, files: dict[str, str]) -> RouteTree:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return RouteTree.load(root)


def errors(tree: RouteTree) -> dict[str, str]:
    return {i.code: i.message for i in tree.check() if i.severity == "error"}


def warnings(tree: RouteTree) -> dict[str, str]:
    return {i.code: i.message for i in tree.check() if i.severity == "warning"}


# --- the router ------------------------------------------------------------


def test_router_skips_components_folder(tmp_path):
    tree = make(tmp_path, {"_components/card.plume": CARD, "page.plume": page('{{ card(title="Hi") }}')})
    assert [r.pattern for r in tree.routes] == ["/"]
    assert errors(tree) == {}
    assert tree.issues == []  # no BNG-504 for the underscore folder, no BNG-506 for card.plume


def test_components_folder_only_counts_at_the_app_root(tmp_path):
    tree = make(tmp_path, {"_components/card.plume": CARD, "docs/_components/box.plume": CARD, "page.plume": page("<p>x</p>"), "docs/page.plume": page("<p>d</p>")})
    assert "BNG-530" in errors(tree)  # a nested _components folder is not skipped silently


def test_components_are_never_routes(tmp_path):
    tree = make(tmp_path, {"_components/card.plume": CARD, "page.plume": page("<p>x</p>")})
    with pytest.raises(Exception):
        tree.render("/_components/card")


# --- parsing a component file ---------------------------------------------


def test_component_file_parses_with_declared_params(tmp_path):
    (tmp_path / "_components").mkdir()
    (tmp_path / "_components" / "card.plume").write_text(CARD)
    cat = ComponentCatalog.load(tmp_path)
    assert cat.issues == []
    card = cat.components["card"]
    assert card.file == "_components/card.plume"
    assert [(p.name, p.required) for p in card.params] == [("title", True), ("tone", False)]


def test_component_file_must_define_its_own_name(tmp_path):
    other = CARD.replace("def card(", "def panel(")
    tree = make(tmp_path, {"_components/card.plume": other, "page.plume": page("<p>x</p>")})
    assert "BNG-532" in errors(tree)


def test_component_file_takes_params_not_data(tmp_path):
    withdata = CARD.replace("@layout", '@data\n[x]\ntype = "str"\nvalue = "a"\n\n@layout')
    tree = make(tmp_path, {"_components/card.plume": withdata, "page.plume": page("<p>x</p>")})
    assert "BNG-531" in errors(tree)


def test_component_name_must_be_snake_case(tmp_path):
    tree = make(tmp_path, {"_components/Big-Card.plume": CARD, "page.plume": page("<p>x</p>")})
    assert "BNG-533" in errors(tree)


def test_component_may_only_read_its_params(tmp_path):
    leaky = CARD.replace("{{ title }}", "{{ title }}{{ user }}")
    tree = make(tmp_path, {"_components/card.plume": leaky, "page.plume": page("<p>x</p>")})
    codes = errors(tree)
    assert "BNG-311" in codes and "user" in codes["BNG-311"]


# --- calling a component ---------------------------------------------------


def test_page_calls_a_component_and_html_renders(tmp_path):
    tree = make(tmp_path, {"_components/card.plume": CARD, "page.plume": page('{% call card(title="Hello", tone="warm") %}<p>body</p>{% end %}')})
    assert errors(tree) == {}
    html = tree.render("/")
    assert '<section class="card warm"><h3>Hello</h3><p>body</p></section>' in html


def test_layout_calls_a_component_and_pages_still_slot_in(tmp_path):
    tree = make(tmp_path, {"_components/card.plume": CARD, "_layout.plume": LAYOUT, "page.plume": page("<p>page</p>")})
    assert errors(tree) == {}
    html = tree.render("/")
    assert "<h3>Chrome</h3>" in html and "<p>page</p>" in html
    part = tree.render("/", from_slot=0)  # a partial swap renders the slot only
    assert "<p>page</p>" in part and "Chrome" not in part


def test_layout_blocks_render_with_components(tmp_path):
    layout = LAYOUT.replace("{% block content %}", '{% block nav %}{{ card(title="Nav") }}{% end %}{% block content %}')
    tree = make(tmp_path, {"_components/card.plume": CARD, "_layout.plume": layout, "page.plume": page("<p>p</p>")})
    assert errors(tree) == {}
    assert "<h3>Nav</h3>" in tree.render("/", from_slot=0)  # the nav block, re-rendered out of band


def test_components_can_be_called_from_nested_routes(tmp_path):
    tree = make(tmp_path, {"_components/card.plume": CARD, "a/b/page.plume": page('{{ card(title="Deep") }}')})
    assert errors(tree) == {}
    assert "<h3>Deep</h3>" in tree.render("/a/b")


def test_default_params_apply(tmp_path):
    tree = make(tmp_path, {"_components/card.plume": CARD, "page.plume": page('{{ card(title="x") }}')})
    assert 'class="card calm"' in tree.render("/")


def test_component_output_is_escaped(tmp_path):
    tree = make(tmp_path, {"_components/card.plume": CARD, "page.plume": page('{{ card(title=t) }}', data='[t]\ntype = "str"\nvalue = "<b>x</b>"')})
    assert "&lt;b&gt;x&lt;/b&gt;" in tree.render("/")


# --- call checking ---------------------------------------------------------


def test_missing_required_prop_is_an_error(tmp_path):
    tree = make(tmp_path, {"_components/card.plume": CARD, "page.plume": page("{{ card() }}")})
    issues = [i for i in tree.check() if i.code == "BNG-540"]
    assert issues and issues[0].severity == "error"
    assert "title" in issues[0].message and issues[0].file == "page.plume"
    assert issues[0].line == 5  # the file line of the call, not the layout line


def test_unknown_prop_is_a_warning(tmp_path):
    tree = make(tmp_path, {"_components/card.plume": CARD, "page.plume": page('{{ card(title="x", bogus=1) }}')})
    issues = [i for i in tree.issues if i.code == "BNG-541"]
    assert issues and issues[0].severity == "warning" and "bogus" in issues[0].message


def test_cli_check_fails_on_missing_prop_and_passes_when_fixed(tmp_path, capsys):
    make(tmp_path, {"_components/card.plume": CARD, "page.plume": page("{{ card() }}")})
    assert main(["check", str(tmp_path)]) == 1
    assert "BNG-540" in capsys.readouterr().out
    (tmp_path / "page.plume").write_text(page('{{ card(title="ok") }}'))
    assert main(["check", str(tmp_path)]) == 0


# --- nested components -----------------------------------------------------

PANEL = '''@plume 1
title = "Panel"

@layout
{% def panel(heading: str) %}<div class="panel">{{ card(title=heading) }}</div>{% end %}
'''


def test_a_component_can_call_another_component(tmp_path):
    tree = make(tmp_path, {"_components/card.plume": CARD, "_components/panel.plume": PANEL, "page.plume": page('{{ panel(heading="H") }}')})
    assert errors(tree) == {}
    assert '<div class="panel"><section class="card calm"><h3>H</h3></section></div>' in tree.render("/")


def test_nested_component_calls_are_checked_inside_the_component_file(tmp_path):
    bad = PANEL.replace("card(title=heading)", "card()")
    tree = make(tmp_path, {"_components/card.plume": CARD, "_components/panel.plume": bad, "page.plume": page('{{ panel(heading="H") }}')})
    issues = [i for i in tree.check() if i.code == "BNG-540"]
    assert issues and issues[0].file == "_components/panel.plume"


def test_components_that_call_each_other_in_a_circle_are_an_error(tmp_path):
    a = CARD.replace("{% slot %}", '{{ other(title="x") }}')
    b = CARD.replace("card", "other").replace("{% slot %}", '{{ card(title="y") }}')
    tree = make(tmp_path, {"_components/card.plume": a, "_components/other.plume": b, "page.plume": page('{{ card(title="x") }}')})
    assert "BNG-536" in errors(tree)


def test_a_component_may_call_itself(tmp_path):
    tree_c = '''@plume 1
title = "Tree"

@layout
{% def tree(depth: int) %}<ul><li>{{ depth }}{% if depth > 0 %}{{ tree(depth=depth - 1) }}{% end %}</li></ul>{% end %}
'''
    tree = make(tmp_path, {"_components/tree.plume": tree_c, "page.plume": page("{{ tree(depth=2) }}")})
    assert errors(tree) == {}
    assert tree.render("/").count("<ul>") == 3


# --- collisions ------------------------------------------------------------


def test_page_def_with_a_component_name_is_a_clear_error(tmp_path):
    tree = make(tmp_path, {"_components/card.plume": CARD, "page.plume": page('{% def card(t: str) %}<i>{{ t }}</i>{% end %}{{ card(t="x") }}')})
    codes = errors(tree)
    assert "BNG-535" in codes and "card" in codes["BNG-535"] and "_components/card.plume" in codes["BNG-535"]


def test_page_data_with_a_component_name_is_a_clear_error(tmp_path):
    tree = make(tmp_path, {"_components/card.plume": CARD, "page.plume": page("<p>{{ card }}</p>", data='[card]\ntype = "str"\nvalue = "x"')})
    assert "BNG-535" in errors(tree)


def test_two_components_defining_one_name_is_a_clear_error(tmp_path):
    dup = CARD + "{% def box(a: str) %}<i>{{ a }}</i>{% end %}\n"
    box = CARD.replace("card", "box")
    tree = make(tmp_path, {"_components/card.plume": dup, "_components/box.plume": box, "page.plume": page("<p>x</p>")})
    codes = errors(tree)
    assert "BNG-534" in codes and "box" in codes["BNG-534"]


def test_component_name_may_not_shadow_a_kida_global(tmp_path):
    tree = make(tmp_path, {"_components/range.plume": CARD.replace("card", "range"), "page.plume": page("<p>x</p>")})
    assert "BNG-537" in errors(tree)


# --- the plain old tree still works ---------------------------------------


def test_trees_without_components_are_unchanged(tmp_path):
    tree = make(tmp_path, {"page.plume": page("<p>x</p>")})
    assert errors(tree) == {} and "<p>x</p>" in tree.render("/")


def test_a_name_that_is_not_a_component_is_untouched(tmp_path):
    tree = make(tmp_path, {"_components/card.plume": CARD, "page.plume": page('{% def badge(t: str) %}<i>{{ t }}</i>{% end %}{{ badge(t="x") }}')})
    assert errors(tree) == {} and "<i>x</i>" in tree.render("/")


"""Authoring regressions that must fail before a page ships."""

import pytest

from conftest import doc
from plume import Page, PlumeError, analyze
from plume.routes import RouteTree

ROWS = '[types.Item]\nprice = "int"\n[items]\ntype = "list[Item]"\nvalue = []'


@pytest.mark.parametrize("expr", ["items[0].prcie", "row.prcie", "row['prcie']"])
def test_typo_in_empty_list_points_to_expression(expr):
    source = doc(data=ROWS, layout="{% for row in items %}\n{{ " + expr + " }}\n{% end %}")
    (problem,) = analyze(source).report.errors
    assert problem.code == "BNG-312" and "price" in problem.hint
    assert problem.line == source.splitlines().index("{{ " + expr + " }}") + 1


def test_shadowing_does_not_confuse_nested_loop_and_outer_record():
    source = doc(
        data=ROWS,
        layout="""
{% for row in items %}
    {% for row in other %}{{ row.title }}{% end %}
    {{ row.price }}
{% end %}""".strip(),
    )
    source = source.replace(
        "@data", '@data\n[types.Post]\ntitle = "str"\n[other]\ntype = "list[Post]"\nvalue = []'
    )
    assert analyze(source).report.ok


def test_document_and_fragment_map_errors_back_to_file(tmp_path):
    path = tmp_path / "page.plume"
    text = doc(
        data='[n]\ntype="int"\ninput=true\ndefault=0', layout="{% block total %}\n{{ 10 / n }}\n{% end %}"
    )
    path.write_text(text)
    page = Page.load(path)
    for render in (page.render, page.render_document, lambda: page.render_block("total")):
        with pytest.raises(PlumeError) as exc:
            render()
        assert exc.value.path == str(path)
        assert exc.value.report.errors[0].line == text.splitlines().index("{{ 10 / n }}") + 1
    (issue,) = RouteTree.load(tmp_path).check()
    assert issue.code == "BNG-522" and issue.file == "page.plume"
    assert issue.line == exc.value.report.errors[0].line
    assert "5" in page.render({"n": 2})


def test_shared_calls_are_checked_even_when_definition_sorts_later(tmp_path):
    components = tmp_path / "_components"
    components.mkdir()
    (components / "panel.plume").write_text(doc(layout="{% def panel() %}{{ score('x') }}{% end %}"))
    (components / "score.plume").write_text(doc(layout="{% def score(n: int) %}{{ n }}{% end %}"))
    (tmp_path / "page.plume").write_text(doc(layout="{{ panel() }}"))
    issues = RouteTree.load(tmp_path).issues
    assert any(i.code == "BNG-543" and i.file == "_components/panel.plume" for i in issues)


def test_normal_link_and_serialized_script_round_trip():
    data = '[value]\ntype = "str"\ninput = true'
    page = Page.from_string(
        doc(
            data=data,
            layout="""<a href="{{ value }}">go</a>
<script>const url = {{ value | tojson }};</script>""",
        )
    )
    assert 'href="/posts?q=x&amp;b=y"' in page.render({"value": "/posts?q=x&b=y"})
    (issue,) = analyze(
        doc(data=data, layout="""<script>const url = "{{ value | tojson }}";</script>""")
    ).report.errors
    assert issue.code == "BNG-316"

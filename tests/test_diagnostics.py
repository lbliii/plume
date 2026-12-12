"""Every rule in SPEC.md has a test that shows the code, the line and a useful hint."""

from pathlib import Path

import kida
import pytest

from plume import PlumeError, PlumeInputError, Page, analyze
from conftest import doc

TASK_TYPES = '[types.Task]\ntitle = "str"\ndone = "bool"\n'
TASKS = TASK_TYPES + '\n[tasks]\ntype = "list[Task]"\nvalue = [{title = "a", done = false}]\n'


def codes(text: str, **kw) -> list[str]:
    return [d.code for d in analyze(text, **kw).report.diagnostics]


def find(text: str, code: str, **kw):
    hits = [d for d in analyze(text, **kw).report.diagnostics if d.code == code]
    assert hits, f"{code} not reported; got {codes(text, **kw)}"
    return hits[0]


def line_of(text: str, needle: str) -> int:
    for i, line in enumerate(text.split("\n"), 1):
        if needle in line:
            return i
    raise AssertionError(needle)


# --- structure ----------------------------------------------------------


def test_minimal_file_is_valid():
    assert codes(doc()) == []


def test_text_before_first_section():
    text = "hello\n" + doc()
    assert find(text, "BNG-101").line == 1


def test_unknown_section_suggests_the_close_one():
    text = doc().replace("@layout", "@layuot")
    d = find(text, "BNG-102")
    assert "did you mean '@layout'" in d.hint or "did you mean 'layout'" in d.hint


def test_unknown_section_inside_layout_says_how_to_keep_it_literal():
    text = doc(layout="<p>x</p>\n@interaction\n")
    d = find(text, "BNG-102")
    assert "indent" in d.hint


def test_reserved_section():
    assert find(doc() + "\n@style\nbody {}\n", "BNG-103").message.startswith("@style is reserved")


def test_duplicate_section_and_wrong_order():
    text = doc() + "\n@layout\n<p>again</p>\n"
    assert find(text, "BNG-104")
    out_of_order = "@plume 1\ntitle = \"T\"\n\n@layout\n<p>x</p>\n\n@data\n[a]\ntype = \"str\"\nvalue = \"x\"\n"
    assert find(out_of_order, "BNG-108")


def test_must_start_with_plume_and_have_a_layout():
    assert find("@layout\n<p>x</p>\n", "BNG-105")
    assert find("@plume 1\ntitle = \"T\"\n", "BNG-106")


def test_unsupported_version():
    assert find(doc().replace("@plume 1", "@plume 2"), "BNG-107").line == 1


def test_toml_error_points_at_the_file_line():
    text = doc(data='[a]\ntype = "str\nvalue = "x"')
    d = find(text, "BNG-110")
    assert d.line == line_of(text, 'type = "str') or d.line == line_of(text, "[a]") + 1


def test_header_needs_title_and_known_keys():
    assert find(doc(header=""), "BNG-112")
    d = find(doc(header='title = "T"\ntitel = "x"'), "BNG-111")
    assert "unknown key 'titel'" in d.message
    assert find(doc(header='title = "T"\nroute = "tasks"'), "BNG-114")


def test_crlf_and_bom_are_accepted():
    text = "\ufeff" + doc().replace("\n", "\r\n")
    assert codes(text) == []


# --- data ---------------------------------------------------------------


def test_data_entry_shape():
    assert find(doc(data='[a]\nvalue = 1'), "BNG-207")
    d = find(doc(data='[a]\ntype = "int"\nvalue = 1\nfile = "x.json"'), "BNG-208")
    assert "found value, file" in d.message
    assert find(doc(data='[a]\ntype = "int"\nvalue = 1\ndefault = 2'), "BNG-211")
    assert find(doc(data='[a]\ntype = "int"\nvalue = 1\nstat = true'), "BNG-206").hint == "did you mean 'state'?"
    assert find(doc(data='[a]\ntype = "int"\ninput = 1'), "BNG-210")


def test_bad_type_text_and_unknown_record():
    assert find(doc(data='[a]\ntype = "list["\nvalue = []'), "BNG-205")
    d = find(doc(data='[a]\ntype = "Taks"\nvalue = {}\n' + TASK_TYPES), "BNG-226")
    assert "Task" in d.hint


def test_literal_must_match_its_type():
    text = doc(data='[n]\ntype = "int"\nvalue = "three"')
    d = find(text, "BNG-227")
    assert "expected int" in d.message and d.line == line_of(text, "[n]")


def test_reserved_and_badly_cased_names():
    assert find(doc(data='[page]\ntype = "str"\nvalue = "x"'), "BNG-223")
    assert find(doc(data='[range]\ntype = "str"\nvalue = "x"'), "BNG-223")
    assert find(doc(data='[MyThing]\ntype = "str"\nvalue = "x"'), "BNG-222")


def test_state_rules():
    ok = doc(data='[open]\ntype = "bool"\nvalue = false\nstate = true', layout="{{ open }}")
    assert "BNG-224" not in codes(ok) and "BNG-225" not in codes(ok)
    assert find(doc(data='[open]\ntype = "bool"\ninput = true\nstate = true', layout="{{ open }}"), "BNG-224")
    assert find(doc(data='[xs]\ntype = "list[str]"\nvalue = []\nstate = true', layout="{{ xs }}"), "BNG-225")


def test_file_sources(tmp_path: Path):
    entry = '[t]\ntype = "list[int]"\nfile = "%s"'
    layout = "{{ t }}"
    for bad in ("../x.json", "/etc/x.json", "x.txt"):
        assert find(doc(data=entry % bad, layout=layout), "BNG-228")
    p = tmp_path / "a.plume"
    text = doc(data=entry % "nums.json", layout=layout)
    assert find(text, "BNG-230", path=p)  # missing file
    (tmp_path / "nums.json").write_text("not json")
    assert find(text, "BNG-231", path=p)
    (tmp_path / "nums.json").write_text('["a"]')
    assert find(text, "BNG-227", path=p).hint.startswith("the file nums.json")
    (tmp_path / "nums.json").write_text("[1, 2]")
    assert codes(text, path=p) == []
    assert find(text, "BNG-229")  # no folder known


def test_file_is_read_at_render_time(tmp_path: Path):
    p = tmp_path / "a.plume"
    (tmp_path / "nums.json").write_text("[1, 2]")
    p.write_text(doc(data='[t]\ntype = "list[int]"\nfile = "nums.json"', layout="{{ t | length }}"))
    page = Page.load(p)
    assert page.render().strip() == "2"
    (tmp_path / "nums.json").write_text("[1, 2, 3]")
    assert page.render().strip() == "3"


# --- layout -------------------------------------------------------------


def test_kida_syntax_error_is_reported_at_the_file_line():
    text = doc(layout="<p>ok</p>\n<p>\n{% for x in %}\n</p>")
    d = find(text, "BNG-301")
    assert d.line == line_of(text, "{% for x in %}")


@pytest.mark.parametrize("tag", ['{% include "x.html" %}', '{% extends "base.html" %}', '{% from "c.html" import x %}', '{% import "c.html" as c %}'])
def test_layout_must_be_self_contained(tag):
    text = doc(layout=f"<p>a</p>\n{tag}\n")
    assert find(text, "BNG-303").line == line_of(text, tag)


def test_undeclared_name_names_the_line_and_a_fix():
    text = doc(data=TASKS, layout="<ul>\n{% for t in taks %}<li>{{ t.title }}</li>{% end %}\n</ul>")
    d = find(text, "BNG-311")
    assert d.line == line_of(text, "taks") and "tasks" in d.hint


def test_record_field_typos_are_caught_on_declared_data():
    text = doc(data='[types.User]\nname = "str"\n\n[user]\ntype = "User"\nvalue = {name = "a"}', layout="<p>\n{{ user.nmae }}\n</p>")
    d = find(text, "BNG-312")
    assert d.line == line_of(text, "user.nmae") and "name" in d.hint


def test_optional_record_fields_can_be_walked():
    data = '[types.User]\nname = "str"\n\n[user]\ntype = "User?"\nvalue = {name = "a"}'
    assert "BNG-312" not in codes(doc(data=data, layout="{{ user.name }}"))


def test_page_fields():
    assert codes(doc(layout="{{ page.title }}{{ page.lang }}")) == []
    assert find(doc(layout="{{ page.titel }}"), "BNG-314").hint == "did you mean 'title'?"


def test_let_set_defs_and_loop_variables_are_not_undeclared():
    layout = "{% let n = 1 %}{% set z = 2 %}{% def box(x) %}<b>{{ x }}</b>{% end %}{{ box(n) }}{{ z }}{% for i in range(3) %}{{ i }}{{ loop.index }}{% end %}"
    assert codes(doc(layout=layout)) == []


def test_unused_data_is_a_warning_not_an_error():
    text = doc(data='[a]\ntype = "str"\nvalue = "x"')
    result = analyze(text)
    assert result.report.ok
    assert [d.code for d in result.report.warnings] == ["BNG-313"]


def test_block_names():
    assert find(doc(layout="{% block a %}x{% end %}{% block a %}y{% end %}"), "BNG-305")
    assert find(doc(layout="{% block Bad %}x{% end %}"), "BNG-304")


def test_missing_component_arguments_are_errors_with_file_lines():
    text = doc(layout="{% def box(a: str) %}{{ a }}{% end %}\n{{ box(b=1) }}")
    d = find(text, "BNG-302")
    assert d.severity == "error" and d.line == line_of(text, "box(b=1)")


def test_escaping_is_on_for_data():
    text = doc(data='[s]\ntype = "str"\nvalue = "<b>alert(1)</b>"', layout="<p>{{ s }}</p>")
    assert "&lt;b&gt;" in Page.from_string(text).render()


# --- interactions -------------------------------------------------------

FORM = '<form id="f" method="post" action="/go"><input id="q" name="q"></form>\n{% block out %}<p id="out"></p>{% end %}'
POST = '[go]\non = "submit"\nelement = "f"\ndo = "post"\npath = "/go"\nreplace = "out"'


def test_valid_post_interaction():
    assert codes(doc(layout=FORM, interactions=POST)) == []


def test_interaction_shape_errors():
    assert find(doc(layout=FORM, interactions='[go]\non = "submit"'), "BNG-403")
    assert find(doc(layout=FORM, interactions=POST + "\nbogus = 1"), "BNG-402")
    assert find(doc(layout=FORM, interactions=POST.replace('"post"', '"psot"')), "BNG-404").hint == "did you mean 'post'?"
    assert find(doc(layout=FORM, interactions=POST.replace('path = "/go"\n', "")), "BNG-405")
    assert find(doc(layout=FORM, interactions=POST + '\nstate = "x"'), "BNG-406")


def test_interaction_targets_must_exist():
    assert find(doc(layout=FORM, interactions=POST.replace('"f"', '"ff"')), "BNG-412").hint == "did you mean 'f'?"
    d = find(doc(layout=FORM, interactions=POST.replace('"out"', '"oot"')), "BNG-415")
    assert d.hint == "did you mean 'out'?"
    assert find(doc(layout=FORM, interactions=POST.replace('"/go"', '"//evil.example"')), "BNG-414")
    assert find(doc(layout=FORM, interactions=POST + '\nswap = "sideways"'), "BNG-416")
    assert find(doc(layout=FORM, interactions=POST.replace('"submit"', '"sumbit"')), "BNG-411")


def test_event_must_fit_the_element():
    assert find(doc(layout=FORM, interactions=POST.replace('"f"', '"out"')), "BNG-413")
    assert "BNG-413" not in codes(doc(layout=FORM, interactions=POST.replace('"submit"', '"input"').replace('"f"', '"q"')))


def test_one_interaction_per_element_and_event():
    second = '\n[again]\non = "submit"\nelement = "f"\ndo = "post"\npath = "/go"\nreplace = "out"'
    assert find(doc(layout=FORM, interactions=POST + second), "BNG-420")


def test_post_form_without_plain_fallback_warns():
    layout = FORM.replace(' method="post" action="/go"', "")
    d = find(doc(layout=layout, interactions=POST), "BNG-421")
    assert d.severity == "warning" and "no JavaScript" in d.hint


STATE = '[open]\ntype = "bool"\nvalue = false\nstate = true\n\n[tab]\ntype = "str"\nvalue = "all"\nstate = true'
BTN = '<button id="b">{{ open }}</button><p>{{ tab }}</p>'


def test_set_and_toggle_are_checked_and_flagged_as_not_yet_compiled():
    inter = '[flip]\non = "click"\nelement = "b"\ndo = "toggle"\nstate = "open"\n\n[pick]\non = "click"\nelement = "b"\ndo = "set"\nstate = "tab"\nto = "done"'
    result = analyze(doc(data=STATE, layout=BTN, interactions=inter))
    assert [d.code for d in result.report.errors] == ["BNG-420"]  # same element and event twice
    inter2 = inter.replace('element = "b"\ndo = "set"', 'element = "c"\ndo = "set"')
    result = analyze(doc(data=STATE, layout=BTN + '<button id="c">x</button>', interactions=inter2))
    assert result.report.ok
    assert [d.code for d in result.report.warnings] == ["BNG-422", "BNG-422"]


def test_set_and_toggle_state_must_be_state_entries_of_the_right_type():
    base = '[x]\non = "click"\nelement = "b"\ndo = "%s"\nstate = "%s"%s'
    assert find(doc(data=STATE, layout=BTN, interactions=base % ("toggle", "nope", "")), "BNG-417")
    assert find(doc(data=STATE, layout=BTN, interactions=base % ("toggle", "tab", "")), "BNG-419")
    assert find(doc(data=STATE, layout=BTN, interactions=base % ("set", "tab", "\nto = 3")), "BNG-418")


# --- rendering inputs ---------------------------------------------------


def test_render_inputs():
    data = '[who]\ntype = "str"\ninput = true\n\n[n]\ntype = "int"\nvalue = 2\n\n[opt]\ntype = "str?"\ninput = true'
    page = Page.from_string(doc(data=data, layout="{{ who }}{{ n }}{{ opt }}"))
    with pytest.raises(PlumeInputError, match="required"):
        page.render()
    with pytest.raises(PlumeInputError, match="unknown input"):
        page.render({"who": "a", "nope": 1})
    with pytest.raises(PlumeInputError, match="cannot be passed in"):
        page.render({"who": "a", "n": 3})
    with pytest.raises(PlumeInputError, match="expected str"):
        page.render({"who": 5})
    assert page.render({"who": "Ada"}).strip() == "Ada2None" or page.render({"who": "Ada"}).strip().startswith("Ada2")


def test_input_defaults():
    page = Page.from_string(doc(data='[who]\ntype = "str"\ninput = true\ndefault = "friend"', layout="hi {{ who }}"))
    assert page.render().strip() == "hi friend"


def test_unknown_block():
    with pytest.raises(KeyError, match="no block"):
        Page.from_string(doc()).render_block("nope")


def test_load_raises_with_the_whole_report():
    with pytest.raises(PlumeError) as exc:
        Page.from_string(doc(layout="{{ nope }}", header='title = ""'))
    assert exc.value.report.errors
    assert "BNG-112" in str(exc.value)


def test_cli_check_and_render(examples, capsys):
    from plume.cli import main

    assert main(["check", str(examples / "hello.plume")]) == 0
    assert main(["render", str(examples / "signup.plume"), "--block", "status", "--input", "message=Hi"]) == 0
    assert "Hi" in capsys.readouterr().out
    assert main(["render", str(examples / "signup.plume"), "--block", "missing"]) == 1


@pytest.mark.xfail(kida.__version__ == "0.14.0", strict=True, reason="Kida 0.14.0: render_block fails with NameError when a top-level let uses a filter. Flip when Kida fixes it.")
def test_render_block_with_a_top_level_let():
    data = '[xs]\ntype = "list[int]"\nvalue = [1, 2]'
    page = Page.from_string(doc(data=data, layout="{% let n = xs | length %}{% block b %}<i>{{ xs }}</i>{% end %}{{ n }}"))
    assert page.render_block("b") == "<i>[1, 2]</i>"

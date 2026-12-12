"""Fuzz the error-handling and state-reset gaps found by the Plume stress pages.

Each test is one limit from the stress write-up (limits/stress-component-state,
examples/limits/FINDINGS.md), turned into a property:

* bad data that only fails at render
* errors that point at the wrong line or carry raw terminal color codes
* missing component arguments and loop-field typos that render silently
* a top-level let in a layout, served through a route tree
* escaping inside script and URL contexts
* CSS at-rules at column zero

Tests that describe behavior Plume has today are plain tests: they guard it.
Tests that describe behavior Plume should have are strict xfails: when the gap is
closed they report XPASS, and the marker is removed in the same change.

Runs under the shared Hypothesis profile in conftest.py: fixed seed in CI,
PLUME_FUZZ=random for a fresh seed and a larger budget.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from conftest import doc
from plume import Page, PlumeError, PlumeInputError, analyze
from plume.diagnostics import PlumeNotFound
from plume.routes import RouteTree

ESC = "\x1b"
_GAP = (AssertionError, pytest.fail.Exception)  # an xfail must fail by its assertion, not by a broken test


def finding(reason: str):
    """Strict xfail for behavior Plume should have: XPASS means the gap closed, so remove the marker."""
    return pytest.mark.xfail(strict=True, raises=_GAP, reason="finding: " + reason)

RECORD = '[types.T]\ntitle = "str"\n\n[tasks]\ntype = "list[T]"\nvalue = [{title = "a"}]\n'


def file_line(text: str, needle: str) -> int:
    """1-based line of the first line containing needle."""
    for n, line in enumerate(text.split("\n"), 1):
        if needle in line:
            return n
    raise AssertionError(f"{needle!r} not in text")


def _padded_layout(before: int, marker: str, after: int) -> str:
    return "<main>\n" + "".join(f"<p>filler {i}</p>\n" for i in range(before)) + marker + "\n" + "".join(f"<p>tail {i}</p>\n" for i in range(after)) + "{% for t in tasks %}{{ t.title }}{% end %}</main>"


def _extra_data(n: int) -> str:
    """n extra literal entries, so the layout starts at a different file line each time."""
    return "".join(f'\n[extra{i}]\ntype = "int"\nvalue = {i}\n' for i in range(n))


_BADGE = "{% def badge(n: int, label: str) %}<b>{{ n }}:{{ label }}</b>{% end %}\n"

# -- locations -----------------------------------------------------------------


@given(before=st.integers(0, 6), after=st.integers(0, 3), extra=st.integers(0, 4), blank=st.integers(0, 3))
def test_load_time_errors_point_at_the_file_line(before, after, extra, blank) -> None:
    """An undeclared name, a syntax error and a bad component call are reported on the line they are written on."""
    cases = [
        ("{{ nopexyz }}", "BNG-311", "nopexyz"),
        ("{{ 1 + }}", "BNG-301", "{{ 1 + }}"),
    ]
    for marker, code, needle in cases:
        text = doc(data=RECORD + _extra_data(extra), header='title = "T"' + "\n" * blank, layout=_padded_layout(before, f"<p>{marker}</p>", after))
        hits = [d for d in analyze(text).report.diagnostics if d.code == code]
        assert hits, (code, [d.code for d in analyze(text).report.diagnostics])
        assert hits[0].line == file_line(text, needle), (code, hits[0].line, file_line(text, needle))
    text = doc(data=RECORD + _extra_data(extra), layout=_BADGE + _padded_layout(before, "<p>{{ badge(3) }}</p>", after))
    hits = [d for d in analyze(text).report.diagnostics if d.code == "BNG-302"]
    assert hits and hits[0].line == file_line(text, "badge(3)")


def _render_error_names_the_file_line(before: int, extra: int) -> None:
    text = doc(data=RECORD + _extra_data(extra), layout=_BADGE + _padded_layout(before, "<p>{{ badge(3) }}</p>", 0))
    page = Page.from_string(text)
    with pytest.raises(Exception) as info:  # noqa: PT011
        page.render()
    line = file_line(text, "badge(3)")
    plain = re.sub(r"\x1b\[[0-9;]*m", "", str(info.value))
    assert f"page.html:{line}" in plain or f".plume:{line}" in plain, f"file line {line} not named in:\n{plain}"


@finding("a render-time error shows the layout's own line number (page.html:3), not the line in the .plume file")
@given(before=st.integers(0, 4), extra=st.integers(0, 3))
def test_render_time_error_line_is_the_file_line_not_the_layout_line(before, extra) -> None:
    _render_error_names_the_file_line(before, extra)


# -- raw color codes ------------------------------------------------------------


@pytest.fixture
def colored_output(monkeypatch):
    # Kida 0.14 caches the rendered-output color flag at import. Exercise the
    # colored case on headless runners too, without depending on the login shell.
    from kida.environment import terminal

    monkeypatch.setattr(terminal, "_USE_COLORS", True)


@pytest.mark.usefixtures("colored_output")
@finding("render-time Kida errors carry raw terminal color codes into Plume's messages")
@given(before=st.integers(0, 3))
def test_render_time_errors_have_no_terminal_color_codes(before) -> None:
    page = Page.from_string(doc(data=RECORD, layout=_BADGE + _padded_layout(before, "<p>{{ badge(3) }}</p>", 0)))
    with pytest.raises(Exception) as info:  # noqa: PT011
        page.render()
    assert ESC not in str(info.value)


@pytest.mark.usefixtures("colored_output")
def test_route_check_messages_have_no_terminal_color_codes(tmp_path) -> None:
    (tmp_path / "page.plume").write_text(doc(data=RECORD, layout=_BADGE + "<main>{{ badge(3) }}{% for t in tasks %}{{ t.title }}{% end %}</main>"))
    messages = [i.format() for i in RouteTree.load(tmp_path).check()]
    assert any("BNG-522" in m for m in messages), messages
    assert not [m for m in messages if ESC in m]


@given(st.data())
def test_load_time_diagnostics_have_no_terminal_color_codes(data) -> None:
    """Whatever breaks at load, the report is plain text."""
    marker = data.draw(st.sampled_from(["{{ 1 + }}", "{{ nope }}", "{% for %}", "{{ x | nofilter }}", "{% end %}", "{{ 'open }}", "{% def f(a:) %}{% end %}"]))
    result = analyze(doc(data=RECORD, layout=_padded_layout(data.draw(st.integers(0, 3)), marker, 0)))
    for d in result.report.diagnostics:
        assert ESC not in d.message and ESC not in (d.hint or ""), d


# -- missing arguments and loop-field typos ------------------------------------


@given(given_args=st.integers(0, 1))
def test_a_call_missing_arguments_is_never_silent(given_args) -> None:
    """Load time says so (BNG-302) and render raises; neither stays quiet."""
    call = "badge(" + ", ".join(["3", "'x'"][:given_args]) + ")"
    text = doc(data=RECORD, layout=_BADGE + "<main>{{ " + call + " }}{% for t in tasks %}{{ t.title }}{% end %}</main>")
    assert [d for d in analyze(text).report.diagnostics if d.code == "BNG-302" and "missing required" in d.message]
    with pytest.raises(Exception, match="missing"):
        Page.from_string(text).render()


@finding("a call with a missing required argument is only a warning, so plume check passes")
@given(given_args=st.integers(0, 1))
def test_a_call_missing_arguments_fails_the_check(given_args) -> None:
    call = "badge(" + ", ".join(["3", "'x'"][:given_args]) + ")"
    text = doc(data=RECORD, layout=_BADGE + "<main>{{ " + call + " }}{% for t in tasks %}{{ t.title }}{% end %}</main>")
    assert not analyze(text).report.ok


@finding("component argument types are not checked; badge('x', 3) renders 'x:3'")
@given(st.sampled_from(["badge('x', 3)", "badge('x', 'y')", "badge(None, 'y')"]))
def test_a_wrongly_typed_argument_fails_the_check(call) -> None:
    text = doc(data=RECORD, layout=_BADGE + "<main>{{ " + call + " }}{% for t in tasks %}{{ t.title }}{% end %}</main>")
    assert not analyze(text).report.ok


_FIELD = st.from_regex(r"[a-z]{3,7}", fullmatch=True)
_TYPO_SHAPES = [
    "{% for t in tasks %}{{ t.@ }}{% end %}",
    "{{ tasks[0].@ }}",
    "{% for t in tasks %}{% if t.@ %}y{% end %}{% end %}",
    "{% for i in range(2) %}{{ tasks[i].@ }}{% end %}",
]


@finding("a misspelled field read through a loop variable or a subscript renders empty (Kida sandbox)")
@given(shape=st.sampled_from(_TYPO_SHAPES), typo=_FIELD)
def test_a_misspelled_record_field_fails_check_or_render(shape, typo) -> None:
    if typo == "title":
        typo = "titlx"
    text = doc(data=RECORD.replace("value = [{title = \"a\"}]", 'value = [{title = "a"}, {title = "b"}]'), layout="<main>" + shape.replace("@", typo) + "</main>")
    result = analyze(text)
    if not result.report.ok:
        return
    with pytest.raises(Exception, match=typo):
        Page.from_string(text).render()


@given(shape=st.sampled_from(_TYPO_SHAPES), data=st.data())
def test_a_correct_field_through_the_same_shapes_renders(shape, data) -> None:
    """The control for the xfail above: the shapes themselves are valid."""
    text = doc(data=RECORD.replace("value = [{title = \"a\"}]", 'value = [{title = "a"}, {title = "b"}]'), layout="<main>" + shape.replace("@", "title") + "</main>")
    assert analyze(text).report.ok
    assert "a" in Page.from_string(text).render()


# -- bad data that fails only at render ----------------------------------------

_JSON_OK = {"list[str]": st.lists(st.text("abc", max_size=3), max_size=3), "int": st.integers(-5, 5), "str": st.text("abc", max_size=3)}
_JSON_ANY = st.recursive(
    st.one_of(st.none(), st.booleans(), st.integers(-3, 3), st.text("ab", max_size=2)),
    lambda s: st.one_of(st.lists(s, max_size=3), st.dictionaries(st.text("ab", min_size=1, max_size=2), s, max_size=2)),
    max_leaves=6,
)


def _data_page(tmp: Path, type_: str, value: object) -> tuple[Page, Path]:
    f = tmp / "d.json"
    f.write_text(json.dumps(value))
    p = tmp / "p.plume"
    p.write_text(doc(data=f'[d]\ntype = "{type_}"\nfile = "d.json"\n', layout="<main>{{ d }}</main>"))
    return Page.load(p), f


def _fits(type_: str, value: object) -> bool:
    return {
        "list[str]": isinstance(value, list) and all(isinstance(v, str) for v in value),
        "int": isinstance(value, int) and not isinstance(value, bool),
        "str": isinstance(value, str),
    }[type_]


@given(type_=st.sampled_from(sorted(_JSON_OK)), value=_JSON_ANY)
def test_a_data_file_of_the_wrong_shape_is_an_error_at_load_or_a_named_input_error_at_render(tmp_path_factory, type_, value) -> None:
    """Valid JSON of the wrong type: BNG-227 at load; if the file changes after load, PlumeInputError naming the entry."""
    tmp = tmp_path_factory.mktemp("bd")
    good = {"list[str]": ["a"], "int": 1, "str": "a"}[type_]
    page, f = _data_page(tmp, type_, good)
    f.write_text(json.dumps(value))  # the edit after load
    if _fits(type_, value):
        assert page.render()
    else:
        with pytest.raises(PlumeInputError, match=r"\bd\b"):
            page.render()
        a = analyze((tmp / "p.plume").read_text(), tmp / "p.plume")
        assert not a.report.ok and any(d.code in {"BNG-227", "BNG-228", "BNG-229"} for d in a.report.diagnostics), [d.code for d in a.report.diagnostics]


@settings(report_multiple_bugs=False)
@given(junk=st.sampled_from(["{not json", "", "[1, 2", "nul", "{'a': 1}", "\x00"]))
def test_invalid_json_after_load_is_a_plume_error(tmp_path_factory, junk) -> None:
    tmp = tmp_path_factory.mktemp("bj")
    page, f = _data_page(tmp, "str", "a")
    f.write_text(junk)
    with pytest.raises(PlumeInputError, match=r"d\.json at line \d+, column \d+"):
        page.render()


def test_deleted_data_file_reports_the_relative_path_and_recovers(tmp_path) -> None:
    page, data = _data_page(tmp_path, "str", "start")
    data.unlink()
    with pytest.raises(PlumeInputError, match=r"d\.json") as error:
        page.render()
    assert str(tmp_path) not in str(error.value)
    data.write_text(json.dumps("fixed"))
    assert "fixed" in page.render()


@given(junk=st.sampled_from(["{not json", "", "[1, 2", "nul", "{'a': 1}", "\x00", '{"a": 1}']), type_=st.sampled_from(sorted(_JSON_OK)))
def test_invalid_json_at_load_is_reported_not_raised(tmp_path_factory, junk, type_) -> None:
    tmp = tmp_path_factory.mktemp("bl")
    f = tmp / "d.json"
    f.write_text(junk)
    text = doc(data=f'[d]\ntype = "{type_}"\nfile = "d.json"\n', layout="<main>{{ d }}</main>")
    result = analyze(text, tmp / "p.plume")  # must not raise
    assert not result.report.ok or _fits(type_, json.loads(junk))
    for d in result.report.diagnostics:
        assert d.code.startswith("BNG-") and d.message


@given(st.sampled_from(["list[str]", "int"]))
def test_bad_data_error_names_the_file(tmp_path_factory, type_) -> None:
    tmp = tmp_path_factory.mktemp("bn")
    page, f = _data_page(tmp, type_, {"list[str]": ["a"], "int": 1}[type_])
    f.write_text(json.dumps({"wrong": "shape"}))
    with pytest.raises(PlumeInputError, match=r"d\.json"):
        page.render()


# -- top-level let in a layout -------------------------------------------------


def _let_fixed() -> bool:
    """True once the installed Kida serves a layout with a top-level let through render_with_blocks."""
    from plume import layout as layout_mod

    env = layout_mod.make_environment()
    t = env.from_string("{% let n = xs | length %}{% block b %}{{ n }}{% end %}", name="probe.html")
    try:
        t.render_block("b", xs=[1, 2])
        t.render_with_blocks({"b": "X"}, xs=[1, 2])
    except Exception:  # noqa: BLE001
        return False
    return True


LET_FIXED = _let_fixed()
_LET_UPSTREAM = pytest.mark.xfail(not LET_FIXED, strict=True, reason="Kida 0.14.0: a top-level let breaks render_with_blocks (NameError _ls); fixed on Kida main, unreleased")

_LETS = ["{% let n = tasks | length %}", "{% let n = tasks | length %}{% let m = n + 1 %}", "{% let t0 = tasks | first %}{% let n = t0.title | upper %}", "{% let n = 'x' %}{% let n = n ~ 'y' %}"]


def _let_layout(lets: str, where: str) -> str:
    body = "<main>{% block listing %}<ul>{% for t in tasks %}<li>{{ t.title }}</li>{% end %}</ul>{% end %}<i>{{ n }}</i></main>"
    if where == "top":
        return lets + body
    if where == "inside":
        return "<main>" + lets + "{% block listing %}<ul>{% for t in tasks %}<li>{{ t.title }}</li>{% end %}</ul>{% end %}<i>{{ n }}</i></main>"
    return "<header>x</header>\n" + lets + body


@_LET_UPSTREAM
@given(lets=st.sampled_from(_LETS), where=st.sampled_from(["top", "inside", "after-markup"]))
def test_a_page_with_a_let_renders_and_its_blocks_agree(lets, where) -> None:
    page = Page.from_string(doc(data=RECORD, layout=_let_layout(lets, where)))
    whole = page.render()
    assert "<li>a</li>" in whole
    if "listing" in page.blocks:
        assert page.render_block("listing") in whole


_LAYOUT_LETS = ["{% let n = [1, 2] | length %}", "{% let n = [1, 2] | length %}{% let m = n + 1 %}", "{% let t0 = ['a'] | first %}{% let n = t0 | upper %}", "{% let n = 'x' %}{% let n = n ~ 'y' %}"]


@_LET_UPSTREAM
@given(lets=st.sampled_from(_LAYOUT_LETS), where=st.sampled_from(["top", "after-markup"]), slot_first=st.booleans())
def test_a_layout_with_a_top_level_let_serves_every_route(tmp_path_factory, lets, where, slot_first) -> None:
    """The nav layout the stress page used: let at the top, then a content slot, served through render_with_blocks."""
    root = tmp_path_factory.mktemp("let")
    slot = "{% block content %}{% end %}"
    layout = '@plume 1\ntitle = "L"\n\n@layout\n' + lets + ("<div>" + slot + "<nav>{{ n }}</nav></div>" if slot_first else "<nav>{{ n }}</nav><div>" + slot + "</div>")
    if where == "after-markup":
        layout = layout.replace("@layout\n", "@layout\n<header>x</header>\n", 1)
    (root / "_layout.plume").write_text(layout)
    (root / "page.plume").write_text(doc(data=RECORD, layout="<main>{% for t in tasks %}{{ t.title }}{% end %}</main>"))
    (root / "more").mkdir()
    (root / "more" / "page.plume").write_text(doc(layout="<main>more</main>"))
    tree = RouteTree.load(root)
    assert tree.ok, [i.format() for i in tree.issues]
    assert not [i for i in tree.check() if i.severity == "error"]
    for url, text in (("/", "<main>a</main>"), ("/more", "<main>more</main>")):
        whole = tree.render(url)
        assert "plume-slot-0" in whole and text in whole and "<nav>" in whole
        assert text in tree.render(url, from_slot=0)  # the partial swap serves the page too


# -- escaping in script and URL contexts ---------------------------------------

_NASTY = st.lists(st.sampled_from(list("ab \"'\\/<>&\u2028\u2029\u00e9") + ["</script>", "<!--", "-->", "\\u0022"]), max_size=8).map("".join)
_SCRIPT = re.compile(r"<script id=\"d\">var v = (.*?);</script>", re.S)


def _toml_str(s: str) -> str:
    return json.dumps(s)  # JSON escapes are valid TOML basic-string escapes for the BMP


@given(_NASTY)
def test_tojson_in_a_script_round_trips_and_cannot_close_the_script(value) -> None:
    text = doc(data=f'[v]\ntype = "str"\nvalue = {_toml_str(value)}\n', layout='<main><script id="d">var v = {{ v | tojson }};</script></main>')
    out = Page.from_string(text).render()
    assert out.count("</script>") == 1 and "<!--" not in out
    m = _SCRIPT.search(out)
    assert m and json.loads(m.group(1)) == value


@given(_NASTY)
def test_a_value_in_text_and_attributes_cannot_break_out(value) -> None:
    text = doc(data=f'[v]\ntype = "str"\nvalue = {_toml_str(value)}\n', layout="<main><p title=\"{{ v }}\" data-x='{{ v }}'>{{ v }}</p></main>")
    out = Page.from_string(text).render()
    inner = out.split("<main>", 1)[1].rsplit("</main>", 1)[0]
    attr_values = re.findall(r"title=\"([^\"]*)\" data-x='([^']*)'>(.*)</p>", inner, re.S)
    assert len(attr_values) == 1, inner
    for part in attr_values[0]:
        assert "<" not in part and ">" not in part and '"' not in part and "'" not in part


@finding("{{ x }} inside a script string is HTML-escaped (q&quot;uote), and plume check says nothing")
@given(st.sampled_from(["<script>var q = '{{ q }}';</script>", '<script>var q = "{{ q }}";</script>', "<script>go({{ q }});</script>"]))
def test_script_interpolation_without_tojson_is_flagged(snippet) -> None:
    text = doc(data='[q]\ntype = "str"\nvalue = "x"\n', layout="<main>" + snippet + "</main>")
    messages = " ".join(f"{d.message} {d.hint or ''}" for d in analyze(text).report.diagnostics)
    assert "tojson" in messages


@finding("a javascript: URL from data lands in href unchanged")
@given(st.sampled_from(["javascript:alert(1)", "JaVaScRiPt:alert(1)", " javascript:alert(1)", "data:text/html,x", "vbscript:x"]))
def test_a_dangerous_url_scheme_from_input_does_not_reach_an_href(url) -> None:
    text = doc(data='[u]\ntype = "str"\ninput = true\ndefault = "/"\n', layout='<main><a href="{{ u }}">x</a></main>')
    try:
        out = Page.from_string(text).render({"u": url})
    except (PlumeInputError, PlumeError):
        return
    assert not re.search(r'href="\s*(javascript|data|vbscript):', out, re.I), out


@finding("a list or record in an attribute is printed as its Python repr")
@given(st.lists(st.text("ab", min_size=1, max_size=2), min_size=1, max_size=3))
def test_a_list_in_an_attribute_is_not_a_python_repr(items) -> None:
    text = doc(data=f'[l]\ntype = "list[str]"\nvalue = {json.dumps(items)}\n', layout='<main><p data-x="{{ l }}">x</p></main>')
    out = Page.from_string(text).render()
    assert "[&#39;" not in out and "['" not in out


# -- column-zero CSS at-rules --------------------------------------------------

ALLOWED_AT_RULES = ["media", "supports", "keyframes", "font-face", "layer", "container", "property", "scope", "starting-style", "page", "import", "charset", "namespace"]
MODERN_AT_RULES = ["counter-style", "view-transition", "font-palette-values", "position-try", "font-feature-values"]
CSS_BODIES = ["x { }", "x { color: red; }", "(min-width: 1px) { .a { color: red } }", "x{a:b}", "x { a: b; c: d }"]


def _style_page(rule: str, body: str, indent: str = "") -> str:
    return doc(layout=f"<style>\n{indent}@{rule} {body}\n</style>\n<main></main>")


@given(rule=st.sampled_from(ALLOWED_AT_RULES), body=st.sampled_from(CSS_BODIES))
def test_listed_css_at_rules_at_column_zero_are_layout_text(rule, body) -> None:
    assert analyze(_style_page(rule, body)).report.ok


@finding("the at-rule allowlist is closed; newer CSS at-rules at column 0 are BNG-102 errors")
@given(rule=st.sampled_from(MODERN_AT_RULES), body=st.sampled_from(CSS_BODIES))
def test_modern_css_at_rules_at_column_zero_are_layout_text(rule, body) -> None:
    assert analyze(_style_page(rule, body)).report.ok


@given(rule=st.sampled_from(ALLOWED_AT_RULES + MODERN_AT_RULES), body=st.sampled_from(CSS_BODIES), indent=st.sampled_from([" ", "  ", "\t"]))
def test_indenting_an_at_rule_always_works(rule, body, indent) -> None:
    """The documented workaround must keep working for every at-rule, listed or not."""
    result = analyze(_style_page(rule, body, indent))
    assert result.report.ok, [d.message for d in result.report.diagnostics]
    assert f"@{rule}" in Page.from_string(_style_page(rule, body, indent)).render()


@given(name=st.from_regex(r"[a-z]{4,10}", fullmatch=True).filter(lambda n: n not in ALLOWED_AT_RULES + MODERN_AT_RULES + ["data", "layout", "interactions", "plume", "style", "head"]))
def test_an_unknown_at_line_in_a_layout_is_still_an_error_with_a_hint(name) -> None:
    """The allowlist stays closed for typos: @mediaa must not become layout text."""
    d = [d for d in analyze(_style_page(name, "x { }")).report.diagnostics if d.code == "BNG-102"]
    assert d and "indent" in (d[0].hint or ""), [x.message for x in analyze(_style_page(name, "x { }")).report.diagnostics]


_MINIFIED = st.tuples(st.sampled_from(ALLOWED_AT_RULES), st.sampled_from(["#id", ".a", "a", "*"]))


@finding('{# in minified CSS (an id selector right after a brace) starts a Kida comment, so the layout does not compile')
@given(_MINIFIED)
def test_minified_css_with_an_id_right_after_a_brace_survives_the_render(case) -> None:
    rule, sel = case
    css = f"@{rule} x{{{sel}{{color:red}}}}"
    text = doc(layout=f"<style>\n {css}\n</style><main></main>")
    result = analyze(text)
    assert result.report.ok, [d.message for d in result.report.diagnostics]
    assert css in Page.from_string(text).render()


@given(_MINIFIED)
def test_minified_css_either_renders_as_written_or_fails_loudly_on_its_own_line(case) -> None:
    """Guard for the finding above: today it is a compile error on the CSS line, never silently different CSS."""
    rule, sel = case
    css = f"@{rule} x{{{sel}{{color:red}}}}"
    text = doc(layout=f"<style>\n {css}\n</style><main></main>")
    result = analyze(text)
    if result.report.ok:
        assert css in Page.from_string(text).render()
    else:
        assert any(d.code == "BNG-301" and d.line == file_line(text, css) for d in result.report.diagnostics)


# -- names -----------------------------------------------------------------------


@given(name=st.sampled_from(["or", "and", "not", "in", "is", "if", "else", "for", "end", "let", "block", "set", "none", "page", "loop", "range", "or_", "orx", "of"]))
def test_a_data_name_is_rejected_by_name_or_works(name) -> None:
    """Kida's operator words used to load and then fail as a parse error on a layout that only read the name."""
    text = doc(data=f'[{name}]\ntype = "list[str]"\nvalue = ["a"]\n', layout="<main>{% for r in " + name + " %}{{ r }}{% end %}</main>")
    result = analyze(text)
    if result.report.ok:
        assert "a" in Page.from_string(text).render()
    else:
        assert any(d.code == "BNG-223" for d in result.report.diagnostics), [(d.code, d.message) for d in result.report.diagnostics]


@finding("a name made by let inside a def is accepted outside it, so plume check passes and the render fails")
@given(st.sampled_from(["hi", "total", "x1"]))
def test_a_let_inside_a_def_is_not_visible_outside_it(name) -> None:
    text = doc(layout="{% def f(a: int) %}{% let " + name + " = a %}<b>{{ " + name + " }}</b>{% end %}<main>{{ f(1) }}{{ " + name + " }}</main>")
    assert not analyze(text).report.ok

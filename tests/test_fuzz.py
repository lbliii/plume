"""Fuzz the Plume reader: every input either loads and renders correctly, or
fails with diagnostics that name a code, a file line and a useful hint.

Generators, from most to least structured:

* grammar: typed @data entries and a layout that reads them (valid by construction)
* mutation: line-level edits of every sample in examples/ (near-valid)
* random: arbitrary text, with and without a @plume header (garbage)

Contract checked on every input:

1. analyze() never raises (SPEC section 9).
2. Every diagnostic has a BNG-nnn code and a line inside the file, or no line.
3. Page.from_string raises PlumeError exactly when the report has errors.
4. A page that loads renders; each block's output is part of the whole render;
   every string written in @data and read by the layout appears, escaped.

Seed cases at the bottom are the sharp edges found by the stress pages.
Corpus: minimized failures go to tests/fuzz_corpus/*.plume and replay as tests.
"""

from __future__ import annotations

import html
import re
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from plume import PlumeError, Page, analyze
from plume.layout import make_environment, reserved_names
from conftest import EXAMPLES, doc

_FUZZ = settings()  # budget and seed come from the profile in conftest.py (PLUME_FUZZ=ci|random)
_CODE = re.compile(r"^BNG-\d{3}$")
SAMPLES = sorted(EXAMPLES.rglob("*.plume"))
CORPUS = sorted((Path(__file__).parent / "fuzz_corpus").glob("*.plume"))

# Edge-case catalog keyed to SPEC sections; the ratchet test at the end
# requires every key to be named by at least one case.
EDGE_CASES = {
    "spec2.at-lines": "column-0 @ lines inside @layout",
    "spec2.order": "section order, duplicates, unknown sections",
    "spec4.reserved": "data names that collide with Kida globals",
    "spec4.toml-numbers": "TOML values authors write the Python way (.25)",
    "spec4.records": "record fields, optional fields, wrong types",
    "spec5.declared": "undeclared names and misspelled fields",
    "spec5.blocks": "render_block versus the whole render",
    "spec7.static-ids": "interaction ids must be written out",
}


def check_contract(text: str, path: Path | None = None) -> None:
    result = analyze(text, path)  # 1. must not raise
    n_lines = text.count("\n") + 1
    for d in result.report.diagnostics:  # 2.
        assert _CODE.match(d.code), d
        assert d.line is None or 1 <= d.line <= n_lines + 1, (d, n_lines)
        assert d.message.strip(), d
        assert "\x1b" not in d.message and "\x1b" not in (d.hint or ""), f"raw terminal color code in {d.code}"
    try:  # 3.
        page = Page.from_string(text, path)
    except PlumeError:
        assert not result.report.ok
        return
    assert result.report.ok
    try:  # 4. a page with required inputs cannot render without them; that is not a bug
        whole = page.render()
    except Exception as e:  # noqa: BLE001
        from kida import UndefinedError

        from plume import PlumeInputError

        # a name defined by let inside a def can be read outside it: the reader cannot see
        # scopes, so Kida's strict undefined is the loud failure (pinned in test_limits_fuzz.py)
        loud_undefined = isinstance(e, UndefinedError)
        assert isinstance(e, PlumeInputError) or loud_undefined, f"render raised {type(e).__name__}: {e}"
        return
    for block in page.blocks:
        assert page.render_block(block) in whole, f"block {block!r} disagrees with the whole render"


# --- grammar: valid by construction --------------------------------------

# Names the grammar generator must not use: Plume's own and every Kida global or operator word.
# Using them is an error by design (BNG-223); test_limits_fuzz.py checks that separately.
_RESERVED = reserved_names(make_environment()) | {"range", "dict", "list"}
_name = st.from_regex(r"[a-z][a-z_]{1,8}", fullmatch=True).filter(lambda n: n not in _RESERVED and not n.endswith("_"))
_text = st.text(alphabet="abcXYZ 019<>&'", min_size=1, max_size=10).filter(lambda s: s.strip() == s and s)


@st.composite
def valid_page(draw: st.DrawFn) -> tuple[str, list[str]]:
    title_n, list_n = draw(st.lists(_name, min_size=2, max_size=2, unique=True))
    title = draw(_text)
    rows = draw(st.lists(_text, max_size=3))
    toml_str = lambda s: '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'  # noqa: E731
    data = (
        '[types.Row]\nlabel = "str"\nnote = "str?"\n\n'
        f'[{title_n}]\ntype = "str"\nvalue = {toml_str(title)}\n\n'
        f'[{list_n}]\ntype = "list[Row]"\nvalue = [' + ", ".join("{label = " + toml_str(r) + "}" for r in rows) + "]\n"
    )
    layout = (
        f"<main>\n<h1>{{{{ {title_n} }}}}</h1>\n"
        f"{{% block rows %}}<ul>{{% for r in {list_n} %}}<li>{{{{ r.label }}}}{{{{ r.note }}}}</li>{{% end %}}</ul>{{% end %}}\n</main>"
    )
    expected = [html.escape(title)] + [f"<li>{html.escape(r)}</li>" for r in rows]
    return doc(data=data, layout=layout), expected


@_FUZZ
@given(page=valid_page())
def test_grammar_pages_render_every_value(page: tuple[str, list[str]]) -> None:
    """spec4.records spec5.blocks"""
    text, expected = page
    check_contract(text)
    p = Page.from_string(text)
    out = p.render()
    for frag in expected:
        assert frag.replace("&#x27;", "&#39;") in out.replace("&#x27;", "&#39;"), (frag, out)
    assert p.render_block("rows") in out


# --- mutation of the samples ---------------------------------------------

_INSERTS = [
    "@dataclass", "@media (x) {", "@interaction", "@data", "{{ undeclared }}", "{% end %}", "{% block b %}",
    "value = .25", 'type = "lisst[str]"', "[range]", "{{ page.nope }}", "{% extends 'x' %}", "\ufeff", "\r",
]


@st.composite
def mutated_sample(draw: st.DrawFn) -> tuple[str, Path]:
    path = draw(st.sampled_from(SAMPLES))
    lines = path.read_text(encoding="utf-8").split("\n")
    for _ in range(draw(st.integers(1, 3))):
        i = draw(st.integers(0, max(len(lines) - 1, 0)))
        op = draw(st.sampled_from(["delete", "duplicate", "swap", "insert", "typo"]))
        if op == "delete" and lines:
            del lines[i]
        elif op == "duplicate" and lines:
            lines.insert(i, lines[i])
        elif op == "swap" and len(lines) > 1:
            j = draw(st.integers(0, len(lines) - 1))
            lines[i], lines[j] = lines[j], lines[i]
        elif op == "insert":
            lines.insert(i, draw(st.sampled_from(_INSERTS)))
        elif op == "typo" and lines and lines[i]:
            k = draw(st.integers(0, len(lines[i]) - 1))
            lines[i] = lines[i][:k] + lines[i][k + 1 :]
    return "\n".join(lines), path


@_FUZZ
@given(case=mutated_sample())
def test_mutated_samples_keep_the_contract(case: tuple[str, Path]) -> None:
    """spec2.order spec5.declared"""
    text, path = case
    check_contract(text, path)


@pytest.mark.parametrize("path", SAMPLES, ids=lambda p: p.stem)
def test_every_sample_keeps_the_contract(path: Path) -> None:
    check_contract(path.read_text(encoding="utf-8"), path)


# --- random --------------------------------------------------------------


@_FUZZ
@given(body=st.text(max_size=300), header=st.booleans())
def test_random_text_keeps_the_contract(body: str, header: bool) -> None:
    check_contract(('@plume 1\ntitle = "T"\n\n@layout\n' if header else "") + body)


# Corpus entries that still fail because of an upstream bug, with the fix they wait on.
KNOWN_UPSTREAM = {"let-filter-block": "Kida render_block let fix, pending release"}


@pytest.mark.parametrize(
    "path",
    [pytest.param(p, marks=pytest.mark.xfail(strict=False, reason=KNOWN_UPSTREAM[p.stem])) if p.stem in KNOWN_UPSTREAM else p for p in CORPUS],
    ids=lambda p: p.stem,
)
def test_corpus_replays(path: Path) -> None:
    check_contract(path.read_text(encoding="utf-8"), path)


# --- seed cases from the stress pages ------------------------------------


def _diag(text: str, code: str):
    hits = [d for d in analyze(text).report.diagnostics if d.code == code]
    assert hits, [d.code for d in analyze(text).report.diagnostics]
    return hits[0]


def test_column_zero_at_line_in_pre_is_reported_with_the_indent_hint() -> None:
    """spec2.at-lines"""
    d = _diag(doc(layout="<pre>\n@dataclass\nclass A: pass\n</pre>\n"), "BNG-102")
    assert "indent" in d.hint


@pytest.mark.xfail(strict=True, reason="finding: hint opens with \"did you mean 'data'?\" for @dataclass")
def test_at_dataclass_hint_does_not_suggest_data() -> None:
    d = _diag(doc(layout="<pre>\n@dataclass\n</pre>\n"), "BNG-102")
    assert "did you mean" not in d.hint


@pytest.mark.xfail(strict=True, reason="finding: TOML error hint does not say .25 needs a leading zero")
def test_leading_dot_number_hint_names_the_fix() -> None:
    """spec4.toml-numbers"""
    d = _diag(doc(data='[ratio]\ntype = "float"\nvalue = .25\n', layout="<p>{{ ratio }}</p>"), "BNG-110")
    assert "0.25" in (d.hint or "")


def test_reserved_global_name_is_an_error() -> None:
    """spec4.reserved"""
    _diag(doc(data='[range]\ntype = "int"\nvalue = 3\n', layout="<p>{{ range }}</p>"), "BNG-223")


@pytest.mark.xfail(strict=True, reason="finding: a layout that reads range is also told range is never read")
def test_reserved_global_name_is_not_also_called_unused() -> None:
    codes = [d.code for d in analyze(doc(data='[range]\ntype = "int"\nvalue = 3\n', layout="<p>{{ range }}</p>")).report.diagnostics]
    assert "BNG-313" not in codes


def test_computed_interaction_id_is_reported() -> None:
    """spec7.static-ids"""
    text = doc(
        data='[n]\ntype = "int"\nvalue = 3\n',
        layout='<main>{% block x %}<button id="b-{{ n }}">x</button>{% end %}</main>',
        interactions='[like]\non = "click"\nelement = "b-3"\ndo = "post"\npath = "/like"\nreplace = "x"\n',
    )
    assert "written out" in _diag(text, "BNG-412").hint


@pytest.mark.xfail(strict=False, reason="finding: Kida's sandbox renders '' for a typo'd field; tracked in the Kida fuzz PR")
def test_misspelled_field_in_a_loop_fails_loudly() -> None:
    """spec5.declared: the reader cannot see loop variables; Kida must raise at render."""
    text = doc(
        data='[types.T]\ntitle = "str"\n\n[tasks]\ntype = "list[T]"\nvalue = [{title = "a"}]\n',
        layout="<main>{% for t in tasks %}{{ t.titel }}{% end %}</main>",
    )
    page = Page.from_string(text)
    with pytest.raises(Exception, match="titel|title"):
        page.render()


def test_catalog_ratchet() -> None:
    body = Path(__file__).read_text(encoding="utf-8").split("\n}\n", 1)[1]
    assert not [k for k in EDGE_CASES if k not in body]

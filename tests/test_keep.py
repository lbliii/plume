"""@keep: state that survives partial navigation (docs/design/state-across-navigation.md)."""

import textwrap
from pathlib import Path

import pytest

from plume.diagnostics import Report
from plume.keep import inject, storage_key
from plume.page import analyze
from plume.parser import parse
from plume.routes import RouteTree

CHAT = Path(__file__).resolve().parent.parent / "examples" / "routes" / "chat"


def _codes(text: str) -> list[str]:
    return [d.code for d in analyze(textwrap.dedent(text).lstrip()).report.diagnostics]


PAGE = """
@plume 1
title = "T"

@layout
<form id="f" method="post" action="/x"><textarea id="t" name="t"></textarea><input id="pw" type="password" name="pw"></form>
<div id="player">music</div>
"""


def _with_keep(body: str) -> str:
    return textwrap.dedent(PAGE).lstrip() + "\n@keep\n" + textwrap.dedent(body)


# -- parsing and checks -----------------------------------------------------


def test_parses_field_and_element_keeps():
    report = Report()
    doc = parse(_with_keep('[draft]\nfield = "t"\nby = []\nclear = "never"\nversion = 2\nmax_age = "12h"\n\n[player]\nelement = "player"\n'), report)
    assert report.ok, report.diagnostics
    draft, player = doc.keeps
    assert (draft.kind, draft.target, draft.by, draft.clear, draft.version, draft.max_age) == ("field", "t", (), "never", 2, 43200)
    assert (player.kind, player.target, player.by) == ("element", "player", None)


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ('[a]\nfield = "t"\nelement = "player"\n', "BNG-803"),
        ("[a]\n", "BNG-803"),
        ('[a]\nfield = "t"\nsticky = true\n', "BNG-802"),
        ('[a]\nfield = "t"\nclear = "later"\n', "BNG-806"),
        ('[a]\nelement = "player"\nclear = "never"\n', "BNG-807"),
        ('[a]\nfield = "t"\nversion = 0\n', "BNG-808"),
        ('[a]\nfield = "t"\nmax_age = "soon"\n', "BNG-809"),
        ('[a]\nfield = "t"\nby = 3\n', "BNG-805"),
        ('[Draft]\nfield = "t"\n', "BNG-810"),
        ('[a]\nfield = "t"\n[b]\nfield = "t"\n', "BNG-811"),
        ('[a]\nfield = "missing"\n', "BNG-812"),
        ('[a]\nfield = "player"\n', "BNG-813"),
        ('[a]\nfield = "pw"\n', "BNG-814"),
    ],
)
def test_bad_keeps_are_reported(body, code):
    assert code in _codes(_with_keep(body))


def test_keep_must_come_last():
    text = "@plume 1\ntitle = \"T\"\n\n@keep\n[a]\nfield = \"t\"\n\n@layout\n<textarea id=\"t\"></textarea>\n"
    assert "BNG-108" in _codes(text)


def test_a_good_keep_has_no_diagnostics():
    assert _codes(_with_keep('[draft]\nfield = "f"\n')) == []


# -- compile: attributes and keys ----------------------------------------------


def test_inject_adds_attributes_to_the_first_matching_tag_only_once():
    out, found = inject('<p id="a">x</p><textarea  id="t" rows=2></textarea>', "t", ' data-x="1"')
    assert found and out == '<p id="a">x</p><textarea  id="t" rows=2 data-x="1"></textarea>'
    again, _ = inject(out.replace("data-x", "data-plume-keep"), "t", ' data-y="1"')
    assert "data-y" not in again
    assert inject("<p>no</p>", "t", " x")[1] is False


def test_storage_keys_are_split_by_namespace_name_and_values():
    a = storage_key("", "draft", {"thread": "studio"})
    assert a == "plume:keep:1::draft:thread=studio"
    assert storage_key("acme", "draft", {"thread": "studio"}) != a
    assert storage_key("", "draft", {"thread": "a:b"}).endswith("thread=a%3Ab")


def test_chat_sample_keeps_one_draft_per_conversation():
    tree = RouteTree.load(CHAT)
    assert tree.ok, [i.format() for i in tree.issues]
    one = tree.render("/c/frederick")
    two = tree.render("/c/studio")
    assert 'data-plume-keep="plume:keep:1::draft:thread=frederick"' in one
    assert 'data-plume-keep="plume:keep:1::draft:thread=studio"' in two
    assert 'data-plume-keep-age="604800"' in one
    assert 'data-plume-runtime="keep"' in one  # full documents carry the runtime


def test_partial_swaps_carry_attributes_but_not_the_runtime():
    tree = RouteTree.load(CHAT)
    part = tree.render("/c/astra", from_slot=0)
    assert 'data-plume-keep="plume:keep:1::draft:thread=astra"' in part
    assert "data-plume-runtime" not in part


def test_namespace_splits_tenants():
    tree = RouteTree.load(CHAT)
    assert 'data-plume-keep="plume:keep:1:acme:draft:thread=astra"' in tree.render("/c/astra", namespace="acme")


def test_the_check_still_passes_for_the_chat_sample():
    assert [i for i in RouteTree.load(CHAT).check() if i.severity == "error"] == []


def _tree(tmp_path: Path, files: dict[str, str]) -> RouteTree:
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")
    return RouteTree.load(tmp_path)


LAYOUT = """
@plume 1
title = "App"

@layout
<nav><a href="/">Home</a> <a href="/c/one">One</a> <a href="/c/two">Two</a> <a href="/c/one/info">Info</a></nav>
<main>{% block content %}{% end %}</main>
"""


def _chat_page(extra_keep: str = "") -> str:
    return (
        '@plume 1\ntitle = "Chat"\n\n@data\n[c]\ntype = "str"\ninput = true\n\n@layout\n'
        '<h1>{{ c }}</h1><textarea id="composer" name="text"></textarea><div id="player">p</div>\n\n'
        '@keep\n[draft]\nfield = "composer"\n' + extra_keep + "\n[player]\nelement = \"player\"\n"
    )


def _app(tmp_path: Path, info_keep: str = "") -> RouteTree:
    return _tree(
        tmp_path,
        {
            "_layout.plume": LAYOUT,
            "page.plume": '@plume 1\ntitle = "Home"\n\n@layout\n<p>home</p>\n',
            "c/{c}/page.plume": _chat_page(),
            "c/{c}/info/page.plume": _chat_page(info_keep),
        },
    )


def test_sibling_pages_share_a_keep_name(tmp_path):
    tree = _app(tmp_path)
    assert tree.ok, [i.format() for i in tree.issues]
    key = 'data-plume-keep="plume:keep:1::draft:c=one"'
    assert key in tree.render("/c/one") and key in tree.render("/c/one/info")
    assert 'hx-preserve="true" data-plume-keep-element="player"' in tree.render("/c/one", from_slot=0)


def test_one_name_must_mean_one_thing(tmp_path):
    tree = _app(tmp_path, info_keep="by = []\n")
    assert "BNG-582" in [i.code for i in tree.issues]


def test_by_must_name_a_folder_parameter(tmp_path):
    tree = _tree(
        tmp_path,
        {"page.plume": '@plume 1\ntitle = "H"\n\n@layout\n<textarea id="t"></textarea>\n\n@keep\n[a]\nfield = "t"\nby = ["thread"]\n'},
    )
    assert "BNG-580" in [i.code for i in tree.issues]


def test_an_element_kept_in_two_files_of_one_chain_is_an_error(tmp_path):
    tree = _tree(
        tmp_path,
        {
            "_layout.plume": '@plume 1\ntitle = "A"\n\n@layout\n<div id="p">x</div>{% block content %}{% end %}\n\n@keep\n[p1]\nelement = "p"\n',
            "page.plume": '@plume 1\ntitle = "H"\n\n@layout\n<div id="p">y</div>\n\n@keep\n[p2]\nelement = "p"\n',
        },
    )
    assert "BNG-581" in [i.code for i in tree.issues]


def test_no_runtime_when_nothing_keeps_a_field(tmp_path):
    tree = _tree(tmp_path, {"page.plume": '@plume 1\ntitle = "H"\n\n@layout\n<div id="p">x</div>\n\n@keep\n[p]\nelement = "p"\n'})
    assert "data-plume-runtime" not in tree.render("/")

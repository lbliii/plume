import json
import subprocess

import pytest

from plume._directions import directions, generate, palette, prompt
from plume.css import Stylesheet


def test_scoped_palette_preserves_units_and_aliases():
    sheet = Stylesheet(
        {
            "a.css": """:root{
      --a:#123;--alias:var(--a);--size:10px;--fg:light-dark(#fff, #000);--image:url(local.png)
    }[data-theme]{--a:#456}"""
        }
    )
    active = set(range(len(sheet.nodes)))
    colors = sheet.definitions["--a"]
    tokens = palette(sheet, active, set(colors), {})
    assert set(tokens) == {"--size", "--fg"}
    assert palette(sheet, active, {colors[-1]}, {})["--a"] == (colors[-1], "#456")
    text = prompt("calm", tokens)
    assert "local.png" not in text and "--alias" not in text
    rows = [
        {"name": "Air", "tokens": {"--size": "12px"}},
        {"name": "Night", "tokens": {"--fg": "light-dark(#abc, #123)"}},
        {"name": "Small", "tokens": {"--size": "8px"}},
    ]
    assert directions(sheet, tokens, {}, json.dumps(rows))[-1]["edits"] == {
        tokens["--size"][0]: "8px"
    }
    for invalid in [
        {"--unknown": "1px"},
        {"--a": "#fff"},
        {"--size": "12rem"},
        {"--fg": "url(https://example.org)"},
        {"--size": "2px; color:red"},
        {"--size": "10px"},
        {"--size": "12px"},
        {"--size": 5},
    ]:
        rows[-1]["tokens"] = invalid
        with pytest.raises(ValueError):
            directions(sheet, tokens, {}, json.dumps(rows))
    with pytest.raises(ValueError):
        directions(sheet, tokens, {}, "[]")
    with pytest.raises(ValueError):
        prompt(" ", tokens)


def test_generator_gets_stdin_only(tmp_path):
    program = tmp_path / "fixture generator"
    program.write_text("#!/bin/sh\ncat\n")
    program.chmod(0o700)
    text = '$(exit 1) "a b"\n--flag'
    assert generate(program, text) == text
    with pytest.raises(ValueError, match="failed"):
        generate(tmp_path / "missing", text)


def test_generator_timeout(monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("fixture", kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(ValueError, match="timed out"):
        generate("fixture", "test")

"""Turn an active CSS token palette into a brief and check three candidate edits."""

import json
import re
import subprocess

_HEX = r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})"
_PAIR = rf"light-dark\(\s*{_HEX}\s*,\s*{_HEX}\s*\)"
_NUMBER = re.compile(r"-?(?:\d*\.)?\d+(rem|em|px|%|ms|s|vw|vh|ch)?")


def _kind(value):
    if re.fullmatch(_HEX, value):
        return "color"
    if re.fullmatch(_PAIR, value):
        return "pair"
    if match := _NUMBER.fullmatch(value):
        return match[1] or "number"
    return None


def palette(sheet, active, preferred, edits):
    """Only expose literal values with an unambiguous source on this screen."""
    result = {}
    for name, ids in sheet.definitions.items():
        matches = active.intersection(ids)
        if len(matches) > 1:
            matches &= preferred
        if len(matches) != 1:
            continue
        index = matches.pop()
        node = sheet.nodes[index]
        value = edits.get(index, node["value"])
        if "span" in node and _kind(value):
            result[name] = (index, value)
    if not result:
        raise ValueError("No unambiguous color or numeric tokens on this screen")
    return result


def prompt(brief, tokens):
    if not isinstance(brief, str) or not 1 <= len(brief.strip()) <= 2000:
        raise ValueError("Describe the design in 1–2000 characters")
    values = {name: value for name, (_, value) in tokens.items()}
    return (
        "Create three visually distinct, coordinated theme directions for this brief. "
        "Preserve semantic roles, contrast and legibility. Return only a JSON array of "
        'three objects like {"name":"Short title","tokens":{"--example":"1rem"}}. '
        "Use only names from the palette below. Include changed values only, as strings. "
        "Keep units, hex colors and light-dark pairs in their original formats. "
        "Do not produce CSS rules or markdown.\n"
        f"Brief: {json.dumps(brief.strip(), ensure_ascii=False)}\n"
        f"Palette: {json.dumps(values)}"
    )


def generate(program, text):
    # The operator supplies one trusted executable at launch. Browser input is data only.
    try:
        result = subprocess.run(
            [program],
            input=text.encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=90,
            check=True,
        )
    except subprocess.TimeoutExpired as error:
        raise ValueError("Theme generator timed out") from error
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError(
            "Theme generator failed. Check the configured executable."
        ) from error
    return result.stdout.decode()


def directions(sheet, tokens, edits, response):
    if not isinstance(response, str) or len(response) > 100_000:
        raise ValueError("Expected a JSON response of at most 100,000 characters")
    try:
        rows = json.loads(response)
    except (ValueError, RecursionError) as error:
        raise ValueError("Expected plain JSON without Markdown fences") from error
    if not isinstance(rows, list) or len(rows) != 3:
        raise ValueError("Expected three theme directions")
    options = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"name", "tokens"}:
            raise ValueError("Each direction needs a name and tokens")
        name, changes = row["name"], row["tokens"]
        if (
            not isinstance(name, str)
            or not 1 <= len(name.strip()) <= 60
            or not isinstance(changes, dict)
        ):
            raise ValueError("Use a short name and a token mapping")
        trial = edits.copy()
        for key, value in changes.items():
            if key not in tokens:
                raise ValueError(f"Unknown or ambiguous token {key}")
            index, old = tokens[key]
            if (
                not isinstance(value, str)
                or len(value) > 80
                or _kind(value) != _kind(old)
            ):
                raise ValueError(f"Keep the original value format and units for {key}")
            if value == sheet.nodes[index]["value"]:
                trial.pop(index, None)
            else:
                trial[index] = value
        if trial == edits or any(
            d["name"] == name.strip() or d["edits"] == trial for d in options
        ):
            raise ValueError("Use distinct names and three different changes")
        sheet.edit(trial)
        options.append({"name": name.strip(), "edits": trial})
    return options

"""The hand-off to Kida: compile the @layout source and inspect it.

The layout is ordinary Kida source (defs, blocks, loops, filters). Plume adds
three limits on top of it in milestone one:

* the layout is self-contained: no extends, include, import, from or embed;
* it is compiled in Kida's sandboxed environment;
* every name it reads from the page must be declared in @data (see validate.py).
"""

import re
import warnings
from dataclasses import dataclass, field

from kida import SandboxedEnvironment, Template, TemplateError, TemplateSyntaxError
from kida.lexer import LexerError, tokenize
from kida.tokens import TokenType

from plume.diagnostics import Report

BANNED_TAGS = frozenset({"extends", "include", "import", "from", "embed"})
ASSIGNING_TAGS = frozenset({"let", "set", "export", "capture"})

WRAP_HEAD = (
    "<!doctype html>\n"
    '<html lang="{{ page.lang }}">\n'
    "<head>\n"
    '<meta charset="utf-8">\n'
    '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
    "<title>{{ page.title }}</title>\n"
    '{% if page.description %}<meta name="description" content="{{ page.description }}">\n{% end %}'
    "</head>\n"
    "<body>\n"
)
WRAP_TAIL = "</body>\n</html>\n"


def wrap_document(layout_source: str) -> str:
    """The standalone page: a minimal HTML shell around the layout."""
    return WRAP_HEAD + layout_source + WRAP_TAIL


WRAP_HEAD_LINES = WRAP_HEAD.count("\n")


def make_environment(loader: object | None = None) -> SandboxedEnvironment:
    """The environment Plume compiles layouts in.

    strict_undefined matches Chirp, so a layout that renders here renders there.
    """
    return SandboxedEnvironment(autoescape=True, validate_calls=True, strict_undefined=True, loader=loader)


@dataclass(slots=True)
class TagScan:
    banned: list[tuple[str, int]] = field(default_factory=list)
    assigned: set[str] = field(default_factory=set)
    blocks: list[tuple[str, int]] = field(default_factory=list)
    defs: list[tuple[str, int]] = field(default_factory=list)


_STYLE = re.compile(r"(<style\b[^>]*>)(.*?)(</style\s*>)", re.I | re.S)
_ID_AFTER_BRACE = re.compile(r"\{(?=#[a-zA-Z_-][\w-]*\s*\{)")


def protect_css(source: str) -> str:
    """Disambiguate a minified nested ID selector from a Kida comment opener."""
    if "{#" not in source or "<style" not in source.lower():
        return source

    def protect(match: re.Match[str]) -> str:
        css = match[2]
        if "#}" in css or "{% raw" in css:
            return match[0]
        # A constant emits the same brace, and adds no source lines.
        return match[1] + _ID_AFTER_BRACE.sub("{{ '{' }}", css) + match[3]

    return _STYLE.sub(protect, source)


def scan_tags(source: str) -> TagScan:
    """Read the {% tag %} openers with Kida's lexer. Lines are 1-based within source."""
    scan = TagScan()
    try:
        tokens = tokenize(protect_css(source))
    except LexerError:
        return scan  # compile_layout reports the syntax error
    for i, tok in enumerate(tokens):
        if tok.type is not TokenType.BLOCK_BEGIN or i + 1 >= len(tokens):
            continue
        tag = tokens[i + 1]
        if tag.type is not TokenType.NAME:
            continue
        nxt = tokens[i + 2] if i + 2 < len(tokens) else None
        if tag.value in BANNED_TAGS:
            scan.banned.append((tag.value, tag.lineno))
        elif tag.value in ASSIGNING_TAGS and nxt is not None and nxt.type is TokenType.NAME:
            scan.assigned.add(nxt.value)
        elif tag.value == "def" and nxt is not None and nxt.type is TokenType.NAME:
            scan.defs.append((nxt.value, nxt.lineno))
        elif tag.value == "block" and nxt is not None and nxt.type is TokenType.NAME:
            scan.blocks.append((nxt.value, nxt.lineno))
    return scan


def compile_source(
    env: SandboxedEnvironment,
    source: str,
    name: str,
    first_line: int,
    report: Report | None,
    components: frozenset[str] = frozenset(),
) -> Template | None:
    """Compile Kida source. Kida's errors and warnings become diagnostics at file line numbers.

    first_line is the file line where line 1 of source sits (use 1 for standalone source).
    """
    offset = first_line - 1
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            template = env.from_string(protect_css(source), name=name)
    except (TemplateSyntaxError, LexerError, TemplateError) as e:
        if report is not None:
            message = getattr(e, "message", None) or str(e).strip().splitlines()[0]
            lineno = getattr(e, "lineno", None)
            code = getattr(getattr(e, "code", None), "value", None)
            label = f"Kida {code}: " if code else ""
            report.error(
                "BNG-301",
                f"layout does not compile: {label}{message}",
                lineno + offset if lineno else None,
                getattr(e, "suggestion", None),
            )
        return None
    if report is not None:
        for w in template.warnings:
            line = w.lineno + offset if w.lineno else None
            code, severity = call_problem(w.code.value, w.message, components)
            if severity == "error":
                report.error(code, w.message, line, "pass every required parameter; see the component's def")
            else:
                report.warn(code, w.message if code != "BNG-302" else f"Kida {w.code.value}: {w.message}", line, w.suggestion)
    return template


def reserved_names(env: SandboxedEnvironment) -> set[str]:
    """Names a data entry may not use: Plume's own and everything Kida provides."""
    # and/or/not/in/is are Kida operators: a data entry named "or" used to load, then fail to compile with a parse error on the layout
    return {"page", "types", "loop", "caller", "self", "true", "false", "none", "and", "or", "not", "in", "is", *env.globals.keys()}


def call_problem(kida_code: str, message: str, components: frozenset[str] = frozenset()) -> tuple[str, str]:
    """Plume's code and severity for a Kida warning.

    A call to a shared component that omits a required parameter would crash the render, so it is an error;
    an unknown parameter is a warning. Calls to defs inside one file keep BNG-302.
    """
    if kida_code == "K-CMP-001" and any(f"Call to '{c}'" in message for c in components):
        if "missing required" in message:
            return "BNG-540", "error"
        if "unknown param" in message:
            return "BNG-541", "warning"
    if kida_code == "K-CMP-001" and "missing required" in message:
        return "BNG-302", "error"
    return "BNG-302", "warning"

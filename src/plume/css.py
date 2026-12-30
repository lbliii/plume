"""Source-preserving CSS IR. Names describe possible dependencies, never cascade winners."""

import json
import re
import sys
from collections import defaultdict, deque
from pathlib import Path

import tinycss2

from plume._css_syntax import values, walk
from plume._design_css import EmbeddedStyles
from plume.design import _configured_sources, _sources

_FORMAT = "plume.css/1"
_STATES = {
    "hover",
    "focus",
    "focus-within",
    "focus-visible",
    "active",
    "disabled",
    "enabled",
    "checked",
    "invalid",
    "valid",
    "visited",
    "target",
    "open",
    "user-invalid",
    "user-valid",
    "selected",
    "pressed",
    "expanded",
    "busy",
}


def _states(tokens):
    """Index state mentions, including inside :not() and :is(), without matching selectors."""
    for i, token in enumerate(tokens):
        if token.type == "ident" and i and tokens[i - 1] == ":" and token.lower_value in _STATES:
            yield token.lower_value
        elif token.type == "function":
            yield from _states(token.arguments)
        elif token.type == "[] block":
            first = next((v for v in token.content if v.type == "ident"), None)
            if first and first.lower_value.removeprefix("aria-") in _STATES:
                yield first.lower_value


def _positions(text, tokens):
    # Tinycss2 normalizes newlines. Map token boundaries back to the original string
    # instead of serializing values (which would lose escapes, comments and CRLF).
    lines = [0, *(m.end() for m in re.finditer(r"\r\n?|\n|\f", text))]

    def start(token):
        return lines[token.source_line - 1] + token.source_column - 1

    ends = {}

    def visit(items, stop):
        for token in reversed(items):
            if token.type == "{} block":
                if text[stop - 1 : stop] != "}":
                    raise ValueError(f"Unclosed CSS block at line {token.source_line}")
                visit(token.content, stop - 1)
            ends[id(token)] = stop
            stop = start(token)

    visit(tokens, len(text))
    return start, ends


def _errors(tokens):
    for token in tokens:
        if token.type == "error":
            yield token.message
        elif token.type == "function":
            if token.lower_name == "var":
                args = [t for t in token.arguments if t.type not in ("comment", "whitespace")]
                if (
                    not args
                    or args[0].type != "ident"
                    or not args[0].value.startswith("--")
                    or args[0].value == "--"
                    or (len(args) > 1 and args[1] != ",")
                ):
                    yield "Invalid var() reference"
            yield from _errors(token.arguments)
        elif token.type.endswith(" block"):
            yield from _errors(token.content)


def validate_value(name, value):
    """Require a single complete component value list with no declaration breakout."""
    if (
        not re.fullmatch(r"--[\w-]+", name)
        or not isinstance(value, str)
        or not value.strip()
        or any(c in value for c in ";{}\0")
    ):
        raise ValueError(f"Expected one plain CSS value for {name}")
    # The sentinel must survive unclosed functions, escapes, strings and comments.
    rows = tinycss2.parse_declaration_list(
        f"{name}:{value};sentinel:end;", skip_comments=True, skip_whitespace=True
    )
    if (
        len(rows) != 2
        or any(d.type != "declaration" for d in rows)
        or rows[1].name != "sentinel"
        or rows[0].important
        or any(t == "!" for t in rows[0].value)
        or not any(t.type not in ("whitespace", "comment") for t in rows[0].value)
        or any(_errors(rows[0].value))
    ):
        raise ValueError(f"Expected one plain CSS value for {name}")


class Stylesheet:
    """Ordered nodes with file-relative spans, parent links and a reverse token index."""

    def __init__(self, sources):
        self._sources = dict(sources)
        self.nodes = []
        self.definitions = defaultdict(list)
        self.consumers = defaultdict(list)
        self.errors = []
        self.files = []
        for file, text in sorted(self._sources.items()):
            if file.endswith(".css"):
                self.files.append(file)
                self.read(file, text)
            elif re.search(r"<style\b|\bstyle\s*=", text, re.IGNORECASE):
                parser = EmbeddedStyles(self, file, 0)
                parser.feed(
                    re.sub(r"\{#.*?#\}", lambda m: "\n" * m[0].count("\n"), text, flags=re.DOTALL)
                )
                parser.close()

    def read(self, file, text, offset=0, inline=False):
        editable = file.endswith(".css")
        tokens = tinycss2.parse_component_value_list(text)
        if editable:
            try:
                start, ends = _positions(text, tokens)
            except ValueError as exc:
                self.errors.append(f"{file}: {exc}")
                return
        ids = {}
        for item, scope, parent in walk(tokens, inline=inline):
            at = f"{file}:{item.source_line + offset}:{item.source_column}"
            if item.type == "error":
                self.errors.append(f"{at} {item.message}")
                continue
            node_id = len(self.nodes)
            owner = ids.get(parent)
            states = set(self.nodes[owner]["states"] if owner is not None else ())
            node = {
                "id": node_id,
                "parent": owner,
                "at": at,
                "file": file,
                "kind": item.type,
                "selectors": scope.selectors,
                "conditions": scope.conditions,
            }
            if item.type == "declaration":
                name = item.name
                refs = [
                    {"name": value, "fallback": fallback}
                    for kind, value, _, fallback in values(item.value)
                    if kind == "reference"
                ]
                self.errors.extend(f"{at} {e}" for e in _errors(item.value))
                node.update(
                    property=name,
                    value=tinycss2.serialize(item.value).strip(),
                    important=item.important,
                    references=refs,
                )
                if name.startswith("--"):
                    self.definitions[name].append(node_id)
                for ref in dict.fromkeys(r["name"] for r in refs):
                    self.consumers[ref].append(node_id)
                parts = [t for t in item.value if t.type not in ("whitespace", "comment")]
                if editable and parts:
                    left, right = start(parts[0]), ends[id(parts[-1])]
                    node.update(span=(left, right), value=text[left:right])
            else:
                ids[item] = node_id
                if item.type == "qualified-rule":
                    states.update(_states(item.prelude))
                else:
                    node["at_rule"] = item.lower_at_keyword
                node["prelude"] = tinycss2.serialize(item.prelude).strip()
            node["states"] = sorted(states)
            self.nodes.append(node)

    def report(self):
        tokens = {
            name: {
                "definitions": self.definitions.get(name, []),
                "consumers": self.consumers.get(name, []),
            }
            for name in sorted(self.definitions.keys() | self.consumers.keys())
        }
        return {
            "format": _FORMAT,
            "files": self.files,
            "nodes": self.nodes,
            "tokens": tokens,
            "errors": self.errors,
        }

    def sprawl(self):
        """Review candidates only. CSS cannot prove a token is unused by scripts or consumers."""
        groups = defaultdict(list)
        unused, single = [], []
        for name, ids in sorted(self.definitions.items()):
            if len(ids) != 1:
                continue  # responsive, theme-specific or locally rebound
            node = self.nodes[ids[0]]
            value = node["value"]
            if "plume-dynamic" in value or "span" not in node:
                continue
            uses = self.consumers.get(name, ())
            row = {"name": name, "at": node["at"], "uses": len(uses)}
            if not uses:
                unused.append(row)
            elif len(uses) == 1:
                single.append(row)
            if not node["references"]:
                # A shared literal in different cascade scopes has no common owner.
                groups[node["file"], node["parent"], value, node["important"]].append(row)
        return {
            "tokens": len(self.definitions),
            "duplicates": [
                {"value": value, "members": members}
                for (_, _, value, _), members in groups.items()
                if len(members) > 1
            ],
            "unreferenced": unused,
            "single_use": single,
        }

    def impact(self, name):
        """Find a shortest path to each reachable declaration, including fallbacks."""
        if name not in self.definitions and name not in self.consumers:
            raise ValueError(f"Unknown CSS token {name}")
        queue = deque([(name,)])
        seen = {name}
        found = {}
        while queue:
            path = queue.popleft()
            for index in self.consumers.get(path[-1], ()):
                node = self.nodes[index]
                found.setdefault(index, dict(node, via=path))
                prop = node["property"]
                if prop.startswith("--") and prop not in seen:
                    queue.append((*path, prop))
                    seen.add(prop)
        return {
            "token": name,
            "definitions": [self.nodes[i] for i in self.definitions.get(name, ())],
            "consumers": list(found.values()),
        }

    def snapshot(self):
        """Compare authored definitions independently of line number and incidental formatting."""
        return {
            name: [
                [d["file"], list(d["selectors"]), list(d["conditions"]), d["value"], d["important"]]
                for d in (self.nodes[i] for i in ids)
            ]
            for name, ids in self.definitions.items()
        }

    def summary(self, changes):
        """Bound report size even for high fan-out tokens."""
        impact = []
        for name in sorted(changes):
            rows = self.impact(name)["consumers"] if name in self.consumers else []
            impact.append(
                {
                    "name": name,
                    "definitions": [self.nodes[i]["at"] for i in self.definitions.get(name, ())],
                    "consumers": len(rows),
                    "examples": [
                        {
                            "at": r["at"],
                            "via": r["via"],
                            "property": r["property"],
                            "selectors": r["selectors"],
                            "conditions": r["conditions"],
                        }
                        for r in rows[:5]
                    ],
                }
            )
        return {"files": len(self.files), "tokens": len(self.definitions), "impact": impact}

    def replace(self, name, value, *, at=None):
        """Create a new IR by editing one unambiguous source definition."""
        self.check()
        validate_value(name, value)
        choices = self.impact(name)["definitions"]
        matches = [d for d in choices if at is None or d["at"] == at]
        if len(matches) != 1 or "span" not in matches[0]:
            raise ValueError(f"Select one editable {name} with --at FILE:LINE:COLUMN from --impact")
        target = matches[0]
        return self.edit({target["id"]: value})

    def edit(self, edits):
        """Apply all edits against the same snapshot, from right to left in each source."""
        self.check()
        if not edits:
            return self
        by_file = defaultdict(list)
        for index, value in edits.items():
            if type(index) is not int or not 0 <= index < len(self.nodes):
                raise ValueError("Unknown declaration")
            node = self.nodes[index]
            if "span" not in node or not node["property"].startswith("--"):
                raise ValueError("Expected an editable custom property")
            validate_value(node["property"], value)
            by_file[node["file"]].append((*node["span"], value))
        sources = self._sources.copy()
        for file, replacements in by_file.items():
            text = sources[file]
            for left, right, value in sorted(replacements, reverse=True):
                text = text[:left] + value + text[right:]
            sources[file] = text
        changed = Stylesheet(sources)
        changed.check()
        if len(self.nodes) != len(changed.nodes):
            raise ValueError("Replacement changed CSS structure")
        for index in edits:
            changed._check_cycle(changed.nodes[index])
        return changed

    def _check_cycle(self, row):
        name = row["property"]
        # Restrict cycle checks to one block. Aliases in unrelated themes can
        # legitimately point in opposite directions.
        pending = [ref["name"] for ref in row["references"]]
        visited = set()
        while pending:
            dependency = pending.pop()
            if dependency == name:
                raise ValueError(f"CSS dependency cycle in {name}")
            if dependency in visited:
                continue
            visited.add(dependency)
            for i in self.definitions.get(dependency, ()):
                definition = self.nodes[i]
                if definition["parent"] == row["parent"]:
                    pending.extend(ref["name"] for ref in definition["references"])

    def check(self):
        if self.errors:
            raise ValueError("\n".join(self.errors))

    def compile(self):
        """Emit each standalone stylesheet without merging files or rearranging imports."""
        self.check()
        return {file: self._sources[file] for file in self.files}


def load(root, *, include=()):
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Expected a regular project directory")
    paths = sorted(set(map(Path, include or _configured_sources(root)))) or [Path(".")]
    return Stylesheet(_sources(root, paths))


def run(args):
    try:
        sheet = load(args.path, include=args.include)
        if args.change is not None:
            if not (args.output or args.json or args.impact):
                raise ValueError("Use --output, --impact or --json to inspect the edit")
            name, _, value = args.change.partition("=")
            sheet = sheet.replace(name, value, at=args.at)
        elif args.at:
            raise ValueError("--at requires --set")
        if args.output:
            files = sheet.compile()
            args.output.mkdir(parents=True, exist_ok=False)
            for file, text in files.items():
                path = args.output / file
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(text.encode())
        if args.sprawl and args.impact:
            raise ValueError("Choose --sprawl or --impact")
        report = sheet.report()
        if args.sprawl:
            report = dict(format="plume.css.sprawl/1", errors=sheet.errors, **sheet.sprawl())
        elif args.impact:
            report = dict(format="plume.css.impact/1", errors=sheet.errors, **sheet.impact(args.impact))
        if args.json:
            print(json.dumps(report, ensure_ascii=False))
        elif args.sprawl:
            for group in report["duplicates"]:
                print("Shared value", group["value"], *(m["name"] for m in group["members"]))
            for key in ("unreferenced", "single_use"):
                for token in report[key]:
                    print(key, token["at"], token["name"])
        elif args.impact:
            for row in report["definitions"] + report["consumers"]:
                trail = " → ".join((*row.get("via", ()), row["property"]))
                context = " ".join((*row["conditions"], *row["selectors"]))
                print(f"{row['at']}  {context}  {trail} = {row['value']}")
        else:
            print(
                f"{len(sheet.files)} stylesheets, {len(sheet.nodes)} nodes, {len(sheet.definitions)} tokens"
            )
        if not args.json:
            for error in sheet.errors:
                print(error, file=sys.stderr)
        return int(bool(sheet.errors))
    except (ValueError, OSError, RecursionError) as exc:
        print(exc, file=sys.stderr)
        return 2

"""Infer physical column dependencies from local schema declarations and SQL tokens."""

import ast
import re
from collections import defaultdict

_CREATE = re.compile(
    r"\bCREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[\"\x60\[]?(\w+)[\"\x60\]]?\s*\(",
    re.I,
)
_ADD = re.compile(r"\bALTER\s+TABLE\s+(\w+)\s+ADD\s+(?:COLUMN\s+)?(\w+)", re.I)
_NAME = re.compile(r"[a-zA-Z_]\w*")
_STOP = set(
    "ON USING WHERE SET VALUES SELECT LEFT RIGHT INNER OUTER CROSS JOIN GROUP ORDER HAVING UNION EXCEPT INTERSECT LIMIT RETURNING WINDOW INDEXED NOT FULL".lower().split()
)


_CATALOG = ("type", "name", "tbl_name", "rootpage", "sql")


class Schema(dict):
    """Only keep keys on which every observed declaration agrees."""

    def __init__(self):
        super().__init__()
        self.primary = {}


def _definitions(text, token):
    depth = 0
    part = []
    for match in token.finditer(text):
        word = match[0]
        if word.startswith(("--", "/*")):
            continue
        if not depth and word in {",", ")"}:
            if part:
                yield part
            if word == ")":
                return
            part = []
            continue
        depth += (word == "(") - (word == ")")
        part.append(word)


def _definition(text, token):
    fields = []
    key = ()
    for part in _definitions(text, token):
        name = part[0].strip('"`[]')
        words = [t.lower() for t in part]
        if words[0] == "constraint":
            words = words[2:]
        if words[:3] == ["primary", "key", "("] and ")" in words:
            names = words[3 : words.index(")")]
            if names and all(t == "," for t in names[1::2]):
                key = tuple(t.strip('"`[]') for t in names[::2])
        elif _NAME.fullmatch(name) and part[0].lower() not in {
            "constraint",
            "unique",
            "primary",
            "foreign",
            "check",
        }:
            fields.append(name)
            if any(
                words[i : i + 2] == ["primary", "key"] for i in range(1, len(words))
            ):
                key = (name.lower(),)
    return tuple(fields), key


def _loop_names(loop, dictionaries):
    target = loop.target
    seq = loop.iter
    if isinstance(target, ast.Tuple) and target.elts:
        target = target.elts[0]
    if not isinstance(target, ast.Name):
        return
    if (
        isinstance(seq, ast.Call)
        and isinstance(seq.func, ast.Attribute)
        and seq.func.attr == "items"
        and isinstance(seq.func.value, ast.Name)
    ):
        seq = dictionaries.get(seq.func.value.id)
    if isinstance(seq, ast.Dict):
        seq = seq.keys
    elif isinstance(seq, (ast.Tuple, ast.List)):
        seq = seq.elts
    else:
        return
    for item in seq:
        if isinstance(item, ast.Tuple) and item.elts:
            item = item.elts[0]
        if (
            isinstance(item, ast.Constant)
            and isinstance(item.value, str)
            and _NAME.fullmatch(item.value)
        ):
            yield target.id, item.value


def schema(trees, records, token):
    """Read DDL literals and additive migrations. Decline conflicting definitions."""
    declarations = defaultdict(set)
    added = defaultdict(list)
    keys = defaultdict(set)
    for rel, tree in trees.items():
        dictionaries = {
            s.targets[0].id: s.value
            for s in tree.body
            if isinstance(s, ast.Assign)
            and isinstance(s.targets[0], ast.Name)
            and isinstance(s.value, ast.Dict)
        }
        loops = []
        fragments = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.JoinedStr):
                fragments.update(node.values)
            if node in fragments:
                continue
            if isinstance(node, ast.For):
                loops.append(node)
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                text = node.value
                if "table" not in text.lower():
                    continue
                texts = [text]
            elif (
                isinstance(node, ast.JoinedStr)
                and node.values
                and isinstance(node.values[0], ast.Constant)
            ):
                start = node.values[0].value.lstrip().lower()
                if not start.startswith(("create table", "alter table")):
                    continue
                envs = [{}]
                if start.startswith("alter"):
                    envs = [
                        {name: value}
                        for loop in loops
                        if loop.lineno < node.lineno <= loop.end_lineno
                        for name, value in _loop_names(loop, dictionaries)
                    ]
                elif any(
                    isinstance(v, ast.FormattedValue)
                    and isinstance(v.value, ast.Attribute)
                    for v in node.values
                ):
                    envs = list(records.get(rel, {}).values())
                texts = [
                    "".join(
                        v.value
                        if isinstance(v, ast.Constant)
                        else env.get(
                            getattr(v.value, "attr", getattr(v.value, "id", None)), "?"
                        )
                        for v in node.values
                    )
                    for env in envs
                ]
            else:
                continue
            for text in texts:
                for match in _CREATE.finditer(text):
                    fields, key = _definition(text[match.end() :], token)
                    keys[match[1]].add(key)
                    if fields:
                        declarations[match[1]].add(fields)
                for match in _ADD.finditer(text):
                    added[match[1]].append(match[2])
    result = Schema()
    for name, choices in declarations.items():
        if len(choices) == 1:
            result[name] = tuple(dict.fromkeys((*next(iter(choices)), *added[name])))
            if len(keys[name]) == 1 and (key := next(iter(keys[name]))):
                result.primary[name] = key
    return result


def columns(op, tokens, schema, write, start, declarations=()):
    """Resolve identifiers within SELECT scopes. Keep unknown projections open."""
    if not op.reads and not op.writes:
        return op
    tokens = [s.strip('"\x60[]').lower() for s in tokens]
    tables = {name.lower(): name for name in (*op.reads, *op.writes)}
    fields = {
        t: {
            f.lower(): f
            for f in (
                _CATALOG
                if t.lower() in {"sqlite_master", "sqlite_schema"}
                else schema.get(t, ())
            )
        }
        for t in tables.values()
    }
    reads = set()
    writes = set()
    skip = set(declarations)
    merged = set()
    unknown = False
    target = op.writes[0] if op.writes else None
    parents = {}
    scopes = []
    regions = defaultdict(dict)
    sources = defaultdict(set)
    stack = []
    scope = 0
    depth = []
    for i, t in enumerate(tokens):
        if t == "(":
            stack.append(scope)
            if tokens[i + 1] in {"select", "with", "values"}:
                parents[i + 1] = scope
                scope = i + 1
        elif t == ")" and stack:
            scope = stack.pop()
        if (
            t == "select"
            and i != start
            and (
                tokens[i - 1] in {"union", "except", "intersect"}
                or tokens[i - 2 : i] == ["union", "all"]
                or (target and i > start and not stack)
            )
        ):
            if scope in parents:
                parents[i] = parents[scope]
            scope = i
        if t in {"returning", "conflict"} and target and not stack:
            scope = 0
        scopes.append(scope)
        depth.append(len(stack))
        if i == write or (
            i
            and tokens[i - 1] in {"from", "join", "."}
            and t in tables
            and (tokens[i - 1] != "." or (i >= 3 and tokens[i - 3] in {"from", "join"}))
        ):
            name = tables.get(t)
            if not name:
                continue
            skip.add(i)
            regions[scope][t] = name
            sources[scope].add(name)
            j = i + 1 + (tokens[i + 1] == "as")
            if (
                j < len(tokens)
                and _NAME.fullmatch(tokens[j])
                and tokens[j] not in _STOP
            ):
                regions[scope][tokens[j]] = name
                skip.add(j)
    # SQLite's USING merges the two columns for unqualified references.
    # Only collapse a pair when both inputs are known in this scope.
    for i, t in enumerate(tokens[:-2]):
        if t != "using" or tokens[i + 1] != "(":
            continue
        scope = scopes[i]
        pair = sources[scope]
        for j in range(i + 2, len(tokens)):
            if tokens[j] == ")":
                break
            if tokens[j] == ",":
                continue
            if len(pair) == 2 and all(tokens[j] in fields[n] for n in pair):
                merged.add((scope, tokens[j]))
            else:
                unknown = True
    if target and write is not None:
        if op.action in {"insert", "replace"}:
            if tokens[write + 1] == "(":
                for j in range(write + 2, len(tokens)):
                    if tokens[j] == ")":
                        break
                    skip.add(j)
                    if _NAME.fullmatch(tokens[j]):
                        writes.add(target + "." + tokens[j])
            elif fields[target]:
                writes.update(target + "." + f for f in fields[target].values())
            else:
                unknown = True
        active = False
        for i in range(write + 1, len(tokens) - 2):
            if depth[i] != depth[write]:
                continue
            if tokens[i] in {"where", "returning", "from"}:
                active = False
            if tokens[i] == "set":
                active = True
            if active and tokens[i] in {"set", ","}:
                if tokens[i + 2] == "=" and _NAME.fullmatch(tokens[i + 1]):
                    writes.add(target + "." + tokens[i + 1])
                    skip.add(i + 1)
                else:
                    unknown = True
            if tokens[i] == "conflict" and tokens[i + 1] == "(":
                for j in range(i + 2, len(tokens)):
                    if tokens[j] == ")":
                        break
                    if tokens[j] in fields[target]:
                        reads.add(target + "." + fields[target][tokens[j]])
                    skip.add(j)
    for i, t in enumerate(tokens[:-2]):
        if (
            i in skip
            or not t
            or tokens[i + 1] in {"(", "."}
            or tokens[i - 1] in {":", "@", "$", "as"}
        ):
            continue
        if t != "*" and not _NAME.fullmatch(t):
            continue
        scope = scopes[i]
        if tokens[i - 1] == ".":
            parent = tokens[i - 2]
            if parent == "excluded":
                continue
            while parent not in regions[scope] and scope in parents:
                scope = parents[scope]
            candidates = {regions[scope][parent]} if parent in regions[scope] else set()
        elif t == "*":
            if tokens[i - 1] not in {"select", ",", "distinct", "all", "returning"}:
                continue
            candidates = sources[scope]
        else:
            while True:
                candidates = {
                    name for name in sources[scope] if t in fields[name] or t == "rowid"
                }
                if candidates or scope not in parents:
                    break
                scope = parents[scope]
            if len(candidates) > 1 and (scope, t) not in merged:
                unknown = True
                continue
        for name in candidates:
            if t == "*":
                if not fields[name]:
                    unknown = True
                reads.update(name + "." + f for f in fields[name].values())
            elif t in fields[name] or t == "rowid":
                reads.add(name + "." + fields[name].get(t, t))
            elif not fields[name] and tokens[i - 1] == ".":
                reads.add(name + "." + t)
    return op._replace(
        read_columns=tuple(sorted(reads)),
        write_columns=tuple(sorted(writes)),
        incomplete=unknown
        or op.status != "resolved"
        or any(not v for v in fields.values()),
    )

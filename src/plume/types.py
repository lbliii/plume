"""The small type language used in @data.

    str  int  float  bool  any
    list[T]    dict[str, T]    T?  (may be null/absent)    Name  (a record under [types.Name])

Records are plain objects with a fixed set of named fields.
"""

import re
from dataclasses import dataclass

SCALARS = ("str", "int", "float", "bool", "any")


@dataclass(frozen=True, slots=True)
class Scalar:
    name: str


@dataclass(frozen=True, slots=True)
class ListOf:
    item: "TypeRef"


@dataclass(frozen=True, slots=True)
class DictOf:
    value: "TypeRef"


@dataclass(frozen=True, slots=True)
class RecordRef:
    name: str


@dataclass(frozen=True, slots=True)
class OptionalOf:
    inner: "TypeRef"


type TypeRef = Scalar | ListOf | DictOf | RecordRef | OptionalOf


class TypeSyntaxError(ValueError):
    pass


_TOKEN = re.compile(r"\s*([A-Za-z_][A-Za-z0-9_]*|\[|\]|,|\?)")


def _tokens(text: str) -> list[str]:
    out: list[str] = []
    pos = 0
    text = text.strip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m:
            raise TypeSyntaxError(f"unexpected character {text[pos]!r} in type {text!r}")
        out.append(m.group(1))
        pos = m.end()
        while pos < len(text) and text[pos].isspace():
            pos += 1
    return out


def parse_type(text: str) -> TypeRef:
    toks = _tokens(text)
    if not toks:
        raise TypeSyntaxError("empty type")
    pos = 0

    def peek() -> str | None:
        return toks[pos] if pos < len(toks) else None

    def take(expected: str | None = None) -> str:
        nonlocal pos
        tok = peek()
        if tok is None or (expected is not None and tok != expected):
            raise TypeSyntaxError(f"expected {expected or 'a type'} in type {text!r}")
        pos += 1
        return tok

    def parse() -> TypeRef:
        tok = take()
        node: TypeRef
        if tok == "list":
            take("[")
            node = ListOf(parse())
            take("]")
        elif tok == "dict":
            take("[")
            key = take()
            if key != "str":
                raise TypeSyntaxError(f"dict keys must be str, got {key!r} in type {text!r}")
            take(",")
            node = DictOf(parse())
            take("]")
        elif tok in SCALARS:
            node = Scalar(tok)
        elif tok[0].isupper():
            node = RecordRef(tok)
        else:
            raise TypeSyntaxError(
                f"unknown type {tok!r} in {text!r}; use str, int, float, bool, any, list[T], dict[str, T] or a record name that starts with a capital letter"
            )
        while peek() == "?":
            take("?")
            if not isinstance(node, OptionalOf):
                node = OptionalOf(node)
        return node

    result = parse()
    if pos != len(toks):
        raise TypeSyntaxError(f"unexpected {toks[pos]!r} after type in {text!r}")
    return result


def render_type(t: TypeRef) -> str:
    match t:
        case Scalar(name):
            return name
        case ListOf(item):
            return f"list[{render_type(item)}]"
        case DictOf(value):
            return f"dict[str, {render_type(value)}]"
        case RecordRef(name):
            return name
        case OptionalOf(inner):
            return f"{render_type(inner)}?"


def referenced_records(t: TypeRef) -> list[str]:
    match t:
        case RecordRef(name):
            return [name]
        case ListOf(item):
            return referenced_records(item)
        case DictOf(value):
            return referenced_records(value)
        case OptionalOf(inner):
            return referenced_records(inner)
        case _:
            return []


def check_value(value: object, t: TypeRef, records: dict[str, dict[str, TypeRef]], where: str) -> list[str]:
    """Return a list of problems ([] when value fits the type). JSON-like values only."""
    match t:
        case OptionalOf(inner):
            return [] if value is None else check_value(value, inner, records, where)
        case Scalar("any"):
            return []
        case Scalar("str"):
            return [] if isinstance(value, str) else [f"{where}: expected str, got {_kind(value)}"]
        case Scalar("bool"):
            return [] if isinstance(value, bool) else [f"{where}: expected bool, got {_kind(value)}"]
        case Scalar("int"):
            ok = isinstance(value, int) and not isinstance(value, bool)
            return [] if ok else [f"{where}: expected int, got {_kind(value)}"]
        case Scalar("float"):
            ok = isinstance(value, int | float) and not isinstance(value, bool)
            return [] if ok else [f"{where}: expected float, got {_kind(value)}"]
        case ListOf(item):
            if not isinstance(value, list):
                return [f"{where}: expected a list, got {_kind(value)}"]
            problems: list[str] = []
            for i, v in enumerate(value):
                problems += check_value(v, item, records, f"{where}[{i}]")
            return problems
        case DictOf(inner):
            if not isinstance(value, dict):
                return [f"{where}: expected an object, got {_kind(value)}"]
            problems = []
            for k, v in value.items():
                problems += check_value(v, inner, records, f"{where}[{k!r}]")
            return problems
        case RecordRef(name):
            fields = records.get(name)
            if fields is None:
                return [f"{where}: unknown record {name}"]
            if not isinstance(value, dict):
                return [f"{where}: expected a {name} object, got {_kind(value)}"]
            problems = []
            for fname, ftype in fields.items():
                if fname not in value:
                    if not isinstance(ftype, OptionalOf):
                        problems.append(f"{where}: missing field {fname!r} of {name}")
                    continue
                problems += check_value(value[fname], ftype, records, f"{where}.{fname}")
            for extra in value:
                if extra not in fields:
                    problems.append(f"{where}: {name} has no field {extra!r}")
            return problems
    return []


def _kind(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    return type(value).__name__


def fill_optional(value: object, t: TypeRef, records: dict[str, dict[str, TypeRef]]) -> object:
    """Return value with absent optional record fields set to None.

    Strict hosts (Chirp's Kida environment) raise on a missing key, so the layout always
    sees every field of a record. Call after check_value passes.
    """
    match t:
        case OptionalOf(inner):
            return None if value is None else fill_optional(value, inner, records)
        case ListOf(item) if isinstance(value, list):
            return [fill_optional(v, item, records) for v in value]
        case DictOf(inner) if isinstance(value, dict):
            return {k: fill_optional(v, inner, records) for k, v in value.items()}
        case RecordRef(name) if isinstance(value, dict) and name in records:
            return {f: fill_optional(value.get(f), ft, records) for f, ft in records[name].items()}
    return value

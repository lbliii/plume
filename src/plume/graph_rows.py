"""Primary-key candidates from SQL and optional request-local SQLite verification.

The static graph only keeps key column names and binding kinds. Runtime probes
are for trusted, isolated fixture databases with a single request in flight.
"""

import re
from dataclasses import dataclass, field
from threading import Lock

_TOKEN = re.compile(
    r"""--[^\n]*|/\*.*?\*/|'(?:[^']|'')*'|"(?:[^"]|"")*"|\x60[^\x60]*\x60|\[[^\]]*\]|[a-zA-Z_][a-zA-Z_0-9]*|\S""",
    re.S,
)

_NAME = re.compile(r"[a-zA-Z_]\w*")


def _parts(words, start, separator, stop):
    """Yield top-level expression ranges, ignoring nested function arguments."""
    depth = 0
    for i in range(start, len(words)):
        word = words[i]
        if not depth and (word == separator or word in stop):
            yield start, i
            if word in stop:
                return
            start = i + 1
        depth += (word == "(") - (word == ")")
    if not depth:
        yield start, len(words)


def _binding(raw, start, end):
    expr = raw[start:end]
    if expr == ["?"]:
        return "positional", raw[:start].count("?")
    if len(expr) == 2 and expr[0] in {":", "@", "$"} and _NAME.fullmatch(expr[1]):
        return "named", expr[1]
    if len(expr) == 1 and expr[0].startswith("'") and expr[0].endswith("'"):
        return "literal", expr[0][1:-1].replace("''", "'")
    if 0 < len(expr) <= 18 and all(t in "0123456789" for t in expr):
        return "literal", int("".join(expr))
    return None


def _selector(raw, schema, primary):
    """Require one table and a direct equality or VALUES binding per key part."""
    if len(raw) < 4:
        return None
    w = [t.lower() for t in raw]
    action = w[0]
    inserting = action == "insert"
    if w.count("select") != int(action == "select"):
        return None
    if action not in {"select", "update", "delete", "insert"}:
        return None
    if any(t in {"join", "union", "except", "intersect", "replace", ";"} for t in w):
        return None
    if any(t == "?" and w[i + 1].isdigit() for i, t in enumerate(w[:-1])):
        return None
    if "?" in w and any(t in {":", "@", "$"} for t in w):
        return None
    if inserting:
        pos = 4 if w[1:4] == ["or", "ignore", "into"] else 2
        if w[pos - 1] != "into":
            return None
    elif action == "update":
        pos = 1
        if "from" in w:
            return None
    else:
        if w.count("from") != 1:
            return None
        pos = w.index("from") + 1
    if pos >= len(w):
        return None
    if w[pos + 1 : pos + 2] == ["."]:
        return None
    table = raw[pos].strip('"`[]')
    key = primary(table)
    if not key:
        return None
    values = {}
    if inserting:
        if "values" not in w:
            return None
        i = w.index("values")
        names = [t.lower() for t in schema[table]]
        if i != pos + 1:
            if w[pos + 1] != "(" or w[i - 1] != ")":
                return None
            names = [t.strip('"`[]') for t in w[pos + 2 : i - 1 : 2]]
        if w[i + 1 : i + 2] != ["("]:
            return None
        spans = list(_parts(w, i + 2, ",", {")"}))
        if not spans or len(spans) != len(names):
            return None
        end = spans[-1][1]
        if end >= len(w) or w[end + 1 : end + 2] == [","]:
            return None
        if "conflict" in w:
            # An upsert on a different unique index can update another key.
            if w.count("conflict") != 1:
                return None
            j = w.index("conflict") + 1
            if w[j : j + 1] != ["("] or ")" not in w[j:]:
                return None
            target = tuple(t.strip('"`[]') for t in w[j + 1 : w.index(")", j) : 2])
            if target != key:
                return None
        for name, (start, end) in zip(names, spans, strict=True):
            if name in key:
                values[name] = _binding(raw, start, end)
    else:
        if (
            w.count("where") != 1
            or "or" in w
            or "between" in w
            or "case" in w[w.index("where") :]
        ):
            return None
        where = w.index("where")
        if action == "select" and "," in w[pos:where]:
            return None
        if action == "update" and "set" not in w[:where]:
            return None
        stop = {"order", "group", "having", "limit", "returning", "window"}
        for start, end in _parts(w, where + 1, "and", stop):
            if end - start >= 3 and w[start + 1] == "=":
                name = w[start].strip('"`[]')
                if name in key:
                    values[name] = _binding(raw, start + 2, end)
    if "set" in w:
        end = w.index("where") if "where" in w else len(w)
        for start, _ in _parts(w, w.index("set") + 1, ",", {"where", "returning"}):
            if start < end and (w[start] == "(" or w[start].strip('"`[]') in key):
                return None
    if all(values.get(name) for name in key):
        return table, key, tuple(values[name] for name in key)
    return None


@dataclass(frozen=True, slots=True)
class Row:
    """Private to the caller. Key values never enter reports or repr."""

    table: str
    key: tuple = field(repr=False)


class RequestRows:
    """One request, one disposable database, no shared or global state.

    Supply a separate idle SQLite reader. Call before() with unexpanded SQL
    and its bindings at each execute boundary. Use finish() after all writer
    connections have committed or rolled back. Only direct keyed mutations
    are checked. Preserve broader graph dependencies for everything else.
    """

    def __init__(self, reader):
        if reader.in_transaction:
            raise ValueError("Use a separate idle reader")
        self._reader = reader
        self._schema = {}
        self._primary = {}
        self._lock = Lock()
        self._before = {}
        self.read_candidates = set()
        self.unresolved = 0
        self.matched = 0

    def factory(self, *args, **kwargs):
        """Pass as sqlite3.connect(factory=probe.factory) for fixture writers."""
        import sqlite3

        probe = self

        class Cursor(sqlite3.Cursor):
            def execute(self, sql, parameters=(), /):
                probe.before(sql, parameters)
                cursor = super().execute(sql, parameters)
                with probe._lock:
                    probe.matched += max(0, cursor.rowcount)
                return cursor

            def executemany(self, sql, parameters, /):
                def observed():
                    for params in parameters:
                        probe.before(sql, params)
                        yield params

                return super().executemany(sql, observed())

            def executescript(self, script, /):
                with probe._lock:
                    probe.unresolved += 1
                return super().executescript(script)

        class Connection(sqlite3.Connection):
            def cursor(self, factory=Cursor):
                if factory is not Cursor:
                    with probe._lock:
                        probe.unresolved += 1
                return super().cursor(factory)

            def execute(self, sql, parameters=(), /):
                return self.cursor().execute(sql, parameters)

            def executemany(self, sql, parameters, /):
                return self.cursor().executemany(sql, parameters)

            def executescript(self, script, /):
                return self.cursor().executescript(script)

        with self._lock:
            if self._reader is None:
                raise RuntimeError("Probe already finished")
            expected = self._reader.execute("PRAGMA database_list").fetchone()[2]
        writer = Connection(*args, **kwargs)
        if (
            not expected
            or sqlite3.Connection.execute(writer, "PRAGMA database_list").fetchone()[2]
            != expected
        ):
            writer.close()
            raise ValueError("Probe requires the same file-backed fixture database")
        return writer

    def _key(self, table):
        # Read metadata only for the current target. Never install triggers.
        if not _NAME.fullmatch(table):
            return None
        if table not in self._schema:
            info = list(
                self._reader.execute(
                    "SELECT name,pk FROM pragma_table_info(?, 'main') ORDER BY cid",
                    (table,),
                )
            )
            self._schema[table] = tuple(name for name, _ in info)
            key = tuple(
                name.lower() for name, n in sorted(info, key=lambda p: p[1]) if n
            )
            if key and all(_NAME.fullmatch(name) for name in key):
                self._primary[table] = key
        return self._primary.get(table)

    def _lookup(self, row):
        fields = self._primary[row.table]
        where = " AND ".join(f'"{name}" = ?' for name in fields)
        columns = ",".join(f'"{name}"' for name in fields)
        result = self._reader.execute(
            f'SELECT {columns}, * FROM main."{row.table}" WHERE {where}', row.key
        ).fetchone()
        if result is None:
            return None
        return Row(row.table, tuple(result[: len(fields)])), tuple(
            result[len(fields) :]
        )

    def before(self, sql, parameters=()):
        """Record a possible key, never a claim that this statement succeeded."""
        with self._lock:
            if self._reader is None:
                raise RuntimeError("Probe already finished")
            raw = [
                m[0]
                for m in _TOKEN.finditer(sql.strip().removesuffix(";"))
                if not m[0].startswith(("--", "/*"))
            ]
            if not raw or raw[0].lower() in {
                "begin",
                "commit",
                "end",
                "rollback",
                "pragma",
                "savepoint",
                "release",
            }:
                return
            plan = _selector(raw, self._schema, self._key)
            if not plan:
                self.unresolved += 1
                return
            table, _, bindings = plan
            try:
                key = tuple(
                    v if kind == "literal" else parameters[v] for kind, v in bindings
                )
            except KeyError, IndexError, TypeError:
                self.unresolved += 1
                return
            if any(type(v) not in (str, int, float, bytes) for v in key):
                self.unresolved += 1
                return
            row = Row(table, key)
            if raw[0].lower() == "select":
                self.read_candidates.add(row)
            elif row not in self._before:
                self._before[row] = self._lookup(row)

    @property
    def write_candidates(self):
        with self._lock:
            return frozenset(self._before)

    def finish(self):
        """Return net direct changes. Unchanged, missing and rolled back rows vanish."""
        with self._lock:
            if self._reader is None:
                raise RuntimeError("Probe already finished")
            try:
                changed = set()
                for row, old in self._before.items():
                    new = self._lookup(row)
                    if new != old:
                        changed.update(
                            item[0] for item in (old, new) if item is not None
                        )
                return frozenset(changed)
            finally:
                self._before.clear()
                self.read_candidates.clear()
                self._reader = None

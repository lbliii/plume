"""Diagnostics: what the reader reports back to a person or an agent.

Every problem has a stable code, a line in the .plume file, and a hint that
says how to fix it. Codes:

* BNG-1xx  file structure and the @plume header
* BNG-2xx  the @data block
* BNG-3xx  the @layout block
* BNG-4xx  the @interactions block
* BNG-5xx  route trees (routes.py); BNG-760..769 Python loaders (loaders.py)
* BNG-250..253  load = ... entries in @data
* BNG-6xx  the @live block (live data subscriptions)
* BNG-7xx  the @islands block (islands.py)
* BNG-901  motion attributes (motion.py)
"""

from dataclasses import dataclass, field
from difflib import get_close_matches
from typing import Literal

type Severity = Literal["error", "warning"]


@dataclass(frozen=True, slots=True)
class Diagnostic:
    code: str
    severity: Severity
    message: str
    line: int | None = None
    hint: str | None = None

    def format(self, path: str | None = None) -> str:
        where = path or "<plume>"
        if self.line is not None:
            where = f"{where}:{self.line}"
        text = f"{where}: {self.severity} {self.code}: {self.message}"
        if self.hint:
            text += f"\n    hint: {self.hint}"
        return text


@dataclass(slots=True)
class Report:
    """An ordered list of diagnostics."""

    diagnostics: list[Diagnostic] = field(default_factory=list)

    def error(self, code: str, message: str, line: int | None = None, hint: str | None = None) -> None:
        self.diagnostics.append(Diagnostic(code, "error", message, line, hint))

    def warn(self, code: str, message: str, line: int | None = None, hint: str | None = None) -> None:
        self.diagnostics.append(Diagnostic(code, "warning", message, line, hint))

    @property
    def errors(self) -> list[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == "error"]

    @property
    def warnings(self) -> list[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def format(self, path: str | None = None) -> str:
        ordered = sorted(self.diagnostics, key=lambda d: (d.line is None, d.line or 0))
        return "\n".join(d.format(path) for d in ordered)


class PlumeError(Exception):
    """Raised when a .plume file has errors. Carries the full report."""

    def __init__(self, report: Report, path: str | None = None) -> None:
        self.report = report
        self.path = path
        super().__init__(report.format(path))


class PlumeInputError(ValueError):
    """Raised when values passed to render() do not match the @data declarations."""


class PlumeQueryError(PlumeInputError):
    """Raised when a ?name=value in the address does not fit the query input's type. Hosts answer 400."""


class PlumeNotFound(LookupError):
    """Raised when a route or a picked data entry does not exist. Hosts answer 404."""


def did_you_mean(word: str, options: list[str] | set[str] | tuple[str, ...]) -> str | None:
    match = get_close_matches(word, sorted(options), n=1, cutoff=0.6)
    return f"did you mean '{match[0]}'?" if match else None

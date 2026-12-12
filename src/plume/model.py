"""The typed structure a .plume file parses into. All frozen; nothing here renders."""

from dataclasses import dataclass, field
from pathlib import Path

from plume.types import TypeRef


@dataclass(frozen=True, slots=True)
class PageMeta:
    title: str
    lang: str = "en"
    description: str | None = None
    route: str | None = None


@dataclass(frozen=True, slots=True)
class RecordType:
    name: str
    fields: tuple[tuple[str, TypeRef], ...]
    line: int | None = None


@dataclass(frozen=True, slots=True)
class LiteralSource:
    """The value is written in the file."""

    value: object


@dataclass(frozen=True, slots=True)
class FileSource:
    """The value is read from a JSON file next to the .plume file.

    With pick, the file holds a JSON object and the value is the entry whose key is
    the value of the input named by pick (a route parameter).
    """

    path: str
    pick: tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class InputSource:
    """The host (a Chirp route, a test) supplies the value at render time."""

    has_default: bool = False
    default: object = None


type ValueSource = LiteralSource | FileSource | InputSource


@dataclass(frozen=True, slots=True)
class DataDecl:
    name: str
    type: TypeRef
    source: ValueSource
    state: bool = False
    doc: str | None = None
    line: int | None = None


@dataclass(frozen=True, slots=True)
class PostEffect:
    """Send the form or click to the server and swap one named block with the reply."""

    path: str
    replace: str
    swap: str | None = None
    reset: bool = False  # clear the form after a 2xx reply


@dataclass(frozen=True, slots=True)
class SetEffect:
    """Change a page-state value in the browser. Compiled in milestone two."""

    state: str
    to: object


@dataclass(frozen=True, slots=True)
class ToggleEffect:
    """Flip a page-state bool in the browser. Compiled in milestone two."""

    state: str


type Effect = PostEffect | SetEffect | ToggleEffect


@dataclass(frozen=True, slots=True)
class Interaction:
    name: str
    on: str
    element: str
    effect: Effect
    line: int | None = None


@dataclass(frozen=True, slots=True)
class LiveSub:
    """Keep one block current: when the app publishes to topic, re-render block with the
    payload as the data entry named data, and put it into the element with id element."""

    name: str
    topic: str  # "runs/{run_id}/status"; {name} placeholders are filled from inputs
    block: str
    element: str
    data: str
    mode: str = "replace"  # "replace" | "append"
    keep: int | None = None  # append only: how many child elements the browser keeps
    line: int | None = None


@dataclass(frozen=True, slots=True)
class Layout:
    """Kida source. first_line is the file line where source line 1 sits."""

    source: str
    first_line: int


@dataclass(frozen=True, slots=True)
class PlumeDocument:
    version: int
    meta: PageMeta
    types: tuple[RecordType, ...]
    data: tuple[DataDecl, ...]
    layout: Layout
    interactions: tuple[Interaction, ...] = ()
    path: Path | None = field(default=None, compare=False)
    live: tuple[LiveSub, ...] = ()

    def record_map(self) -> dict[str, dict[str, TypeRef]]:
        return {r.name: dict(r.fields) for r in self.types}

    def data_by_name(self) -> dict[str, DataDecl]:
        return {d.name: d for d in self.data}

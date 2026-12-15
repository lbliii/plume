"""The app's shared data folder: one read-only _data/ folder per route tree. Draft.

    store/
      _data/
        products.json        shared = "products"
        site.toml            shared = "site"
        docs/sections.json   shared = "docs/sections"
      page.plume
      products/{id}/page.plume

Rules (docs/design/shared-data-folder.md):

* The folder is _data/ at the app root, and only there. It is never a route.
* Files are .json or .toml. A page names one by its path inside _data/ without the
  extension, so a file can change format without touching the pages that read it.
* Everything loads once, when the tree loads, into an in-memory snapshot. Renders get
  copies, so nothing a render does can change what the next render sees, and Plume
  never writes to the folder.
* Live data (run status, terminal output) never comes from here. The app supplies it.
"""

import copy
import json
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from plume.diagnostics import did_you_mean

DATA_DIR = "_data"
FORMATS = (".json", ".toml")
MAX_FILE_BYTES = 8 * 1024 * 1024  # a snapshot lives in memory for the life of the app
MAX_FILES = 512
_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_REF = re.compile(r"^[a-z0-9][a-z0-9_-]*(/[a-z0-9][a-z0-9_-]*)*$")


@dataclass(frozen=True, slots=True)
class SharedIssue:
    severity: str  # "error" | "warning"
    code: str
    file: str  # relative to the app folder
    message: str
    hint: str | None = None


@dataclass(slots=True)
class SharedData:
    """A snapshot of _data/. Empty when the app has no such folder."""

    root: Path | None
    values: dict[str, object] = field(default_factory=dict, repr=False)  # "docs/sections" -> parsed value
    files: dict[str, str] = field(default_factory=dict)  # "docs/sections" -> "_data/docs/sections.json"
    broken: set[str] = field(default_factory=set)  # names whose file exists but did not load
    issues: list[SharedIssue] = field(default_factory=list)
    used: set[str] = field(default_factory=set)

    @classmethod
    def load(cls, app_root: str | Path) -> "SharedData":
        folder = Path(app_root) / DATA_DIR
        data = cls(folder if folder.is_dir() else None)
        if data.root is not None:
            data._scan()
        return data

    @classmethod
    def empty(cls) -> "SharedData":
        return cls(None)

    @property
    def names(self) -> list[str]:
        return sorted(self.files)

    def has(self, name: str) -> bool:
        return name in self.values

    def get(self, name: str) -> object:
        """A private copy of the value, so a render can never change the snapshot."""
        return copy.deepcopy(self.values[name])

    def peek(self, name: str) -> object:
        """The snapshot itself, for checks that only read. Never hand this to a template."""
        return self.values[name]

    def missing_hint(self, name: str) -> str:
        if not self.files:
            return f"create {DATA_DIR}/{name}.json at the app root"
        return did_you_mean(name, self.names) or f"shared files: {', '.join(self.names[:12])}"

    # -- loading ---------------------------------------------------------

    def _err(self, code: str, file: str, message: str, hint: str | None = None) -> None:
        self.issues.append(SharedIssue("error", code, file, message, hint))

    def _warn(self, code: str, file: str, message: str, hint: str | None = None) -> None:
        self.issues.append(SharedIssue("warning", code, file, message, hint))

    def _scan(self) -> None:
        assert self.root is not None
        if self.root.is_symlink():
            self._err("BNG-551", DATA_DIR, "the shared data folder is a symlink", "make _data/ a real folder inside the app")
            self.root = None
            return
        seen_lower: dict[str, str] = {}
        count = 0
        for dirpath, dirnames, filenames in os.walk(self.root, followlinks=False):
            here = Path(dirpath)
            rel_dir = here.relative_to(self.root).as_posix()
            prefix = "" if rel_dir == "." else rel_dir + "/"
            keep = []
            for d in sorted(dirnames):
                rel = f"{DATA_DIR}/{prefix}{d}"
                if d.startswith(".") or d == "__pycache__":
                    continue
                if (here / d).is_symlink():
                    self._warn("BNG-552", rel, "symlinked folder inside _data/ is not followed", "copy the files in")
                    continue
                if not _NAME.match(d):
                    self._err("BNG-553", rel, f"folder name {d!r} cannot be referenced", "use lowercase letters, digits, hyphens and underscores")
                    continue
                keep.append(d)
            dirnames[:] = keep
            for f in sorted(filenames):
                rel = f"{DATA_DIR}/{prefix}{f}"
                full = here / f
                if f.startswith("."):
                    continue
                if f.endswith(".plume"):
                    self._err("BNG-554", rel, "_data/ holds data, not pages or layouts", "move the file into a route folder")
                    continue
                stem, suffix = os.path.splitext(f)
                if suffix not in FORMATS:
                    self._warn("BNG-555", rel, f"{f} is not .json or .toml, so pages cannot read it", "rename it, or keep it outside _data/")
                    continue
                if full.is_symlink():
                    self._warn("BNG-552", rel, "symlinked file inside _data/ is not read", "copy the file in")
                    continue
                if not _NAME.match(stem):
                    self._err("BNG-553", rel, f"file name {f!r} cannot be referenced", "use lowercase letters, digits, hyphens and underscores, such as " + repr(re.sub(r"[^a-z0-9_-]+", "-", stem.lower()).strip("-") + suffix))
                    continue
                name = prefix + stem
                key = name.lower()
                if name in self.files:
                    self._err("BNG-556", rel, f"two files are both shared {name!r}: {self.files[name]} and {rel}", "keep one format; pages name the file without its extension")
                    self.broken.add(name)
                    self.values.pop(name, None)
                    continue
                if key in seen_lower and seen_lower[key] != name:
                    self._err("BNG-556", rel, f"{rel} and {self.files[seen_lower[key]]} differ only by case", "rename one; some filesystems treat them as the same file")
                    continue
                seen_lower[key] = name
                count += 1
                if count > MAX_FILES:
                    self._err("BNG-557", rel, f"more than {MAX_FILES} shared files", "merge small files; the whole folder is held in memory")
                    return
                self.files[name] = rel
                try:
                    size = full.stat().st_size
                    if size > MAX_FILE_BYTES:
                        raise ValueError(f"{size} bytes is over the {MAX_FILE_BYTES // (1024 * 1024)} MB limit for one shared file")
                    text = full.read_text(encoding="utf-8")
                    value = json.loads(text) if suffix == ".json" else tomllib.loads(text)
                except (OSError, UnicodeDecodeError, ValueError) as e:  # JSONDecodeError and TOMLDecodeError are ValueErrors
                    self._err("BNG-558", rel, f"cannot read shared file: {e}", "fix the file; every page that reads it fails until then")
                    self.broken.add(name)
                    continue
                if name not in self.broken:
                    self.values[name] = value

    def unused_issues(self) -> list[SharedIssue]:
        return [
            SharedIssue("warning", "BNG-559", self.files[n], f"shared {n!r} is not read by any page or layout", "remove it, or read it with shared = " + repr(n))
            for n in self.names
            if n not in self.used and n not in self.broken
        ]


def ref_problem(ref: str) -> str | None:
    """Why a shared = "..." reference is badly written, or None."""
    if ref.startswith("/") or ".." in ref.split("/"):
        return f"shared {ref!r} must be a path inside _data/, such as \"products\" or \"docs/sections\""
    if ref.endswith(FORMATS):
        return f"shared {ref!r} names the file without its extension: write {ref.rsplit('.', 1)[0]!r}"
    if not _REF.match(ref):
        return f"shared {ref!r} is not a valid name; use lowercase letters, digits, hyphens and underscores, with / between folders"
    return None


__all__ = ["DATA_DIR", "SharedData", "SharedIssue", "ref_problem"]

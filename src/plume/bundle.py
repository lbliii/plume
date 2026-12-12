"""Packaging a Plume app inside a frozen desktop bundle (PyInstaller). See docs/design/frozen-bundle-packaging.md.

Three jobs, all read-only:

* plan(root) lists every file a frozen app must carry (pages, layouts, components, data,
  loaders, assets), the modules PyInstaller cannot see, and every http(s) asset that
  would fail offline. plan(...).pyinstaller_args() turns that into command-line flags.
* resolve_root(path) says where the app folder is at run time: the path itself on a
  developer machine, the bundle's own copy inside a frozen app. It never reads outside
  the bundle when frozen.
* verify_tree(tree) runs at start-up in a frozen app and raises PlumeBundleError, naming
  the missing file, instead of serving a blank page.

Nothing here imports Chirp, PyInstaller or Perch.
"""

from __future__ import annotations

import ast
import importlib.util
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from plume.routes import RouteTree

KINDS = ("page", "layout", "component", "data", "loader", "asset")
MAX_FILES = 5000
MAX_FILE_BYTES = 64 * 1024 * 1024
PAGE_FILE = "page.plume"
LAYOUT_FILE = "_layout.plume"
COMPONENTS_DIR = "_components"
DATA_DIR = "_data"
_SKIP_NAMES = frozenset({".DS_Store", "Thumbs.db", "__pycache__", "node_modules"})
_SKIP_SUFFIXES = (".pyc", ".pyo", "~", ".swp", ".swo", ".tmp")
_DATA_SUFFIXES = (".json", ".toml")


class PlumeBundleError(RuntimeError):
    """The app cannot run from this bundle. The message names the file or folder and the fix."""


class PlumeBundleWarning(UserWarning):
    """The app runs from this bundle, but part of it will not work offline."""


# -- frozen detection and paths ---------------------------------------------


def bundle_root() -> Path | None:
    """The folder a frozen app unpacks into (sys._MEIPASS), or None when not frozen."""
    if not getattr(sys, "frozen", False):
        return None
    base = getattr(sys, "_MEIPASS", None)
    return Path(base).resolve() if base else None


def is_frozen() -> bool:
    return bundle_root() is not None


def resolve_root(path: str | Path) -> Path:
    """Where the app folder lives right now.

    Not frozen: the path as given. Frozen: the folder inside the bundle. A relative path
    is read from the bundle root, and an absolute path inside the bundle is kept. An
    absolute path outside it (the build machine's) maps to the bundle folder with the same
    name, which is where Perch puts a resource that sits outside the project. The build
    machine's own copy is never used. Raises PlumeBundleError when none is a folder.
    """
    given = Path(path)
    base = bundle_root()
    if base is None:
        return given
    tried: list[Path] = []
    if given.is_absolute():
        resolved = given.resolve()
        if resolved.is_relative_to(base):
            tried.append(resolved)
        tried.append(base / given.name)
    else:
        tried.append(base / given)
    for candidate in tried:
        if candidate.is_dir():
            return candidate
    raise PlumeBundleError(
        f"The app folder {str(path)!r} is not in this bundle. Looked in: "
        + ", ".join(str(t) for t in tried)
        + ". Name the folder as a resource when you build, for example resources = ["
        + repr(given.name)
        + "] under [tool.perch], or add it with --add-data."
    )


# -- planning ----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BundleFile:
    path: str  # relative to the app folder, forward slashes
    kind: str  # one of KINDS
    size: int


@dataclass(frozen=True, slots=True)
class ExternalRef:
    """An http(s) asset a page loads. It fails offline, so a desktop app must not use one."""

    file: str
    line: int
    url: str
    tag: str  # "script" | "link" | "img" | "css" | ...


@dataclass(frozen=True, slots=True)
class BundlePlan:
    root: Path
    dest: str  # folder name inside the bundle
    files: tuple[BundleFile, ...]
    hidden_imports: tuple[str, ...]
    missing_modules: tuple[str, ...]
    external: tuple[ExternalRef, ...]
    skipped: tuple[str, ...] = ()
    warnings: tuple[str, ...] = field(default=())

    @property
    def kinds(self) -> dict[str, int]:
        counts = dict.fromkeys(KINDS, 0)
        for f in self.files:
            counts[f.kind] += 1
        return counts

    def data_files(self) -> tuple[tuple[str, str], ...]:
        """(source file, destination folder inside the bundle) for every file, as PyInstaller's datas."""
        out = []
        for f in self.files:
            parent = PurePosixPath(self.dest) / PurePosixPath(f.path).parent
            out.append((str(self.root / f.path), parent.as_posix()))
        return tuple(out)

    def pyinstaller_args(self) -> list[str]:
        """Flags for a plain PyInstaller build: the app folder, Plume's own data and modules, loader imports."""
        args = ["--collect-data", "plume", "--collect-submodules", "plume"]
        for source, dest in self.data_files():
            args += ["--add-data", f"{source}:{dest}"]
        for name in self.hidden_imports:
            args += ["--hidden-import", name]
        return args

    def format(self) -> str:
        lines = [f"plume bundle: {self.root} -> {self.dest}/", "files:"]
        lines += [f"  {kind}: {n}" for kind, n in self.kinds.items() if n]
        if self.hidden_imports:
            lines.append("hidden imports (from loaders): " + ", ".join(self.hidden_imports))
        lines += [f"warning: {w}" for w in self.warnings]
        lines += [f"external asset: {r.file}:{r.line} {r.tag} {r.url}" for r in self.external]
        return "\n".join(lines)


def classify(rel: str) -> str | None:
    """The kind of one file by its path inside the app folder, or None for files a bundle skips."""
    parts = PurePosixPath(rel).parts
    name = parts[-1]
    if name in _SKIP_NAMES or name.endswith(_SKIP_SUFFIXES):
        return None
    if any(p.startswith(".") or p in _SKIP_NAMES for p in parts):
        return None
    if name == LAYOUT_FILE:
        return "layout"
    if name.endswith(".plume"):
        return "component" if COMPONENTS_DIR in parts[:-1] else "page"
    if name.endswith(".py"):
        return "loader"
    if name.endswith(_DATA_SUFFIXES):
        return "data"
    return "asset"


def plan(root: str | Path, *, dest: str | None = None) -> BundlePlan:
    """Read the app folder and list what a frozen app needs. Writes nothing."""
    base = Path(root).resolve()
    if not base.is_dir():
        raise PlumeBundleError(f"{root} is not a folder, so there is nothing to bundle.")
    found: list[BundleFile] = []
    skipped: list[str] = []
    warnings: list[str] = []
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        here = Path(dirpath)
        dirnames[:] = sorted(d for d in dirnames if not (here / d).is_symlink())
        for name in sorted(filenames):
            full = here / name
            rel = full.relative_to(base).as_posix()
            kind = classify(rel)
            if kind is None:
                skipped.append(rel)
                continue
            if full.is_symlink():
                skipped.append(rel)
                warnings.append(f"{rel} is a symlink and is not bundled; copy the file in")
                continue
            size = full.stat().st_size
            if size > MAX_FILE_BYTES:
                raise PlumeBundleError(f"{rel} is {size} bytes, over the {MAX_FILE_BYTES} byte limit for one bundled file.")
            found.append(BundleFile(rel, kind, size))
            if len(found) > MAX_FILES:
                raise PlumeBundleError(f"More than {MAX_FILES} files under {base}. Point at the app folder, not a parent.")
    if not any(f.kind == "page" for f in found):
        raise PlumeBundleError(f"{base} has no page.plume, so it is not a Plume app folder.")
    hidden, missing = _loader_imports(base, [f for f in found if f.kind == "loader"])
    external = _external_refs(base, found)
    return BundlePlan(
        root=base,
        dest=dest or base.name,
        files=tuple(found),
        hidden_imports=hidden,
        missing_modules=missing,
        external=external,
        skipped=tuple(skipped),
        warnings=tuple(warnings),
    )


# -- loader imports ------------------------------------------------------------


def _loader_imports(base: Path, loaders: list[BundleFile]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Modules the app's .py files import. PyInstaller never sees them, because they ship as data."""
    local = {PurePosixPath(f.path).stem for f in loaders}
    names: set[str] = set()
    for f in loaders:
        try:
            tree = ast.parse((base / f.path).read_text(encoding="utf-8"), filename=f.path)
        except (SyntaxError, UnicodeDecodeError) as e:
            raise PlumeBundleError(f"{f.path} is not valid Python, so its imports cannot be bundled: {e}") from e
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names.add(node.module)
    found: list[str] = []
    missing: list[str] = []
    for name in sorted(names):
        top = name.split(".")[0]
        if top in local:
            continue
        try:
            ok = importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            ok = False
        (found if ok else missing).append(name)
    return tuple(found), tuple(missing)


# -- external assets -------------------------------------------------------------

_EXTERNAL_TAG = re.compile(
    r"""<(?P<tag>script|link|img|iframe|source|video|audio|embed|image)\b[^>]*?\b(?:src|href|srcset|poster)\s*=\s*["']\s*(?P<url>(?:https?:)?//[^"'\s]+)""",
    re.I,
)
_EXTERNAL_CSS = re.compile(r"""(?:@import\s+(?:url\(\s*)?|url\(\s*)["']?(?P<url>(?:https?:)?//[^"')\s]+)""", re.I)
_TEXT_ASSETS = (".plume", ".css", ".js", ".html", ".svg")


def _external_refs(base: Path, files: list[BundleFile]) -> tuple[ExternalRef, ...]:
    out: list[ExternalRef] = []
    for f in files:
        if not f.path.endswith(_TEXT_ASSETS) or f.size > 8 * 1024 * 1024:
            continue
        try:
            text = (base / f.path).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for m in _EXTERNAL_TAG.finditer(text):
            if m.group("tag").lower() == "link" and not _is_asset_link(m.group(0)):
                continue
            out.append(ExternalRef(f.path, text.count("\n", 0, m.start()) + 1, m.group("url"), m.group("tag").lower()))
        for m in _EXTERNAL_CSS.finditer(text):
            out.append(ExternalRef(f.path, text.count("\n", 0, m.start()) + 1, m.group("url"), "css"))
    return tuple(out)


def _is_asset_link(tag_text: str) -> bool:
    """A <link> that loads something (stylesheet, icon, preload, font), not a canonical or alternate address."""
    rel = re.search(r"""\brel\s*=\s*["']([^"']*)["']""", tag_text, re.I)
    if rel is None:
        return True
    words = set(rel.group(1).lower().split())
    return bool(words & {"stylesheet", "icon", "preload", "modulepreload", "prefetch", "manifest", "apple-touch-icon", "preconnect"})


# -- start-up check -----------------------------------------------------------


def referenced_files(tree: RouteTree) -> list[Path]:
    """Every data file the loaded pages say they read, as paths on disk."""
    from plume.model import FileSource

    seen: dict[Path, None] = {}
    analyses = getattr(tree, "_analyses", {})
    for rel, analysis in analyses.items():
        doc = getattr(analysis, "document", None)
        if doc is None:
            continue
        folder = (tree.root / rel).parent
        for decl in doc.data:
            if isinstance(decl.source, FileSource):
                seen.setdefault(folder / decl.source.path)
    return list(seen)


def verify_tree(tree: RouteTree) -> None:
    """Fail loudly at start-up when a frozen app is missing something. Does nothing on a developer machine.

    Checks, in order: the folder exists, the tree loaded with no errors, and every data
    file a page names is present. Warns (PlumeBundleWarning) about http(s) assets.
    """
    if not is_frozen():
        return
    problems: list[str] = []
    root = tree.root
    if not root.is_dir():
        raise PlumeBundleError(f"The app folder {root} is not in this bundle.")
    for issue in getattr(tree, "issues", []):
        if issue.severity == "error":
            problems.append(issue.format())
    for path in referenced_files(tree):
        if not path.is_file():
            problems.append(f"{path.relative_to(root).as_posix()}: a page reads this data file and it is not in the bundle")
    if problems:
        shown = "\n  ".join(problems[:10])
        more = f"\n  ... and {len(problems) - 10} more" if len(problems) > 10 else ""
        raise PlumeBundleError(
            f"This bundle cannot serve {root.name!r}: {len(problems)} problem(s) at start-up.\n  {shown}{more}\n"
            "Rebuild so the whole app folder is a bundled resource (plume bundle DIR lists what is needed)."
        )
    try:
        found = plan(root).external
    except PlumeBundleError:
        found = ()
    if found:
        import warnings

        first = found[0]
        warnings.warn(
            f"{len(found)} page asset(s) load from the network and will fail offline, first {first.url} in {first.file}:{first.line}",
            PlumeBundleWarning,
            stacklevel=2,
        )

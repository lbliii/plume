"""PyInstaller integration for Plume.

Plume registers this directory through the pyinstaller40 hook-dirs entry point, so a frozen
app that imports plume carries Plume's own modules and data files (the browser scripts the
form, navigation and island features ship) without extra command-line flags. The app's own
folder is a separate resource: see plume.bundle.plan and docs/design/frozen-bundle-packaging.md.
"""

from __future__ import annotations

from pathlib import Path

__all__ = ["get_hook_dirs"]


def get_hook_dirs() -> list[str]:
    """Return the directories that hold Plume's PyInstaller hooks."""
    return [str(Path(__file__).resolve().parent)]

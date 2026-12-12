"""Collect Plume for a frozen app.

Everything comes from the installed package, not from a list: every submodule (some are
imported only when a feature is used) and every non-Python file in the package (browser
scripts read through importlib.resources).
"""

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

datas = copy_metadata("plume-pages") + collect_data_files("plume")
hiddenimports = collect_submodules("plume", on_error="ignore")

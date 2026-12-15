"""Plume: one file holds a page's data, layout and interactions."""

from plume.diagnostics import PlumeError, PlumeInputError, Diagnostic, Report
from plume.model import PlumeDocument
from plume.page import Analysis, Page, analyze

__all__ = [
    "Analysis",
    "PlumeDocument",
    "PlumeError",
    "PlumeInputError",
    "Diagnostic",
    "Page",
    "Report",
    "analyze",
]
__version__ = "0.3.0.dev0"

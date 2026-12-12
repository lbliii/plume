"""Bangle: one file holds a page's data, layout and interactions."""

from bangle.diagnostics import BangleError, BangleInputError, Diagnostic, Report
from bangle.model import BangleDocument
from bangle.page import Analysis, Page, analyze

__all__ = [
    "Analysis",
    "BangleDocument",
    "BangleError",
    "BangleInputError",
    "Diagnostic",
    "Page",
    "Report",
    "analyze",
]
__version__ = "0.0.1"

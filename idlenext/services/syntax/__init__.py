"""Syntax highlighting services."""

from idlenext.services.syntax.themes import Theme, THEMES, get_theme
from idlenext.services.syntax.highlighter import SyntaxHighlighter

__all__ = ["Theme", "THEMES", "get_theme", "SyntaxHighlighter"]

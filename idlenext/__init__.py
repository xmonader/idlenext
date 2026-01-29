"""
IdleNext - A modern, beginner-friendly Python IDE built with Tkinter.

IdleNext is designed as an improved alternative to Python IDLE, featuring:
- Syntax highlighting with multiple themes
- Code completion (with optional Jedi support)
- Integrated debugger
- Multi-file project support
- Python REPL shell
"""

__version__ = "0.1.0"
__author__ = "IdleNext Contributors"

from idlenext.app import IdleNextApp

__all__ = ["IdleNextApp", "__version__"]

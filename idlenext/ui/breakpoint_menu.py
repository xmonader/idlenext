"""Context menu for a breakpoint (gutter and breakpoint list share it)."""

import os
import tkinter as tk
from typing import Callable, Optional

from idlenext.services.debugger.breakpoints import BreakpointManager

# ask_condition(filepath, line, current, on_ok) shows the condition editor.
AskCondition = Callable[[str, int, Optional[str], Callable[[Optional[str]], None]], None]


def populate_breakpoint_menu(menu: tk.Menu, manager: BreakpointManager, filepath: str,
                             line: int, ask_condition: AskCondition) -> None:
    """Fill ``menu`` with the actions that apply to filepath:line."""
    menu.delete(0, "end")
    bp = manager.get(filepath, line)
    if bp is None:
        menu.add_command(label="Add breakpoint",
                         command=lambda: manager.add(filepath, line))
        menu.add_command(
            label="Add conditional breakpoint\u2026",
            command=lambda: ask_condition(
                filepath, line, None, lambda cond: manager.add(filepath, line, cond)))
        return
    menu.add_command(
        label="Edit condition\u2026",
        command=lambda: ask_condition(
            filepath, line, bp.condition,
            lambda cond: manager.set_condition(filepath, line, cond)))
    menu.add_command(
        label="Disable breakpoint" if bp.enabled else "Enable breakpoint",
        command=lambda: manager.enable(filepath, line, not bp.enabled))
    menu.add_command(label="Remove breakpoint",
                     command=lambda: manager.remove(filepath, line))


def location(filepath: str, line: int) -> str:
    return f"{os.path.basename(filepath) or filepath}:{line}"

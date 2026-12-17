"""Dialog for editing a breakpoint's condition."""

import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from idlenext.ui import design
from idlenext.ui.widgets import Dialog


class BreakpointConditionDialog(Dialog):
    """Ask for a Python expression; the breakpoint stops only when it is true."""

    def __init__(self, parent, location: str, current: Optional[str],
                 on_ok: Callable[[Optional[str]], None]):
        """``on_ok`` gets the expression, or None when the field was left empty."""
        super().__init__(parent, "Breakpoint condition")
        self._on_ok = on_ok
        body = self.body
        body.columnconfigure(0, weight=1)
        ttk.Label(body, text=f"Stop at {location} only when this is true",
                  style="DialogMuted.TLabel").grid(row=0, column=0, sticky="w")
        self.cond_var = tk.StringVar(master=self, value=current or "")
        self.entry = ttk.Entry(body, textvariable=self.cond_var, width=44)
        self.entry.grid(row=1, column=0, sticky="ew", pady=(design.SP_2, 0))
        ttk.Label(body, text="Example: i > 10 and name == 'x'. Leave empty for no condition.",
                  style="DialogSmall.TLabel").grid(row=2, column=0, sticky="w",
                                                   pady=(design.SP_1, 0))
        self.error_var = tk.StringVar(master=self)
        ttk.Label(body, textvariable=self.error_var, style="DialogError.TLabel").grid(
            row=3, column=0, sticky="w", pady=(design.SP_2, 0))
        self.cond_var.trace_add("write", lambda *a: self.error_var.set(""))
        self.add_buttons(("OK", self._accept), [("Cancel", self.destroy)])
        self.present(self.entry)

    def _accept(self) -> None:
        text = self.cond_var.get().strip()
        if text:
            try:
                compile(text, "<condition>", "eval")
            except SyntaxError as e:
                self.error_var.set(f"Not a valid expression: {e.msg}")
                return
        self._on_ok(text or None)
        self.destroy()

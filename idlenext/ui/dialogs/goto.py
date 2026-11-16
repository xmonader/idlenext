"""Go to Line dialog."""

import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from idlenext.ui import design
from idlenext.ui.widgets import Dialog


class GotoLineDialog(Dialog):
    """Go to Line dialog window."""

    def __init__(self, parent, current_line: int = 1, max_line: int = 1,
                 on_goto: Optional[Callable[[int], None]] = None):
        """Initialize the dialog.

        Args:
            parent: Parent window
            current_line: Current line number
            max_line: Maximum line number in the document
            on_goto: Callback when user confirms
        """
        super().__init__(parent, "Go to Line")
        self._max_line = max_line
        self._on_goto = on_goto

        self._create_widgets(current_line)
        self.add_buttons(("Go", self._goto), [("Cancel", self.destroy)])
        self.present(self.line_entry)

    def _create_widgets(self, current_line: int) -> None:
        """Create dialog widgets."""
        body = self.body
        body.columnconfigure(1, weight=1)
        ttk.Label(body, text="Line number", style="DialogMuted.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, design.SP_3))
        self.line_var = tk.StringVar(master=self, value=str(current_line))
        self.line_entry = ttk.Entry(body, textvariable=self.line_var, width=12)
        self.line_entry.grid(row=0, column=1, sticky="ew")
        ttk.Label(body, text=f"of {self._max_line}", style="DialogSmall.TLabel").grid(
            row=0, column=2, sticky="w", padx=(design.SP_2, 0))
        self.error_var = tk.StringVar(master=self)
        self.error_label = ttk.Label(body, textvariable=self.error_var,
                                     style="DialogError.TLabel")
        self.error_label.grid(row=1, column=0, columnspan=3, sticky="w", pady=(design.SP_2, 0))
        self.line_var.trace_add("write", lambda *a: self.error_var.set(""))

    def _goto(self) -> None:
        """Handle goto action."""
        try:
            line = int(self.line_var.get())
        except ValueError:
            self.error_var.set("Enter a valid number")
            return
        if line < 1 or line > self._max_line:
            self.error_var.set(f"Line must be between 1 and {self._max_line}")
            return
        if self._on_goto:
            self._on_goto(line)
        self.destroy()

"""Dialog that asks for a file or folder name."""

import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from idlenext.ui import design
from idlenext.ui.widgets import Dialog


class NamePromptDialog(Dialog):
    """Modal name entry. ``result`` is the name, or None when cancelled.

    ``validate`` returns an error message to show under the field, or None.
    A name that fails it keeps the dialog open.
    """

    def __init__(self, parent, title: str, label: str, initial: str = "",
                 validate: Optional[Callable[[str], Optional[str]]] = None,
                 error: str = "") -> None:
        super().__init__(parent, title)
        self.result: Optional[str] = None
        self._validate = validate
        body = self.body
        body.columnconfigure(0, weight=1)
        ttk.Label(body, text=label, style="DialogMuted.TLabel").grid(row=0, column=0, sticky="w")
        self.name_var = tk.StringVar(master=self, value=initial)
        self.entry = ttk.Entry(body, textvariable=self.name_var, width=40)
        self.entry.grid(row=1, column=0, sticky="ew", pady=(design.SP_2, 0))
        self.error_var = tk.StringVar(master=self, value=error)
        ttk.Label(body, textvariable=self.error_var, style="DialogError.TLabel",
                  wraplength=320, justify="left").grid(
            row=2, column=0, sticky="w", pady=(design.SP_2, 0))
        self.name_var.trace_add("write", lambda *a: self.error_var.set(""))
        self.add_buttons(("OK", self._accept), [("Cancel", self.destroy)])
        self.present(self.entry)

    def _accept(self) -> None:
        name = self.name_var.get()
        problem = self._validate(name) if self._validate else None
        if problem:
            self.error_var.set(problem)
            return
        self.result = name
        self.destroy()


def ask_name(parent, title: str, label: str, initial: str = "",
             validate: Optional[Callable[[str], Optional[str]]] = None,
             error: str = "") -> Optional[str]:
    """Show the dialog and wait; returns the entered name or None."""
    dialog = NamePromptDialog(parent, title, label, initial, validate, error)
    dialog.wait_window()
    return dialog.result

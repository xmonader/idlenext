"""Non-modal list of the places where a symbol is used."""

import tkinter as tk
from tkinter import ttk
from typing import Callable, List, Optional, Tuple

from idlenext.ui import design
from idlenext.ui.widgets import Dialog

# (display path, line, 0-based column, source line text, absolute path)
Reference = Tuple[str, int, int, str, str]


class ReferencesWindow(Dialog):
    """Lists ``path:line`` and the source line; Enter or double-click opens a hit.

    The window is not modal and stays open after a hit is opened, so the user
    can walk through the list.
    """

    def __init__(self, parent, on_open: Callable[[str, int, int], None]) -> None:
        super().__init__(parent, "References", resizable=True)
        self.minsize(520, 260)
        self._on_open = on_open
        self._rows: List[Reference] = []
        self.status_var = tk.StringVar(master=self)
        ttk.Label(self.body, textvariable=self.status_var, style="DialogSmall.TLabel",
                  anchor="w").pack(side="top", fill="x", pady=(0, design.SP_2))
        frame = ttk.Frame(self.body, style="Dialog.TFrame")
        frame.pack(side="top", fill="both", expand=True)
        self.tree = ttk.Treeview(frame, columns=("location", "text"), show="headings",
                                 selectmode="browse")
        self.tree.heading("location", text="Location", anchor="w")
        self.tree.heading("text", text="Source", anchor="w")
        self.tree.column("location", width=240, stretch=False, anchor="w")
        self.tree.column("text", width=480, stretch=True, anchor="w")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Return>", self._open_selected)
        self.tree.bind("<KP_Enter>", self._open_selected)
        self.tree.bind("<Double-Button-1>", self._on_double_click)
        self.geometry("760x380")
        self.present(self.tree)

    def set_references(self, name: str, rows: List[Reference]) -> None:
        """Replace the list (a new search reuses the same window)."""
        self._rows = list(rows)
        self.title(f"References to {name}" if name else "References")
        self.tree.delete(*self.tree.get_children())
        for i, (shown, line, _col, text, _path) in enumerate(self._rows):
            self.tree.insert("", "end", iid=str(i), values=(f"{shown}:{line}", text))
        count = len(self._rows)
        self.status_var.set(
            f"{count} reference{'s' if count != 1 else ''}. "
            "Press Enter or double-click to open one.")
        if self._rows:
            self.tree.selection_set("0")
            self.tree.focus("0")

    def _selected(self) -> Optional[Reference]:
        selection = self.tree.selection()
        if not selection:
            return None
        return self._rows[int(selection[0])]

    def _open_selected(self, _event=None) -> str:
        row = self._selected()
        if row is not None:
            self._on_open(row[4], row[1], row[2])
        return "break"

    def _on_double_click(self, event) -> str:
        item = self.tree.identify_row(event.y)
        if item:
            self.tree.selection_set(item)
            self._open_selected()
        return "break"

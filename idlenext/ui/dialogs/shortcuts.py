"""Keyboard shortcuts window: every key command, grouped by menu, with a search box.

The rows come from the key table (core/keymap.py) with the user's keys applied,
so commands without a menu entry are listed too.
"""

import tkinter as tk
from tkinter import ttk
from typing import List, NamedTuple, Sequence

from idlenext.core.keymap import KeyMap
from idlenext.ui import design
from idlenext.ui.widgets import Dialog, PlaceholderEntry


class ShortcutRow(NamedTuple):
    """One shortcut: the menu or widget it belongs to, its label and key text."""

    group: str
    label: str
    shortcut: str


def shortcut_rows(keymap: KeyMap) -> List[ShortcutRow]:
    """One row per command in the key table, with every key that runs it."""
    return [ShortcutRow(c.group, c.label, " or ".join(keymap.keys(c.id)))
            for c in keymap.commands()]


def filter_rows(rows: Sequence[ShortcutRow], query: str) -> List[ShortcutRow]:
    """Rows whose group, label and key text contain every word of ``query``.

    Matching ignores case. An empty query keeps every row.
    """
    terms = query.lower().split()
    if not terms:
        return list(rows)
    kept = []
    for row in rows:
        haystack = f"{row.group} {row.label} {row.shortcut}".lower()
        if all(term in haystack for term in terms):
            kept.append(row)
    return kept


class KeyboardShortcutsDialog(Dialog):
    """Shows the shortcut rows grouped by menu; the search box filters them."""

    def __init__(self, parent, rows: Sequence[ShortcutRow]):
        super().__init__(parent, "Keyboard shortcuts", resizable=True)
        self._rows = list(rows)
        self._shown: List[ShortcutRow] = []
        self.search_var = tk.StringVar(master=self, value="")
        self._create_widgets()
        self.search_var.trace_add("write", lambda *a: self._refresh())
        self._refresh()
        self.add_buttons(("Close", self.destroy))
        self.present(self.search_entry)

    def visible_rows(self) -> List[ShortcutRow]:
        """The rows the tree currently shows, in display order."""
        return list(self._shown)

    def _create_widgets(self) -> None:
        body = self.body
        body.columnconfigure(0, weight=1)
        body.rowconfigure(2, weight=1)
        self.title_label("Keyboard shortcuts", body).grid(row=0, column=0, sticky="w")
        self.search_entry = PlaceholderEntry(body, placeholder="Search shortcuts",
                                             textvariable=self.search_var, width=56)
        self.search_entry.grid(row=1, column=0, sticky="ew", pady=(design.SP_2, design.SP_2))

        frame = ttk.Frame(body, style="Dialog.TFrame")
        frame.grid(row=2, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(frame, columns=("shortcut",), show="tree headings",
                                 selectmode="browse", height=18, style="Dialog.Treeview")
        self.tree.heading("#0", text="Action", anchor="w")
        self.tree.heading("shortcut", text="Shortcut", anchor="w")
        self.tree.column("#0", width=340, anchor="w")
        self.tree.column("shortcut", width=320, anchor="w")
        self.tree.tag_configure("group", font=design.font(self, "ui_medium"))
        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)

        self.count_label = ttk.Label(body, text="", style="DialogMuted.TLabel")
        self.count_label.grid(row=3, column=0, sticky="w", pady=(design.SP_2, 0))

    def _refresh(self) -> None:
        """Rebuild the tree from the rows that match the search text."""
        self._shown = filter_rows(self._rows, self.search_var.get())
        self.tree.delete(*self.tree.get_children())
        groups: dict = {}
        for row in self._shown:
            if row.group not in groups:
                groups[row.group] = self.tree.insert("", "end", text=row.group, open=True,
                                                     tags=("group",))
            self.tree.insert(groups[row.group], "end", text=row.label, values=(row.shortcut,))
        if self._shown:
            self.count_label.configure(text=f"{len(self._shown)} of {len(self._rows)} shortcuts")
        else:
            self.count_label.configure(text="No shortcut matches the search.")

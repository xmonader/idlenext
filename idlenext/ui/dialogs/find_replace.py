"""Find and Replace dialog."""

import re
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional, Tuple

from idlenext.ui import design
from idlenext.ui.widgets import Dialog, PlaceholderEntry, toggle_button


class FindReplaceDialog(Dialog):
    """Compact find/replace with Case / Whole word / Regex toggles."""

    def __init__(self, parent, on_find: Callable[[str, bool, bool], Optional[str]] = None,
                 on_replace: Callable[[str, str, bool, bool], int] = None,
                 on_replace_all: Callable[[str, str, bool, bool], int] = None,
                 on_count: Optional[Callable[[str, bool, bool], Tuple[int, int]]] = None):
        """Initialize the dialog.

        Args:
            parent: Parent window
            on_find: Callback (pattern, case_sensitive, regex) -> position or None
            on_replace: Callback (old, new, case_sensitive, regex) -> count
            on_replace_all: Callback (old, new, case_sensitive, regex) -> count
            on_count: Optional callback (pattern, case_sensitive, regex) ->
                (current 1-based index or 0, total) powering the "3 of 12" label.
                May raise re.error for an invalid pattern.
        """
        super().__init__(parent, "Find and Replace")
        self._on_find = on_find
        self._on_replace = on_replace
        self._on_replace_all = on_replace_all
        self._on_count = on_count

        self._create_widgets()
        self.add_buttons(("Find next", self._do_find),
                         [("Replace all", self._do_replace_all), ("Replace", self._do_replace)])
        self.present(self.find_entry)

    def _create_widgets(self) -> None:
        body = self.body
        body.columnconfigure(1, weight=1)
        pad = design.SP_2

        ttk.Label(body, text="Find", style="DialogMuted.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, design.SP_3), pady=(0, pad))
        self.find_var = tk.StringVar(master=self)
        self.find_entry = PlaceholderEntry(body, placeholder="Search text", width=34,
                                           textvariable=self.find_var)
        self.find_entry.grid(row=0, column=1, sticky="ew", pady=(0, pad))

        toggles = ttk.Frame(body, style="Dialog.TFrame")
        toggles.grid(row=0, column=2, sticky="e", padx=(pad, 0), pady=(0, pad))
        self.case_var = tk.BooleanVar(master=self, value=False)
        self.word_var = tk.BooleanVar(master=self, value=False)
        self.regex_var = tk.BooleanVar(master=self, value=False)
        for text, var, tip in (("Aa", self.case_var, "Match case"),
                               ("ab", self.word_var, "Whole word"),
                               (".*", self.regex_var, "Regular expression")):
            toggle_button(toggles, text, var, tip, command=self._update_count).pack(
                side="left", padx=(0, 2))

        ttk.Label(body, text="Replace", style="DialogMuted.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, design.SP_3))
        self.replace_var = tk.StringVar(master=self)
        self.replace_entry = PlaceholderEntry(body, placeholder="Replacement", width=34,
                                              textvariable=self.replace_var)
        self.replace_entry.grid(row=1, column=1, columnspan=2, sticky="ew")

        self.status_var = tk.StringVar(master=self)
        self.status_label = ttk.Label(body, textvariable=self.status_var,
                                      style="DialogSmall.TLabel", anchor="w")
        self.status_label.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(pad, 0))
        self.find_var.trace_add("write", lambda *a: self._update_count())

    # -- status -------------------------------------------------------------
    def _set_status(self, text: str, error: bool = False) -> None:
        self.status_var.set(text)
        self.status_label.configure(style="DialogError.TLabel" if error else "DialogSmall.TLabel")

    def _effective(self, pattern: str) -> Tuple[str, bool]:
        """Fold the whole-word toggle into the (pattern, regex) the callbacks understand."""
        regex = self.regex_var.get()
        if self.word_var.get():
            body = pattern if regex else re.escape(pattern)
            return rf"\b(?:{body})\b", True
        return pattern, regex

    def _update_count(self) -> None:
        pattern = self.find_var.get()
        if not pattern or self._on_count is None:
            if not pattern:
                self._set_status("")
            return
        pat, regex = self._effective(pattern)
        try:
            idx, total = self._on_count(pat, self.case_var.get(), regex)
        except re.error as e:
            self._set_status(f"Invalid regex: {e}", error=True)
            return
        if total == 0:
            self._set_status("No results")
        else:
            self._set_status(f"{idx} of {total}" if idx else f"{total} found")

    # -- actions --------------------------------------------------------------
    def _do_find(self) -> None:
        """Perform find operation."""
        pattern = self.find_var.get()
        if not pattern:
            self._set_status("Enter a search pattern")
            return

        if self._on_find:
            pat, regex = self._effective(pattern)
            try:
                result = self._on_find(pat, self.case_var.get(), regex)
            except re.error as e:
                self._set_status(f"Invalid regex: {e}", error=True)
                return
            if result:
                if self._on_count is not None:
                    self._update_count()
                else:
                    self._set_status(f"Found at {result}")
            else:
                self._set_status("Not found")

    def _do_replace(self) -> None:
        """Perform replace operation."""
        find_text = self.find_var.get()
        replace_text = self.replace_var.get()

        if not find_text:
            self._set_status("Enter a search pattern")
            return

        if self._on_replace:
            pat, regex = self._effective(find_text)
            try:
                count = self._on_replace(pat, replace_text, self.case_var.get(), regex)
            except re.error as e:
                self._set_status(f"Invalid regex: {e}", error=True)
                return
            self._set_status(f"Replaced {count} occurrence(s)")

    def _do_replace_all(self) -> None:
        """Perform replace all operation."""
        find_text = self.find_var.get()
        replace_text = self.replace_var.get()

        if not find_text:
            self._set_status("Enter a search pattern")
            return

        if self._on_replace_all:
            pat, regex = self._effective(find_text)
            try:
                count = self._on_replace_all(pat, replace_text, self.case_var.get(), regex)
            except re.error as e:
                self._set_status(f"Invalid regex: {e}", error=True)
                return
            self._set_status(f"Replaced {count} occurrence(s)")

    def set_find_text(self, text: str) -> None:
        """Set the find text (e.g., from selection)."""
        self.find_var.set(text)
        self.find_entry.select_range(0, tk.END)

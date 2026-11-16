"""Find and Replace dialog."""

import re
import tkinter as tk
from tkinter import ttk
from typing import Optional, Callable


class FindReplaceDialog(tk.Toplevel):
    """Find and Replace dialog window."""

    def __init__(self, parent, on_find: Callable[[str, bool, bool], Optional[str]] = None,
                 on_replace: Callable[[str, str, bool, bool], int] = None,
                 on_replace_all: Callable[[str, str, bool, bool], int] = None):
        """Initialize the dialog.

        Args:
            parent: Parent window
            on_find: Callback (pattern, case_sensitive, regex) -> position or None
            on_replace: Callback (old, new, case_sensitive, regex) -> count
            on_replace_all: Callback (old, new, case_sensitive, regex) -> count
        """
        super().__init__(parent)

        self.title("Find and Replace")
        self.transient(parent)
        self.resizable(False, False)

        self._on_find = on_find
        self._on_replace = on_replace
        self._on_replace_all = on_replace_all

        self._create_widgets()

        # Center on parent
        self.update_idletasks()
        x = parent.winfo_x() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_y() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{x}+{y}")

        # Focus find entry
        self.find_entry.focus_set()

        # Bind escape to close
        self.bind("<Escape>", lambda e: self.destroy())

    def _create_widgets(self) -> None:
        """Create dialog widgets."""
        main_frame = ttk.Frame(self, padding=10)
        main_frame.pack(fill="both", expand=True)

        # Find row
        ttk.Label(main_frame, text="Find:").grid(row=0, column=0, sticky="e", padx=5, pady=5)
        self.find_var = tk.StringVar()
        self.find_entry = ttk.Entry(main_frame, textvariable=self.find_var, width=40)
        self.find_entry.grid(row=0, column=1, columnspan=2, sticky="ew", padx=5, pady=5)
        self.find_entry.bind("<Return>", lambda e: self._do_find())

        # Replace row
        ttk.Label(main_frame, text="Replace:").grid(row=1, column=0, sticky="e", padx=5, pady=5)
        self.replace_var = tk.StringVar()
        self.replace_entry = ttk.Entry(main_frame, textvariable=self.replace_var, width=40)
        self.replace_entry.grid(row=1, column=1, columnspan=2, sticky="ew", padx=5, pady=5)

        # Options row
        options_frame = ttk.Frame(main_frame)
        options_frame.grid(row=2, column=0, columnspan=3, sticky="w", pady=10)

        self.case_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(options_frame, text="Case sensitive",
                        variable=self.case_var).pack(side="left", padx=5)

        self.regex_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(options_frame, text="Regular expression",
                        variable=self.regex_var).pack(side="left", padx=5)

        # Buttons row
        buttons_frame = ttk.Frame(main_frame)
        buttons_frame.grid(row=3, column=0, columnspan=3, pady=10)

        ttk.Button(buttons_frame, text="Find Next",
                   command=self._do_find).pack(side="left", padx=5)
        ttk.Button(buttons_frame, text="Replace",
                   command=self._do_replace).pack(side="left", padx=5)
        ttk.Button(buttons_frame, text="Replace All",
                   command=self._do_replace_all).pack(side="left", padx=5)
        ttk.Button(buttons_frame, text="Close",
                   command=self.destroy).pack(side="left", padx=5)

        # Status label
        self.status_var = tk.StringVar()
        self.status_label = ttk.Label(main_frame, textvariable=self.status_var)
        self.status_label.grid(row=4, column=0, columnspan=3, pady=5)

    def _do_find(self) -> None:
        """Perform find operation."""
        pattern = self.find_var.get()
        if not pattern:
            self.status_var.set("Enter a search pattern")
            return

        if self._on_find:
            try:
                result = self._on_find(pattern, self.case_var.get(), self.regex_var.get())
            except re.error as e:
                self.status_var.set(f"Invalid regex: {e}")
                return
            if result:
                self.status_var.set(f"Found at {result}")
            else:
                self.status_var.set("Not found")

    def _do_replace(self) -> None:
        """Perform replace operation."""
        find_text = self.find_var.get()
        replace_text = self.replace_var.get()

        if not find_text:
            self.status_var.set("Enter a search pattern")
            return

        if self._on_replace:
            try:
                count = self._on_replace(find_text, replace_text, self.case_var.get(),
                                         self.regex_var.get())
            except re.error as e:
                self.status_var.set(f"Invalid regex: {e}")
                return
            self.status_var.set(f"Replaced {count} occurrence(s)")

    def _do_replace_all(self) -> None:
        """Perform replace all operation."""
        find_text = self.find_var.get()
        replace_text = self.replace_var.get()

        if not find_text:
            self.status_var.set("Enter a search pattern")
            return

        if self._on_replace_all:
            try:
                count = self._on_replace_all(find_text, replace_text, self.case_var.get(),
                                             self.regex_var.get())
            except re.error as e:
                self.status_var.set(f"Invalid regex: {e}")
                return
            self.status_var.set(f"Replaced {count} occurrence(s)")

    def set_find_text(self, text: str) -> None:
        """Set the find text (e.g., from selection)."""
        self.find_var.set(text)
        self.find_entry.select_range(0, tk.END)

"""Go to Line dialog."""

import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional


class GotoLineDialog(tk.Toplevel):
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
        super().__init__(parent)

        self.title("Go to Line")
        self.transient(parent)
        self.resizable(False, False)

        self._max_line = max_line
        self._on_goto = on_goto

        self._create_widgets(current_line)

        # Center on parent
        self.update_idletasks()
        x = parent.winfo_x() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_y() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{x}+{y}")

        # Focus entry and select all
        self.line_entry.focus_set()
        self.line_entry.select_range(0, tk.END)

        # Bind escape to close
        self.bind("<Escape>", lambda e: self.destroy())

    def _create_widgets(self, current_line: int) -> None:
        """Create dialog widgets."""
        main_frame = ttk.Frame(self, padding=15)
        main_frame.pack(fill="both", expand=True)

        # Label
        ttk.Label(main_frame,
                  text=f"Go to line (1 - {self._max_line}):").pack(anchor="w")

        # Entry
        self.line_var = tk.StringVar(value=str(current_line))
        self.line_entry = ttk.Entry(main_frame, textvariable=self.line_var, width=20)
        self.line_entry.pack(fill="x", pady=10)
        self.line_entry.bind("<Return>", lambda e: self._goto())

        # Error label
        self.error_var = tk.StringVar()
        self.error_label = ttk.Label(main_frame, textvariable=self.error_var,
                                      foreground="red")
        self.error_label.pack()

        # Buttons
        buttons_frame = ttk.Frame(main_frame)
        buttons_frame.pack(fill="x", pady=10)

        ttk.Button(buttons_frame, text="Go",
                   command=self._goto).pack(side="left", padx=5)
        ttk.Button(buttons_frame, text="Cancel",
                   command=self.destroy).pack(side="left", padx=5)

    def _goto(self) -> None:
        """Handle goto action."""
        try:
            line = int(self.line_var.get())
            if line < 1 or line > self._max_line:
                self.error_var.set(f"Line must be between 1 and {self._max_line}")
                return

            if self._on_goto:
                self._on_goto(line)
            self.destroy()

        except ValueError:
            self.error_var.set("Please enter a valid number")

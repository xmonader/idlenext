"""Status bar widget for IdleNext."""

import tkinter as tk
from tkinter import ttk
from typing import Optional

from idlenext.core.utils import detect_python


class StatusBar(ttk.Frame):
    """Status bar showing cursor position, encoding, and Python version."""

    def __init__(self, parent):
        super().__init__(parent)

        # Configure style
        style = ttk.Style()
        style.configure("StatusBar.TFrame", relief="sunken")
        style.configure("StatusBar.TLabel", padding=(5, 2))

        self.configure(style="StatusBar.TFrame")

        # Create separator at top
        ttk.Separator(self, orient="horizontal").pack(fill="x")

        # Container frame
        container = ttk.Frame(self)
        container.pack(fill="x", padx=2, pady=2)

        # Left side - cursor position
        self.position_var = tk.StringVar(value="Ln 1, Col 1")
        self.position_label = ttk.Label(
            container,
            textvariable=self.position_var,
            width=15,
            style="StatusBar.TLabel"
        )
        self.position_label.pack(side="left")

        # Separator
        ttk.Separator(container, orient="vertical").pack(side="left", fill="y", padx=5)

        # Selection info
        self.selection_var = tk.StringVar(value="")
        self.selection_label = ttk.Label(
            container,
            textvariable=self.selection_var,
            width=15,
            style="StatusBar.TLabel"
        )
        self.selection_label.pack(side="left")

        # Right side - Python version
        _, version = detect_python()
        self.python_var = tk.StringVar(value=f"Python {version}")
        self.python_label = ttk.Label(
            container,
            textvariable=self.python_var,
            style="StatusBar.TLabel"
        )
        self.python_label.pack(side="right")

        # Separator
        ttk.Separator(container, orient="vertical").pack(side="right", fill="y", padx=5)

        # Insert/Overwrite mode
        self.mode_var = tk.StringVar(value="INS")
        self.mode_label = ttk.Label(
            container,
            textvariable=self.mode_var,
            width=5,
            style="StatusBar.TLabel"
        )
        self.mode_label.pack(side="right")

        # Separator
        ttk.Separator(container, orient="vertical").pack(side="right", fill="y", padx=5)

        # Encoding
        self.encoding_var = tk.StringVar(value="UTF-8")
        self.encoding_label = ttk.Label(
            container,
            textvariable=self.encoding_var,
            width=8,
            style="StatusBar.TLabel"
        )
        self.encoding_label.pack(side="right")

        # Separator
        ttk.Separator(container, orient="vertical").pack(side="right", fill="y", padx=5)

        # File modified indicator
        self.modified_var = tk.StringVar(value="")
        self.modified_label = ttk.Label(
            container,
            textvariable=self.modified_var,
            style="StatusBar.TLabel"
        )
        self.modified_label.pack(side="right")

        # Center - message area (expandable)
        self.message_var = tk.StringVar(value="")
        self.message_label = ttk.Label(
            container,
            textvariable=self.message_var,
            style="StatusBar.TLabel"
        )
        self.message_label.pack(side="left", fill="x", expand=True)

    def set_position(self, line: int, col: int) -> None:
        """Update cursor position display."""
        self.position_var.set(f"Ln {line}, Col {col}")

    def set_selection(self, lines: int = 0, chars: int = 0) -> None:
        """Update selection info display."""
        if lines > 0 or chars > 0:
            if lines > 1:
                self.selection_var.set(f"{lines} lines, {chars} chars")
            else:
                self.selection_var.set(f"{chars} chars")
        else:
            self.selection_var.set("")

    def set_encoding(self, encoding: str) -> None:
        """Update encoding display."""
        self.encoding_var.set(encoding.upper())

    def set_mode(self, insert_mode: bool) -> None:
        """Update insert/overwrite mode display."""
        self.mode_var.set("INS" if insert_mode else "OVR")

    def set_modified(self, modified: bool) -> None:
        """Update modified indicator."""
        self.modified_var.set("Modified" if modified else "")

    def set_message(self, message: str, duration: Optional[int] = None) -> None:
        """Show a temporary message in the status bar.

        Args:
            message: Message to display
            duration: Optional duration in milliseconds before clearing
        """
        # A newer message must not be wiped by an older message's timer.
        pending = getattr(self, "_message_timer", None)
        if pending is not None:
            self.after_cancel(pending)
            self._message_timer = None
        self.message_var.set(message)
        if duration:
            self._message_timer = self.after(duration, self._clear_message)

    def _clear_message(self) -> None:
        self._message_timer = None
        self.message_var.set("")

    def set_python_version(self, version: str) -> None:
        """Update Python version display."""
        self.python_var.set(f"Python {version}")

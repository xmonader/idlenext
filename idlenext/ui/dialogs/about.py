"""About dialog."""

import sys
import tkinter as tk
from tkinter import ttk

from idlenext import __version__


class AboutDialog(tk.Toplevel):
    """About dialog window."""

    def __init__(self, parent):
        """Initialize the dialog."""
        super().__init__(parent)

        self.title("About IdleNext")
        self.transient(parent)
        self.resizable(False, False)

        self._create_widgets()

        # Center on parent
        self.update_idletasks()
        x = parent.winfo_x() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_y() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{x}+{y}")

        # Bind escape and return to close
        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Return>", lambda e: self.destroy())

    def _create_widgets(self) -> None:
        """Create dialog widgets."""
        main_frame = ttk.Frame(self, padding=20)
        main_frame.pack(fill="both", expand=True)

        # Logo/Title
        title_label = ttk.Label(main_frame, text="IdleNext",
                                 font=("Sans", 24, "bold"))
        title_label.pack(pady=10)

        # Version
        version_label = ttk.Label(main_frame, text=f"Version {__version__}",
                                   font=("Sans", 12))
        version_label.pack()

        # Description
        desc_text = """
A modern, beginner-friendly Python IDE
built with Tkinter.

Features:
- Syntax highlighting
- Code completion
- Integrated debugger
- Python REPL shell
- Multi-file projects
"""
        desc_label = ttk.Label(main_frame, text=desc_text.strip(),
                                justify="center")
        desc_label.pack(pady=20)

        # Python version
        python_ver = f"Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
        tk_ver = f"Tk {tk.TkVersion}"
        info_label = ttk.Label(main_frame, text=f"Running on {python_ver}, {tk_ver}",
                                font=("Sans", 9))
        info_label.pack()

        # Separator
        ttk.Separator(main_frame, orient="horizontal").pack(fill="x", pady=15)

        # Copyright
        copyright_label = ttk.Label(main_frame,
                                     text="Open source under MIT License",
                                     font=("Sans", 9))
        copyright_label.pack()

        # Close button
        ttk.Button(main_frame, text="Close",
                   command=self.destroy).pack(pady=15)

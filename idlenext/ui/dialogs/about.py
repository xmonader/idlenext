"""About dialog."""

import sys
import tkinter as tk
from tkinter import ttk

from idlenext import __version__
from idlenext.resources.icon import ICON_PNG_B64
from idlenext.ui import design
from idlenext.ui.widgets import Dialog

DESCRIPTION = "A modern, beginner-friendly Python IDE built with Tkinter."


class AboutDialog(Dialog):
    """About dialog window."""

    def __init__(self, parent):
        """Initialize the dialog."""
        super().__init__(parent, "About IdleNext")
        self._create_widgets()
        self.add_buttons(("Close", self.destroy))
        self.present(self.primary_button)

    def _create_widgets(self) -> None:
        """Create dialog widgets."""
        body = self.body
        body.configure(padding=(design.SP_6, design.SP_2))
        self._icon = tk.PhotoImage(master=self, data=ICON_PNG_B64[64])
        ttk.Label(body, image=self._icon, style="Dialog.TLabel").pack(pady=(0, design.SP_3))
        self.title_label("IdleNext", body).pack()
        ttk.Label(body, text=f"Version {__version__}", style="DialogMuted.TLabel").pack(
            pady=(design.SP_1, design.SP_3))
        ttk.Label(body, text=DESCRIPTION, style="Dialog.TLabel", justify="center",
                  wraplength=300).pack()
        py = sys.version_info
        ttk.Label(body, text=f"Python {py.major}.{py.minor}.{py.micro}  ·  Tk {tk.TkVersion}"
                  "  ·  MIT License", style="DialogSmall.TLabel").pack(pady=(design.SP_3, 0))

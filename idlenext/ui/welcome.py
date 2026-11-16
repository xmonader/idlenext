"""Welcome screen shown in the editor area while no file is open."""

import os
import tkinter as tk
from tkinter import ttk
from typing import Callable, List, Optional

from idlenext.ui import design

MAX_RECENT = 8
_MAX_DIR_CHARS = 48


def display_dir(path: str, home: Optional[str] = None) -> str:
    """Directory of ``path`` for display: ``~`` for home, middle-ellipsised."""
    directory = os.path.dirname(path)
    home = home if home is not None else os.path.expanduser("~")
    if home and home != os.sep and (directory == home or directory.startswith(home + os.sep)):
        directory = "~" + directory[len(home):]
    if len(directory) > _MAX_DIR_CHARS:
        keep = _MAX_DIR_CHARS - 1
        head = keep // 3
        directory = directory[:head] + "…" + directory[-(keep - head):]
    return directory


class _RecentRow(tk.Frame):
    """One clickable recent-file entry: name, muted directory, hover highlight."""

    def __init__(self, parent, path: str, command: Callable[[str], None]) -> None:
        super().__init__(parent, cursor="hand2", padx=design.SP_3, pady=design.SP_1)
        self.path = path
        self._command = command
        self._hover = False
        self.name = tk.Label(self, text=os.path.basename(path) or path, anchor="w",
                             font=design.font(self, "ui"), cursor="hand2")
        self.where = tk.Label(self, text=display_dir(path), anchor="w",
                              font=design.font(self, "ui_small"), cursor="hand2")
        self.name.pack(side="left")
        self.where.pack(side="left", padx=(design.SP_2, 0))
        for w in (self, self.name, self.where):
            w.bind("<Enter>", lambda e: self._set_hover(True))
            w.bind("<Leave>", lambda e: self._set_hover(False))
            w.bind("<ButtonRelease-1>", lambda e: self.invoke())
        self.apply_colors()

    def invoke(self) -> None:
        self._command(self.path)

    def _set_hover(self, hover: bool) -> None:
        self._hover = hover
        self.apply_colors()

    def apply_colors(self) -> None:
        t = design.current(self)
        bg = t["hover_bg"] if self._hover else t["window_bg"]
        self.configure(background=bg)
        self.name.configure(background=bg, foreground=t["accent_text"])
        self.where.configure(background=bg, foreground=t["text_muted"])


class WelcomeScreen(ttk.Frame):
    """Centered start page: title, primary actions, recent files, key tips."""

    TIPS = (("Command palette", "Ctrl+Shift+P"),
            ("Go to symbol", "Ctrl+Shift+O"),
            ("Find in files", "Ctrl+Shift+F"))

    def __init__(self, parent, on_new: Callable[[], None],
                 on_open: Callable[[], None],
                 on_open_folder: Callable[[], None],
                 on_open_recent: Callable[[str], None],
                 recent_provider: Callable[[], List[str]]) -> None:
        super().__init__(parent)
        self._on_open_recent = on_open_recent
        self._recent_provider = recent_provider
        self._rows: List[_RecentRow] = []

        col = ttk.Frame(self)
        col.place(relx=0.5, rely=0.42, anchor="center")

        ttk.Label(col, text="IdleNext", style="Title.TLabel").pack(anchor="w")
        ttk.Label(col, text="A fast, focused Python editor.",
                  style="Muted.TLabel").pack(anchor="w", pady=(design.SP_1, design.SP_6))

        actions = ttk.Frame(col)
        actions.pack(anchor="w", fill="x")
        self.new_button = self._action(actions, "New file", "Ctrl+N", on_new, accent=True)
        self.open_button = self._action(actions, "Open file…", "Ctrl+O", on_open)
        self.folder_button = self._action(actions, "Open folder…", "", on_open_folder)

        self._recent_box = ttk.Frame(col)
        self._recent_heading = ttk.Label(self._recent_box, text="Recent",
                                         style="Heading.TLabel")
        self._recent_heading.pack(anchor="w", padx=design.SP_3, pady=(0, design.SP_1))
        self._recent_list = ttk.Frame(self._recent_box)
        self._recent_list.pack(anchor="w", fill="x")

        self._tips = ttk.Frame(col)
        self._tips.pack(anchor="w", pady=(design.SP_6, 0), padx=design.SP_3)
        for i, (label, keys) in enumerate(self.TIPS):
            ttk.Label(self._tips, text=label, style="Small.TLabel").grid(
                row=i, column=0, sticky="w", pady=1)
            ttk.Label(self._tips, text=keys, style="Small.TLabel").grid(
                row=i, column=1, sticky="w", padx=(design.SP_4, 0), pady=1)

        self.winfo_toplevel().bind(design.APPEARANCE_EVENT, self._on_appearance, add="+")
        self.bind("<Map>", lambda e: self.refresh() if e.widget is self else None)
        self.refresh()

    def _action(self, parent, text: str, hint: str, command, accent: bool = False):
        row = ttk.Frame(parent)
        row.pack(anchor="w", fill="x", pady=2)
        button = ttk.Button(row, text=text, command=command, width=16,
                            padding=(design.SP_3, 6),
                            style="Accent.TButton" if accent else "Ghost.TButton",
                            cursor="hand2")
        button.pack(side="left")
        ttk.Label(row, text=hint, style="Small.TLabel").pack(
            side="left", padx=(design.SP_3, 0))
        return button

    def refresh(self) -> None:
        """Rebuild the recent-files list from the provider (max ``MAX_RECENT``)."""
        for row in self._rows:
            row.destroy()
        self._rows = []
        paths = [p for p in self._recent_provider() if p][:MAX_RECENT]
        for path in paths:
            row = _RecentRow(self._recent_list, path, self._on_open_recent)
            row.pack(anchor="w", fill="x")
            self._rows.append(row)
        if paths:
            self._recent_box.pack(anchor="w", fill="x", pady=(design.SP_6, 0),
                                  before=self._tips)
        else:
            self._recent_box.pack_forget()

    @property
    def recent_rows(self) -> List[_RecentRow]:
        return list(self._rows)

    def _on_appearance(self, _event=None) -> None:
        try:
            for row in self._rows:
                row.apply_colors()
        except tk.TclError:
            pass

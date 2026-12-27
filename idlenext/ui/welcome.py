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
        bg = t["hover_bg"] if self._hover else t["editor_bg"]
        self.configure(background=bg)
        self.name.configure(background=bg, foreground=t["accent_text"])
        self.where.configure(background=bg, foreground=t["text_muted"])


class WelcomeScreen(ttk.Frame):
    """Centered start page: title, primary actions, recent files, key tips."""

    # (label, key command id); the key text comes from ``key_text``
    TIPS = (("Command palette", "command_palette"),
            ("Go to symbol", "goto_symbol"),
            ("Find in files", "find_in_files"))

    def __init__(self, parent, on_new: Callable[[], None],
                 on_open: Callable[[], None],
                 on_open_folder: Callable[[], None],
                 on_open_recent: Callable[[str], None],
                 recent_provider: Callable[[], List[str]],
                 key_text: Callable[[str], str]) -> None:
        super().__init__(parent)
        self._key_text = key_text
        self._key_labels: List[tuple] = []  # (label, key command id)
        self._on_open_recent = on_open_recent
        self._recent_provider = recent_provider
        self._rows: List[_RecentRow] = []

        self.configure(style="Editor.TFrame")
        col = ttk.Frame(self, style="Editor.TFrame")
        # Slightly above geometric centre reads as centred (optical centre)
        col.place(relx=0.5, rely=0.44, anchor="center")

        ttk.Label(col, text="IdleNext", style="EditorHero.TLabel").pack()
        ttk.Label(col, text="A fast, focused Python editor.",
                  style="EditorMuted.TLabel").pack(pady=(design.SP_1, design.SP_6))

        # One grid keeps buttons, shortcut hints and the tips table in shared
        # columns: buttons (equal width) | hint column.
        grid = ttk.Frame(col, style="Editor.TFrame")
        grid.pack()
        grid.columnconfigure(0, minsize=220)
        self.new_button = self._action(grid, 0, "New file", "new_file", on_new, primary=True)
        self.open_button = self._action(grid, 1, "Open file\u2026", "open_file", on_open)
        self.folder_button = self._action(grid, 2, "Open folder\u2026", "", on_open_folder)

        self._recent_box = ttk.Frame(grid, style="Editor.TFrame")
        self._recent_heading = ttk.Label(self._recent_box, text="Recent",
                                         style="EditorHeading.TLabel")
        self._recent_heading.pack(anchor="w", padx=design.SP_3, pady=(0, design.SP_1))
        self._recent_list = ttk.Frame(self._recent_box, style="Editor.TFrame")
        self._recent_list.pack(anchor="w", fill="x")
        self._recent_box.grid(row=3, column=0, columnspan=2, sticky="ew",
                              pady=(design.SP_6, 0))

        for i, (label, key_id) in enumerate(self.TIPS):
            top = design.SP_6 if i == 0 else 0
            ttk.Label(grid, text=label, style="EditorSmall.TLabel").grid(
                row=4 + i, column=0, sticky="w", padx=(design.SP_1, 0),
                pady=(top, 2))
            keys = ttk.Label(grid, text="", style="EditorSmall.TLabel")
            keys.grid(row=4 + i, column=1, sticky="w", padx=(design.SP_3, 0), pady=(top, 2))
            self._key_labels.append((keys, key_id))

        self.winfo_toplevel().bind(design.APPEARANCE_EVENT, self._on_appearance, add="+")
        self.bind("<Map>", lambda e: self.refresh() if e.widget is self else None)
        self.refresh()

    def _action(self, grid, row: int, text: str, key_id: str, command,
                primary: bool = False):
        button = ttk.Button(grid, text=text, command=command, width=0,
                            padding=(design.SP_3, 6), cursor="hand2",
                            style="Accent.TButton" if primary else "Secondary.TButton")
        button.grid(row=row, column=0, sticky="ew", pady=3)
        hint = ttk.Label(grid, text="", style="EditorSmall.TLabel")
        hint.grid(row=row, column=1, sticky="w", padx=(design.SP_3, 0))
        self._key_labels.append((hint, key_id))
        return button

    def refresh(self) -> None:
        """Rebuild the recent-files list from the provider (max ``MAX_RECENT``) and show the current keys."""
        for label, key_id in self._key_labels:
            label.configure(text=self._key_text(key_id) if key_id else "")
        for row in self._rows:
            row.destroy()
        self._rows = []
        paths = [p for p in self._recent_provider() if p][:MAX_RECENT]
        for path in paths:
            row = _RecentRow(self._recent_list, path, self._on_open_recent)
            row.pack(anchor="w", fill="x")
            self._rows.append(row)
        if paths:
            self._recent_box.grid()
        else:
            self._recent_box.grid_remove()

    @property
    def recent_rows(self) -> List[_RecentRow]:
        return list(self._rows)

    def _on_appearance(self, _event=None) -> None:
        try:
            for row in self._rows:
                row.apply_colors()
        except tk.TclError:
            pass

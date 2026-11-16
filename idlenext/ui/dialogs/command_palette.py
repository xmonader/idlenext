"""Command palette: a Spotlight-style fuzzy launcher for every command."""

import tkinter as tk
import tkinter.font as tkfont
from dataclasses import dataclass
from tkinter import ttk
from typing import Callable, List, Optional, Sequence, Tuple

from idlenext.ui import design
from idlenext.ui.widgets import ensure_styles, register_themed

PALETTE_WIDTH = 560
MAX_VISIBLE_ROWS = 10
ROW_INDENT = "   "  # keeps the selection highlight clear of the glyphs


@dataclass
class Command:
    """Represents a command in the palette."""
    name: str
    description: str
    shortcut: str
    callback: Callable[[], None]
    category: str = "General"


def fuzzy_match(query: str, text: str) -> Optional[Tuple[float, List[int]]]:
    """Case-insensitive subsequence match of ``query`` in ``text``.

    Returns ``(score, positions)`` with the best-scoring alignment (consecutive
    runs and word starts score higher), or None when ``query`` is not a
    subsequence. An empty query matches with score 0 and no positions.
    """
    if not query:
        return 0.0, []
    q, t = query.lower(), text.lower()
    n, m = len(q), len(t)
    if n > m:
        return None

    def bonus(j: int) -> float:
        if j == 0:
            return 3.0
        prev, cur = text[j - 1], text[j]
        if not prev.isalnum():
            return 2.5
        if prev.islower() and cur.isupper():
            return 2.0
        return 0.0

    neg = float("-inf")
    # best[i][j]: best score matching q[:i+1] with q[i] placed at t[j]
    best = [[neg] * m for _ in range(n)]
    back = [[-1] * m for _ in range(n)]
    for i in range(n):
        for j in range(m):
            if q[i] != t[j]:
                continue
            if i == 0:
                best[0][j] = 1.0 + bonus(j) - 0.02 * j
                continue
            for k in range(j):
                if best[i - 1][k] == neg:
                    continue
                gain = 4.0 if k == j - 1 else bonus(j) - 0.05 * (j - k)
                score = best[i - 1][k] + 1.0 + gain
                if score > best[i][j]:
                    best[i][j], back[i][j] = score, k
    end = max(range(m), key=lambda j: best[n - 1][j])
    if best[n - 1][end] == neg:
        return None
    pos = [0] * n
    j = end
    for i in range(n - 1, -1, -1):
        pos[i] = j
        j = back[i][j]
    return best[n - 1][end], pos


def rank_commands(commands: Sequence[Command], query: str
                  ) -> List[Tuple[Command, List[int]]]:
    """Filter and order commands for ``query``; positions index ``cmd.name``.

    Every whitespace-separated query word must match: fuzzily in the name, or
    as a substring of the description/category (no highlight in that case).
    """
    parts = query.split()
    if not parts:
        return [(c, []) for c in commands]
    scored = []
    for order, cmd in enumerate(commands):
        total, positions, ok = 0.0, set(), True
        extra = f"{cmd.description} {cmd.category}".lower()
        for part in parts:
            hit = fuzzy_match(part, cmd.name)
            if hit:
                total += hit[0] + 2.0
                positions.update(hit[1])
            elif part.lower() in extra:
                total += 0.5
            else:
                ok = False
                break
        if ok:
            scored.append((-total, order, cmd, sorted(positions)))
    scored.sort(key=lambda s: (s[0], s[1]))
    return [(cmd, pos) for _, _, cmd, pos in scored]


class CommandPalette(tk.Toplevel):
    """Quick command search and execution overlay."""

    def __init__(self, parent, commands: List[Command]):
        super().__init__(parent)
        self.withdraw()
        self._parent = parent
        self._commands = commands
        self._filtered_commands: List[Command] = []
        self._selected = 0
        self._closing = False

        self.overrideredirect(True)
        try:
            self.transient(parent.winfo_toplevel())
        except tk.TclError:
            pass
        ensure_styles(self)
        self._make_fonts()
        self._create_widgets()
        self._bind_events()
        register_themed(self)
        self._apply_colors()
        self._filter_commands("")
        self._place_and_show()

    # -- construction -----------------------------------------------------
    def _make_fonts(self) -> None:
        ui = design.font(self, "ui")
        self._f_input = tkfont.Font(root=self, font=ui)
        self._f_input.configure(size=ui.cget("size") + 2)
        self._f_row = tkfont.Font(root=self, font=ui)
        self._f_row.configure(size=ui.cget("size") + 1)
        self._f_match = tkfont.Font(root=self, font=self._f_row)
        self._f_match.configure(weight="bold")
        self._f_small = tkfont.Font(root=self, font=design.font(self, "ui_small"))
        self._row_pad = design.SP_2

    def _create_widgets(self) -> None:
        # 1px hairline frame around the surface
        self._outer = tk.Frame(self, borderwidth=0)
        self._outer.pack(fill="both", expand=True)
        self._surface = ttk.Frame(self._outer, style="Dialog.TFrame", width=PALETTE_WIDTH)
        self._surface.pack(fill="both", expand=True, padx=1, pady=1)

        top = ttk.Frame(self._surface, style="Dialog.TFrame")
        top.pack(fill="x", padx=design.SP_4, pady=(design.SP_3, design.SP_2))
        self.search_var = tk.StringVar(master=self)
        self.search_entry = ttk.Entry(top, textvariable=self.search_var, style="Palette.TEntry",
                                      font=self._f_input)
        self.search_entry.pack(fill="x")
        self._hint = ttk.Label(top, text="Type a command…", style="DialogMuted.TLabel",
                               font=self._f_input)
        self._hint.place(x=0, rely=0.5, anchor="w")
        self._hint.bind("<Button-1>", lambda e: self.search_entry.focus_set())

        self._rule = ttk.Frame(self._surface, style="Hairline.TFrame", height=1)
        self._rule.pack(fill="x")

        line_h = self._f_row.metrics("linespace")
        self._row_h = line_h + 2 * self._row_pad
        self._list_frame = ttk.Frame(self._surface, style="Dialog.TFrame", width=PALETTE_WIDTH,
                                     height=self._row_h)
        self._list_frame.pack_propagate(False)
        self._list_frame.pack(fill="x", padx=design.SP_2, pady=design.SP_2)
        self.list = tk.Text(self._list_frame, wrap="none", cursor="arrow", takefocus=0,
                            borderwidth=0, highlightthickness=0, insertwidth=0,
                            spacing1=self._row_pad, spacing3=self._row_pad,
                            font=self._f_row, exportselection=False,
                            padx=0, pady=0, height=MAX_VISIBLE_ROWS)
        self.list.pack(fill="both", expand=True)
        self.list.bind("<Configure>", self._on_list_configure)

    def _bind_events(self) -> None:
        self.search_var.trace_add("write", self._on_query_changed)
        e = self.search_entry
        e.bind("<Up>", lambda ev: self._move(-1))
        e.bind("<Down>", lambda ev: self._move(1))
        e.bind("<Prior>", lambda ev: self._move(-MAX_VISIBLE_ROWS))
        e.bind("<Next>", lambda ev: self._move(MAX_VISIBLE_ROWS))
        e.bind("<Return>", self._execute_selected)
        e.bind("<KP_Enter>", self._execute_selected)
        e.bind("<Escape>", lambda ev: self.close() or "break")
        self.bind("<Escape>", lambda ev: self.close() or "break")
        self.list.bind("<Button-1>", self._on_click)
        self.list.bind("<Motion>", self._on_motion)
        self.bind("<FocusOut>", self._on_focus_out)

    # -- theming ------------------------------------------------------------
    def _apply_colors(self) -> None:
        t = design.current(self)
        self.configure(background=t["border"])
        self._outer.configure(background=t["border"])
        self.list.configure(background=t["elevated_bg"], foreground=t["text"])
        self.list.tag_configure("row", foreground=t["text"], font=self._f_row)
        self.list.tag_configure("selected", background=t["accent_subtle"])
        self.list.tag_configure("match", foreground=t["accent_text"], font=self._f_match)
        self.list.tag_configure("category", foreground=t["text_muted"], font=self._f_small)
        self.list.tag_configure("chip", foreground=t["text_muted"], background=t["hover_bg"],
                                font=self._f_small)
        self.list.tag_configure("empty", foreground=t["text_muted"])
        self.list.tag_configure("chip_sel", background=t["accent_subtle"])
        self.list.tag_raise("chip")
        self.list.tag_raise("chip_sel")
        self.list.tag_raise("match")
        self.search_entry.configure(foreground=t["text"])

    # -- layout -------------------------------------------------------------
    def _place_and_show(self) -> None:
        self.update_idletasks()
        top = self._parent.winfo_toplevel()
        w = self.winfo_reqwidth()
        x = top.winfo_rootx() + (top.winfo_width() - w) // 2
        y = top.winfo_rooty() + max(design.SP_6 * 2, top.winfo_height() // 8)
        x = max(0, min(x, self.winfo_screenwidth() - w))
        self.geometry(f"+{x}+{max(0, y)}")
        self.deiconify()
        self.lift()
        self.search_entry.focus_force()

    def _on_list_configure(self, event) -> None:
        self.list.configure(tabs=(max(event.width - design.SP_2, 50), "right"))

    def _resize_list(self, rows: int) -> None:
        rows = max(1, min(rows, MAX_VISIBLE_ROWS))
        self._list_frame.configure(height=rows * self._row_h)

    # -- filtering & rendering ---------------------------------------------
    def _on_query_changed(self, *_args) -> None:
        q = self.search_var.get()
        if q:
            self._hint.place_forget()
        else:
            self._hint.place(x=0, rely=0.5, anchor="w")
        self._filter_commands(q)

    def _filter_commands(self, query: str) -> None:
        ranked = rank_commands(self._commands, query)
        self._filtered_commands = [c for c, _ in ranked]
        self._matches = [p for _, p in ranked]
        self._selected = 0
        self._render()

    def _render(self) -> None:
        txt = self.list
        txt.configure(state="normal")
        txt.delete("1.0", "end")
        for i, cmd in enumerate(self._filtered_commands):
            line = i + 1
            txt.insert(f"{line}.0", ROW_INDENT + cmd.name, "row")
            for pos in self._matches[i]:
                col = len(ROW_INDENT) + pos
                txt.tag_add("match", f"{line}.{col}", f"{line}.{col + 1}")
            if cmd.category:
                txt.insert(f"{line}.end", f"   {cmd.category}", "category")
            if cmd.shortcut:
                txt.insert(f"{line}.end", "\t", "row")
                txt.insert(f"{line}.end", f" {cmd.shortcut} ", "chip")
                txt.insert(f"{line}.end", " ", "row")
            if i < len(self._filtered_commands) - 1:
                txt.insert(f"{line}.end", "\n")
        if not self._filtered_commands:
            txt.insert("1.0", "No matching commands", "empty")
        txt.configure(state="disabled")
        self._resize_list(len(self._filtered_commands) or 1)
        self._paint_selection()

    def _paint_selection(self) -> None:
        self.list.tag_remove("selected", "1.0", "end")
        self.list.tag_remove("chip_sel", "1.0", "end")
        if self._filtered_commands:
            line = self._selected + 1
            self.list.tag_add("selected", f"{line}.0", f"{line}.end+1c")
            chip = self.list.tag_nextrange("chip", f"{line}.0", f"{line}.end")
            if chip:
                self.list.tag_add("chip_sel", *chip)
            self.list.see(f"{line}.0")

    def _set_selected(self, idx: int) -> None:
        if not self._filtered_commands:
            return
        idx = max(0, min(len(self._filtered_commands) - 1, idx))
        if idx != self._selected:
            self._selected = idx
            self._paint_selection()

    def _move(self, delta: int) -> str:
        self._set_selected(self._selected + delta)
        return "break"

    # -- mouse --------------------------------------------------------------
    def _row_at(self, event) -> Optional[int]:
        if not self._filtered_commands:
            return None
        line = int(self.list.index(f"@{event.x},{event.y}").split(".")[0]) - 1
        return line if 0 <= line < len(self._filtered_commands) else None

    def _on_motion(self, event) -> None:
        row = self._row_at(event)
        if row is not None:
            self._set_selected(row)

    def _on_click(self, event) -> str:
        row = self._row_at(event)
        if row is not None:
            self._selected = row
            self._execute_selected()
        return "break"

    # -- closing / executing --------------------------------------------------
    def _on_focus_out(self, event) -> None:
        if event.widget is not self or self._closing:
            return
        self.after(120, self._check_focus)

    def _check_focus(self) -> None:
        try:
            focus = self.focus_get()
            if focus is None or not str(focus).startswith(str(self)):
                self.close()
        except (tk.TclError, KeyError):
            self.close()

    def close(self) -> None:
        if self._closing:
            return
        self._closing = True
        try:
            self.destroy()
        except tk.TclError:
            pass

    def _execute_selected(self, event=None) -> str:
        if not self._filtered_commands:
            self.close()
            return "break"
        cmd = self._filtered_commands[self._selected]
        self.close()
        # Run after the overlay is gone so focus returns to the editor first
        self._parent.after_idle(cmd.callback)
        return "break"

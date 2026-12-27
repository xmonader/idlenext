"""Code context bar: the headers of the blocks that enclose the top visible line.

Modelled on IDLE's Code Context (idlelib/codecontext.py). The block opener
rules are the same. Instead of IDLE's cached list, the context is computed
afresh from the lines above the top line, read in small chunks and only until
the outermost block is found, so the cost depends on how deep the nesting
reaches above the screen, never on the size of the file.
"""

import re
import tkinter as tk
from typing import Callable, List, Optional, Tuple

from idlenext.ui import design

BLOCK_OPENERS = frozenset(
    {"class", "def", "if", "elif", "else", "while", "for", "try", "except",
     "finally", "with", "async"})

DEFAULT_MAX_LINES = 10
# Most lines read above the top line; a block header further up is not shown.
SCAN_LIMIT = 2000
_CHUNK = 64
_INFINITY = float("inf")
_FIRST_WORD = re.compile(r"^(\s*)(\w*)")

Header = Tuple[int, int, str]  # (line number, indent, text)
ReadLines = Callable[[int, int], List[str]]  # lines first..last inclusive


def _line_info(line: str) -> Tuple[float, Optional[str]]:
    """Indent (infinite for blank and comment lines) and the block keyword."""
    spaces, word = _FIRST_WORD.match(line).groups()
    indent = len(spaces)
    if indent == len(line) or line[indent] == "#":
        return _INFINITY, None
    return indent, (word if word in BLOCK_OPENERS else None)


def block_context(read: ReadLines, top: int, limit: int = SCAN_LIMIT) -> List[Header]:
    """Headers of the blocks enclosing line ``top``, outermost first.

    Walks up from ``top`` and keeps each block opener whose indent is smaller
    than every line seen so far. Stops at an indent-0 line, at line 1, or
    after ``limit`` lines. The top line itself only sets the indent to beat.
    """
    found: List[Header] = []
    lastindent: float = _INFINITY
    last = top
    floor = max(1, top - limit)
    while last >= floor:
        first = max(floor, last - _CHUNK + 1)
        lines = read(first, last)
        for offset in range(len(lines) - 1, -1, -1):
            number = first + offset
            indent, opener = _line_info(lines[offset])
            if indent >= lastindent:
                continue
            lastindent = indent
            if opener in ("else", "elif"):
                lastindent += 1  # the matching if/elif must show too
            if opener and number < top:
                found.append((number, int(indent), lines[offset]))
            if lastindent <= 0:
                found.reverse()
                return found
        last = first - 1
    found.reverse()
    return found


class CodeContextBar(tk.Frame):
    """Strip above the editor text showing the enclosing block headers."""

    def __init__(self, editor, max_lines: int = DEFAULT_MAX_LINES):
        super().__init__(editor, borderwidth=0, highlightthickness=0)
        self._editor = editor
        self._text_widget: tk.Text = editor.text
        self.max_lines = max(1, int(max_lines))
        self.headers: List[Header] = []   # what the bar currently shows
        self._enabled = False
        self._top: Optional[int] = None   # top line of the last computation
        self._dirty = True
        self._pending: Optional[str] = None

        self._view = tk.Text(
            self, height=1, width=1, wrap="none", state="disabled",
            borderwidth=0, highlightthickness=0, relief="flat", cursor="arrow",
            spacing1=1, spacing3=1, pady=2)
        self._view.pack(fill="x")
        self._rule = tk.Frame(self, height=1, borderwidth=0)
        self._rule.pack(fill="x")
        self._view.bind("<ButtonRelease-1>", self._on_click)
        self.apply_theme()

    # --- state -----------------------------------------------------------

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        """Turn the bar on or off (the editor turns it off in plain mode)."""
        if enabled == self._enabled:
            return
        self._enabled = enabled
        if enabled:
            self._dirty = True
            self.update_now()
        else:
            self._cancel()
            self.headers = []
            self.pack_forget()

    def invalidate(self) -> None:
        """The text changed: recompute at the next idle moment."""
        self._dirty = True
        self.schedule()

    def schedule(self) -> None:
        """Recompute once at idle, however many scroll events arrive."""
        if self._enabled and self._pending is None:
            self._pending = self.after_idle(self._run_pending)

    def _run_pending(self) -> None:
        self._pending = None
        try:
            self.update_now()
        except tk.TclError:
            if self.winfo_exists():
                raise

    def _cancel(self) -> None:
        if self._pending is not None:
            try:
                self.after_cancel(self._pending)
            except tk.TclError:
                pass
            self._pending = None

    def destroy(self) -> None:
        self._cancel()
        super().destroy()

    # --- computation -----------------------------------------------------

    def _read(self, first: int, last: int) -> List[str]:
        return self._text_widget.get(f"{first}.0", f"{last}.end").split("\n")

    def update_now(self) -> None:
        """Recompute for the current top line; does nothing if nothing changed."""
        if not self._enabled:
            return
        top = int(self._text_widget.index("@0,0").split(".")[0])
        if top == self._top and not self._dirty:
            return
        self._top, self._dirty = top, False
        headers = block_context(self._read, top)
        if headers != self.headers or not self.winfo_ismapped():
            self.headers = headers
            self._render()

    def _render(self) -> None:
        shown = self.headers[-self.max_lines:]
        if not shown:
            self.pack_forget()
            return
        view = self._view
        view.configure(state="normal", height=len(shown),
                       padx=self._left_padding())
        view.delete("1.0", "end")
        view.insert("end", "\n".join(text for _n, _i, text in shown))
        view.configure(state="disabled")
        if not self.winfo_ismapped():
            self.pack(side="top", fill="x", before=self._editor._container)

    def _left_padding(self) -> int:
        """Line the header text up with the code below it."""
        gutter = self._editor.line_numbers
        offset = gutter.winfo_width() if gutter.winfo_ismapped() else 0
        return offset + int(self._text_widget.cget("padx"))

    # --- click -----------------------------------------------------------

    def _on_click(self, event) -> None:
        """Scroll the clicked header to the top (a selection is left alone)."""
        if self._view.tag_ranges("sel"):
            return
        shown = self.headers[-self.max_lines:]
        row = int(self._view.index(f"@{event.x},{event.y}").split(".")[0]) - 1
        if 0 <= row < len(shown):
            self.scroll_to(shown[row][0])

    def scroll_to(self, line: int) -> None:
        self._text_widget.yview(f"{line}.0")
        self._editor.line_numbers.redraw()
        self.update_now()

    # --- look ------------------------------------------------------------

    def apply_theme(self) -> None:
        """Colours from the editor theme and design tokens; the code font."""
        theme = self._editor._theme
        tokens = design.current(self)
        self._view.configure(
            background=theme.line_numbers_bg, foreground=theme.foreground,
            selectbackground=theme.selection,
            inactiveselectbackground=theme.selection,
            font=design.font(self, "code"))
        self.configure(background=theme.line_numbers_bg)
        self._rule.configure(background=tokens["border"])
        if self._enabled and self.headers:
            self._render()

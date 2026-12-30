"""Squeezing of large shell output into a compact, expandable label.

A block of stdout over a few dozen lines is replaced in the shell by a button
("Squeezed text (1,234 lines)"). Double-click expands it in place; the context
menu copies the exact text or opens it in a read-only window. Stderr is never
squeezed, so tracebacks stay visible.

An output block is the stdout written with nothing else (a prompt, typed input,
stderr) in between, however slowly it arrives. Once a block is squeezed, a pause
of more than ``PAUSE_SECONDS`` ends it: what comes later is shown as usual, so a
slow status line is not swallowed by the label.

Memory stays bounded however long a program prints: a block holds at most
``BLOCK_MAX_CHARS`` characters, at most ``MAX_BLOCKS`` blocks are kept, and the
oldest block beyond that is replaced by a one-line note that counts what was
dropped.
"""

import re
import time
import tkinter as tk
import tkinter.font as tkfont
from typing import Callable, List, Optional

from idlenext.ui import design

DEFAULT_THRESHOLD = 50          # wrapped lines; the same default as IDLE
BLOCK_MAX_CHARS = 1_000_000     # one block never holds more than this
MAX_BLOCKS = 30                 # older blocks are dropped (about 30 MB at most)
FALLBACK_WIDTH = 80             # characters per line when the widget has no size
PAUSE_SECONDS = 1.0             # silence that ends a squeezed block
_NOTE_TAG = "squeeze_note"
_START, _END = "squeeze_start", "squeeze_end"


def count_lines_with_wrapping(s: str, linewidth: int = FALLBACK_WIDTH) -> int:
    """Number of display lines ``s`` takes when wrapped at ``linewidth``.

    Counted like IDLE does: a line longer than the width takes several lines,
    and a tab moves to the next multiple of 8 columns (to the next line when it
    does not fit). A trailing newline does not start an extra line.
    """
    tabwidth = 8
    pos = 0
    linecount = 1
    column = 0
    for m in re.finditer(r"[\t\n]", s):
        column += m.start() - pos
        pos = m.start()
        if s[pos] == "\n":
            if column > linewidth:
                linecount += (column - 1) // linewidth
            linecount += 1
            column = 0
        else:
            column += tabwidth - (column % tabwidth)
            if column > linewidth:
                linecount += 1
                column = tabwidth
        pos += 1
    column += len(s) - pos
    if column > 0:
        linecount += (column - 1) // linewidth
    else:
        linecount -= 1
    return linecount


def split_for_blocks(s: str, cap: Optional[int] = None) -> List[str]:
    """Cut ``s`` into pieces of at most ``cap`` characters, at a newline if any."""
    cap = cap or BLOCK_MAX_CHARS
    pieces = []
    while len(s) > cap:
        cut = s.rfind("\n", 0, cap) + 1 or cap
        pieces.append(s[:cut])
        s = s[cut:]
    if s:
        pieces.append(s)
    return pieces


class SqueezedBlock:
    """The exact text behind one squeezed button."""

    def __init__(self, text: str, lines: int):
        self.parts: List[str] = [text]
        self.chars = len(text)
        self.lines = lines
        self.button: Optional["SqueezeButton"] = None
        self.closed = False            # no more output is added to the label

    @property
    def text(self) -> str:
        if len(self.parts) > 1:
            self.parts = ["".join(self.parts)]
        return self.parts[0]

    def add(self, text: str, lines: int) -> None:
        # A write that continues an unfinished line shares that line.
        shared = 0 if self.parts[-1].endswith("\n") else 1
        self.parts.append(text)
        self.chars += len(text)
        self.lines += lines - shared


def label_for(lines: int) -> str:
    return f"Squeezed text ({lines:,} {'line' if lines == 1 else 'lines'})"


class SqueezeButton(tk.Button):
    """The label embedded in the shell text in place of the squeezed output."""

    def __init__(self, squeezer: "Squeezer", block: SqueezedBlock):
        super().__init__(squeezer.text, text=label_for(block.lines),
                         relief="raised", borderwidth=1, cursor="arrow",
                         padx=design.SP_2, pady=0)
        self.squeezer = squeezer
        self.block = block
        self.restyle()
        self.bind("<Double-Button-1>", lambda e: squeezer.expand(block))
        self.bind("<Button-3>", self._menu)
        self.bind("<Button-2>", lambda e: squeezer.copy(block))
        self.bind("<Destroy>", lambda e: squeezer.forget(block) if e.widget is self else None)

    def restyle(self) -> None:
        t = design.current(self)
        self.configure(background=t["accent_subtle"], foreground=t["accent_text"],
                       activebackground=t["accent_subtle"],
                       activeforeground=t["accent_text"],
                       highlightthickness=0)

    def refresh(self) -> None:
        self.configure(text=label_for(self.block.lines))

    def _menu(self, event) -> str:
        menu = tk.Menu(self, tearoff=False)
        menu.add_command(label="Copy", command=lambda: self.squeezer.copy(self.block))
        menu.add_command(label="View in window",
                         command=lambda: self.squeezer.view(self.block))
        menu.add_command(label="Expand", command=lambda: self.squeezer.expand(self.block))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"


class Squeezer:
    """Decides what to squeeze and keeps the blocks of one shell."""

    def __init__(self, text: tk.Text, write: Callable[[str, str], None],
                 unlocked: Callable, threshold: Callable[[], int]):
        self.text = text
        self._write = write                # insert (text, tag) at the end
        self._unlocked = unlocked          # context manager: allow history edits
        self._threshold = threshold
        self.blocks: List[SqueezedBlock] = []
        self.dropped_lines = 0
        self.dropped_blocks = 0
        self._written_at = 0.0             # time of the last stdout write
        text.tag_configure(_NOTE_TAG)

    # Policy

    def _linewidth(self) -> int:
        try:
            font = tkfont.Font(root=self.text, font=self.text.cget("font"))
            char = max(font.measure("0"), 1)
            inner = (self.text.winfo_width() - 2 * int(str(self.text.cget("padx")))
                     - 2 * int(str(self.text.cget("borderwidth"))))
            return max(inner // char, 20) if inner > 1 else FALLBACK_WIDTH
        except (tk.TclError, ValueError):
            return FALLBACK_WIDTH

    def write_stdout(self, text: str) -> None:
        """Write stdout text: loose while the block is small, squeezed once large.

        The marks _START and _END hold the loose stdout of the current block, so
        it can be folded into the label when the block crosses the threshold.
        """
        now = time.monotonic()
        paused, self._written_at = now - self._written_at > PAUSE_SECONDS, now
        if not self._output_continues():
            self._mark_block_start()
        elif paused and (ended := self._block_before_loose()) is not None:
            ended.closed = True
        loose = self.text.get(_START, "end-1c")
        combined = loose + text
        width = self._linewidth()
        threshold = max(int(self._threshold()), 1)
        head, tail = self._split_unfinished_line(combined, width, threshold)
        block = self._block_before_loose()
        if block is not None and block.chars + len(combined) <= BLOCK_MAX_CHARS:
            if not head and not block.parts[-1].endswith("\n"):
                head, tail = tail, ""  # it continues the block's last line
            if head:
                self._delete_loose(loose)
                block.add(head, count_lines_with_wrapping(head, width))
                block.button.refresh()
                text = tail
        # Cheap upper bound first so a small write never pays for a full count.
        elif (combined.count("\n") + 1 + len(combined) // width >= threshold
                and count_lines_with_wrapping(combined, width) >= threshold):
            self._delete_loose(loose)
            for piece in split_for_blocks(head or combined):
                self._new_block(piece, count_lines_with_wrapping(piece, width))
            self._enforce_limit()
            self._mark_block_start()
            text = tail if head else ""
        if text:
            self._write(text, "stdout")
        self.text.mark_set(_END, "end-1c")
        self.text.mark_gravity(_END, "left")

    @staticmethod
    def _split_unfinished_line(text: str, width: int, threshold: int) -> tuple:
        """``text`` as (finished lines, unfinished last line).

        The unfinished line, such as an input prompt, stays visible below the
        label; the output that completes it takes it along. One long enough to
        need squeezing itself counts as finished.
        """
        cut = text.rfind("\n") + 1
        if count_lines_with_wrapping(text[cut:], width) >= threshold:
            return text, ""
        return text[:cut], text[cut:]

    def _mark_block_start(self) -> None:
        for mark in (_START, _END):
            self.text.mark_set(mark, "end-1c")
            self.text.mark_gravity(mark, "left")

    def _output_continues(self) -> bool:
        """True when nothing but stdout was written since the block started."""
        try:
            return (self.text.index(_END) == self.text.index("end-1c")
                    and self.text.compare(_START, "<=", _END))
        except tk.TclError:  # no stdout yet, so no marks
            return False

    def _delete_loose(self, loose: str) -> None:
        if loose:
            with self._unlocked():
                self.text.delete(_START, "end-1c")

    def _block_before_loose(self) -> Optional[SqueezedBlock]:
        """The squeezed block that the current loose text continues, if any."""
        if not self.blocks or self.blocks[-1].closed:
            return None
        block = self.blocks[-1]
        try:
            if self.text.index(f"{block.button}+2c") != self.text.index(_START):
                return None
        except tk.TclError:
            return None
        return block

    def _new_block(self, piece: str, lines: int) -> SqueezedBlock:
        block = SqueezedBlock(piece, lines)
        block.button = SqueezeButton(self, block)
        with self._unlocked():
            if self.text.get("end-2c", "end-1c") not in ("\n", ""):
                self.text.insert("end-1c", "\n", "stdout")
            self.text.window_create("end-1c", window=block.button)
            self.text.insert("end-1c", "\n", "stdout")
        self.blocks.append(block)
        return block

    # Bounded memory

    def _enforce_limit(self) -> None:
        while len(self.blocks) > MAX_BLOCKS:
            self._drop(self.blocks[0])

    def _drop(self, block: SqueezedBlock) -> None:
        self.dropped_lines += block.lines
        self.dropped_blocks += 1
        note = (f"[Older output was dropped: {self.dropped_lines:,} lines "
                f"in {self.dropped_blocks:,} blocks]")
        with self._unlocked():
            ranges = self.text.tag_ranges(_NOTE_TAG)
            try:
                at = self.text.index(block.button)
            except tk.TclError:
                at = None
            if ranges:
                start = str(ranges[0])
                self.text.delete(start, str(ranges[1]))
                self.text.insert(start, note, (_NOTE_TAG, "system"))
                if at is not None:
                    self._remove(block)
            elif at is not None:
                self.text.delete(at, f"{at}+1c")          # the button
                self.text.insert(at, note, (_NOTE_TAG, "system"))
        self.forget(block)

    def _remove(self, block: SqueezedBlock) -> None:
        at = self.text.index(block.button)
        self.text.delete(at, f"{at}+2c")                  # button and its newline

    def forget(self, block: SqueezedBlock) -> None:
        """Stop tracking a block (its button is gone)."""
        if block in self.blocks:
            self.blocks.remove(block)

    def reset(self) -> None:
        self.blocks.clear()
        self.dropped_lines = self.dropped_blocks = 0

    def restyle(self) -> None:
        for block in self.blocks:
            try:
                block.button.restyle()
            except tk.TclError:
                pass

    # Actions on a block

    def expand(self, block: SqueezedBlock) -> None:
        """Put the exact original text back in place of the label."""
        try:
            at = self.text.index(block.button)
        except tk.TclError:
            return
        text = block.text
        with self._unlocked():
            self.text.delete(at, f"{at}+2c")              # button and its newline
            self.text.insert(at, text, "stdout")
        self.forget(block)

    def copy(self, block: SqueezedBlock) -> None:
        self.text.clipboard_clear()
        self.text.clipboard_append(block.text)

    def view(self, block: SqueezedBlock) -> tk.Toplevel:
        return view_in_window(self.text, block.text)

    def full_text(self) -> str:
        """The shell contents with every squeezed block written out in full."""
        return self.text_between("1.0", "end-1c")

    def text_between(self, start: str, end: str) -> str:
        """The text from ``start`` to ``end`` with each squeezed block in full."""
        out = []
        dump = self.text.dump(start, end, text=True, window=True)
        by_button = {str(b.button): b for b in self.blocks}
        for kind, value, _index in dump:
            if kind == "text":
                out.append(value)
            elif kind == "window" and value in by_button:
                out.append(by_button[value].text)
        return "".join(out)


def view_in_window(parent: tk.Misc, text: str, title: str = "Squeezed output") -> tk.Toplevel:
    """A read-only, scrollable window showing ``text``."""
    top = tk.Toplevel(parent)
    top.title(title)
    top.geometry("700x500")
    t = design.current(top)
    frame = tk.Frame(top)
    frame.pack(fill="both", expand=True)
    view = tk.Text(frame, wrap="none", background=t["panel_bg"], foreground=t["text"],
                   borderwidth=0, highlightthickness=0, font=parent.cget("font"),
                   selectbackground=t["selection_bg"], selectforeground=t["selection_fg"])
    ybar = tk.Scrollbar(frame, orient="vertical", command=view.yview)
    xbar = tk.Scrollbar(frame, orient="horizontal", command=view.xview)
    view.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
    ybar.pack(side="right", fill="y")
    xbar.pack(side="bottom", fill="x")
    view.pack(side="left", fill="both", expand=True)
    view.insert("1.0", text)
    # A disabled Text is read-only yet still selectable and copyable.
    view.bind("<Control-a>", lambda e: (view.tag_add("sel", "1.0", "end-1c"), "break")[1])
    view.configure(state="disabled")
    top.bind("<Escape>", lambda e: top.destroy())
    view.focus_set()
    top.view_text = view          # for tests
    return top

"""Live error checking for one editor: schedule, underline, gutter, hover.

The view owns no thread. It hands the buffer to a shared
``DiagnosticsWorker`` and collects the answer with a Tk ``after`` poll, so
nothing here runs off the Tk thread and nothing waits for the analyzer.

A result is applied only if the buffer has not changed since it was
requested. A syntax error on the line being edited is held back until the
cursor leaves that line or the buffer has been idle for HOLD_MS, so half
typed code does not flash red.
"""

import bisect
import time
import tkinter as tk
from typing import Callable, Dict, List, Optional, Set, Tuple

from idlenext.services.diagnostics.analyzer import (
    Diagnostic, DiagnosticSeverity, is_python_path)
from idlenext.services.diagnostics.worker import DiagnosticsWorker
from idlenext.ui import design
from idlenext.ui.widgets import Tooltip

DEBOUNCE_MS = 600      # quiet time after the last edit before analysis starts
HOLD_MS = 1500         # a syntax error on the edited line shows after this idle time
POLL_MS = 30           # how often a pending result is collected
OPEN_DELAY_MS = 30     # analysis starts almost at once when a file is opened
MAX_MARKS = 1000       # the underline cost is bounded for pathological files
TAG_ERROR = "diag_error"
TAG_WARNING = "diag_warning"

_SYNTAX_CODES = ("", "E999", "invalid-syntax")


def is_syntax_error(d: Diagnostic) -> bool:
    return d.severity is DiagnosticSeverity.ERROR and (
        d.code in _SYNTAX_CODES or d.code.startswith("E9"))


class EditorDiagnostics:
    """Diagnostics state and presentation for one ``CodeEditor``."""

    def __init__(self, editor) -> None:
        self.editor = editor
        self.text: tk.Text = editor.text
        self._worker: Optional[DiagnosticsWorker] = None
        self._on_change: Optional[Callable[[], None]] = None
        self._key = object()
        self.version = 0            # bumped by every edit and reload
        self._last_edit = 0.0
        self._raw: List[Diagnostic] = []
        self._visible: List[Diagnostic] = []
        self._by_line: Dict[int, List[Diagnostic]] = {}
        self._cursor_line = 1
        self._tick_id: Optional[str] = None
        self._poll_id: Optional[str] = None
        self._hold_id: Optional[str] = None
        self._submitted: Optional[int] = None  # version sent and not yet answered
        self._hover_diag: Optional[Diagnostic] = None
        self._gutter_pending = False
        self._gutter_id: Optional[str] = None
        self._tip = Tooltip(self.text, "", delay=350)
        self.text.bind("<Motion>", self._on_motion, add="+")
        self.text.bind("<KeyPress>", self._on_key, add="+")
        self.apply_theme()

    # -- wiring ---------------------------------------------------------------

    def attach(self, worker: DiagnosticsWorker, on_change: Callable[[], None]) -> None:
        """Start checking this editor with the window's shared worker."""
        self._worker = worker
        self._on_change = on_change
        self.refresh()

    @property
    def enabled(self) -> bool:
        settings = self.editor.settings
        return (self._worker is not None
                and not getattr(self.editor, "plain_reason", None)
                and (settings is None or bool(settings.get("live_diagnostics", True)))
                and is_python_path(self.editor.filepath))

    def apply_theme(self) -> None:
        t = design.current(self.text)
        for tag, key in ((TAG_ERROR, "error"), (TAG_WARNING, "warning")):
            self.text.tag_configure(tag, underline=True, underlinefg=t[key])
        self.text.tag_raise("sel")

    def destroy(self) -> None:
        for name in ("_tick_id", "_poll_id", "_hold_id", "_gutter_id"):
            after_id = getattr(self, name)
            if after_id is not None:
                try:
                    self.text.after_cancel(after_id)
                except tk.TclError:
                    pass
                setattr(self, name, None)
        self._tip.hide()
        if self._worker is not None:
            self._worker.forget(self._key)

    # -- editor hooks ---------------------------------------------------------

    def note_edit(self) -> None:
        """Called for every insert/delete: must stay very cheap."""
        self.version += 1
        self._last_edit = time.monotonic()
        if self._worker is not None and self._tick_id is None:
            self._arm_tick(DEBOUNCE_MS)
        if self._visible and not self._gutter_pending:
            # Tags move with the text; re-read their lines once the edit is done
            self._gutter_pending = True
            self._gutter_id = self.text.after_idle(self._refresh_gutter)

    def reset(self) -> None:
        """The whole buffer was replaced or the file changed: start over."""
        self.version += 1
        self._last_edit = 0.0
        self._clear()
        self.refresh()

    def refresh(self) -> None:
        """Re-evaluate the preference and the file type, then check soon."""
        if not self.enabled:
            self._cancel_timers()
            self._clear()
            return
        self._arm_tick(OPEN_DELAY_MS)

    def cursor_moved(self) -> None:
        """Called when the cursor may have changed line."""
        line = int(self.text.index("insert").split(".")[0])
        if line == self._cursor_line:
            return
        self._cursor_line = line
        if self._raw:
            self._apply_filter()
        if self._on_change:
            self._on_change()

    # -- scheduling -----------------------------------------------------------

    def _arm_tick(self, delay: int) -> None:
        if self._tick_id is not None:
            try:
                self.text.after_cancel(self._tick_id)
            except tk.TclError:
                pass
        self._tick_id = self.text.after(delay, self._tick)

    def _cancel_timers(self) -> None:
        for name in ("_tick_id", "_poll_id", "_hold_id"):
            after_id = getattr(self, name)
            if after_id is not None:
                try:
                    self.text.after_cancel(after_id)
                except tk.TclError:
                    pass
                setattr(self, name, None)
        self._submitted = None
        if self._worker is not None:
            self._worker.forget(self._key)

    def _tick(self) -> None:
        self._tick_id = None
        if not self.enabled:
            return
        quiet = (time.monotonic() - self._last_edit) * 1000
        if self._last_edit and quiet < DEBOUNCE_MS:
            self._arm_tick(int(DEBOUNCE_MS - quiet) + 1)
            return
        source = self.text.get("1.0", "end-1c")
        self._submitted = self.version
        self._worker.submit(self._key, self.version, source, self.editor.filepath)
        if self._poll_id is None:
            self._poll_id = self.text.after(POLL_MS, self._poll)

    def _poll(self) -> None:
        self._poll_id = None
        if self._worker is None:
            return
        result = self._worker.poll(self._key)
        if result is not None and result.token == self._submitted:
            self._submitted = None  # the newest request has been answered
            if result.token == self.version and self.enabled:
                self._raw = result.diagnostics
                self._apply_filter()
            return
        # No answer yet, or the answer belongs to an older request than the one
        # in flight (dropped): keep waiting for the newest one.
        if self._submitted is not None:
            self._poll_id = self.text.after(POLL_MS, self._poll)

    # -- presentation ---------------------------------------------------------

    def _held_back(self, d: Diagnostic) -> bool:
        if not is_syntax_error(d) or d.line != self._cursor_line or not self._last_edit:
            return False
        return (time.monotonic() - self._last_edit) * 1000 < HOLD_MS

    def _apply_filter(self) -> None:
        if self._hold_id is not None:
            try:
                self.text.after_cancel(self._hold_id)
            except tk.TclError:
                pass
            self._hold_id = None
        shown = [d for d in self._raw if not self._held_back(d)]
        if len(shown) != len(self._raw):
            remaining = HOLD_MS - (time.monotonic() - self._last_edit) * 1000
            self._hold_id = self.text.after(max(int(remaining), 0) + 20, self._apply_filter)
        shown.sort(key=lambda d: (d.line, d.column))
        if shown == self._visible:
            return
        self._visible = shown
        self._by_line = {}
        for d in shown:
            self._by_line.setdefault(d.line, []).append(d)
        self._paint()
        if self._on_change:
            self._on_change()

    def _clear(self) -> None:
        had = bool(self._raw or self._visible)
        self._raw = []
        self._visible = []
        self._by_line = {}
        self._hover_diag = None
        self._paint()
        if had and self._on_change:
            self._on_change()

    def _range_for(self, d: Diagnostic) -> Optional[Tuple[str, str]]:
        last = int(self.text.index("end-1c").split(".")[0])
        line = min(max(d.line, 1), last)
        line_end = int(self.text.index(f"{line}.end").split(".")[1])
        col = min(max(d.column - 1, 0), line_end)
        end_line = min(max(d.end_line, line), last)
        end_col = max(d.end_column - 1, 0)
        start = f"{line}.{col}"
        end = f"{end_line}.{end_col}"
        if self.text.compare(end, "<=", start):
            end = f"{start}+1c"
        if self.text.compare(start, "==", f"{line}.end") and col > 0:
            start = f"{line}.end-1c"  # past the last character: mark that one
            end = f"{line}.end"
        if self.text.compare(end, ">", "end-1c"):
            end = "end-1c"
        if self.text.compare(start, ">=", end):
            return None
        return start, end

    def _paint(self) -> None:
        self._hover_diag = None
        for tag in (TAG_ERROR, TAG_WARNING):
            self.text.tag_remove(tag, "1.0", "end")
        for d in self._visible[:MAX_MARKS]:
            span = self._range_for(d)
            if span:
                tag = TAG_ERROR if d.severity is DiagnosticSeverity.ERROR else TAG_WARNING
                self.text.tag_add(tag, *span)
        self._push_gutter()

    def _refresh_gutter(self) -> None:
        self._gutter_pending = False
        self._gutter_id = None
        if self._visible:
            self._push_gutter()

    def _push_gutter(self) -> None:
        self.editor.line_numbers.set_diagnostic_lines(
            self._lines_of(TAG_ERROR), self._lines_of(TAG_WARNING))

    def _lines_of(self, tag: str) -> Set[int]:
        ranges = self.text.tag_ranges(tag)
        return {int(str(ranges[i]).split(".")[0]) for i in range(0, len(ranges), 2)}

    # -- queries --------------------------------------------------------------

    def counts(self) -> Tuple[int, int]:
        """(errors, warnings) currently shown."""
        errors = sum(1 for d in self._visible if d.severity is DiagnosticSeverity.ERROR)
        return errors, len(self._visible) - errors

    def problem_on_line(self, line: int) -> Optional[Diagnostic]:
        """The most severe diagnostic on ``line`` (errors first), if any."""
        found = self._by_line.get(line)
        if not found:
            return None
        return min(found, key=lambda d: (d.severity is not DiagnosticSeverity.ERROR, d.column))

    def goto_next(self) -> bool:
        """Move the cursor to the next problem after it, wrapping around."""
        if not self._visible:
            return False
        line, col = map(int, self.text.index("insert").split("."))
        keys = [(d.line, d.column - 1) for d in self._visible]
        i = bisect.bisect_right(keys, (line, col))
        d = self._visible[i % len(self._visible)]
        self.text.mark_set("insert", f"{d.line}.{max(d.column - 1, 0)}")
        self.text.see("insert")
        self.text.focus_set()
        return True

    # -- hover ----------------------------------------------------------------

    def diagnostic_at(self, index: str) -> Optional[Diagnostic]:
        line, col = map(int, self.text.index(index).split("."))
        names = self.text.tag_names(index)
        if TAG_ERROR not in names and TAG_WARNING not in names:
            return None
        covering = [d for d in self._by_line.get(line, ())
                    if d.column - 1 <= col and (d.end_line > line or col < max(d.end_column - 1, d.column))]
        pool = covering or self._by_line.get(line, ())
        if not pool:
            return None
        return min(pool, key=lambda d: (d.severity is not DiagnosticSeverity.ERROR, d.column))

    def _on_motion(self, event) -> None:
        if not self._visible:
            return
        try:
            index = self.text.index(f"@{event.x},{event.y}")
            box = self.text.bbox(index)
            d = self.diagnostic_at(index) if box and box[0] <= event.x <= box[0] + box[2] else None
        except tk.TclError:
            return
        if d is self._hover_diag:
            return
        self._hover_diag = d
        self._tip.hide()
        if d is not None:
            label = "Error" if d.severity is DiagnosticSeverity.ERROR else "Warning"
            code = f" ({d.code})" if d.code and d.code != "invalid-syntax" else ""
            self._tip.show_at(f"{label}: {d.message}{code}", event.x_root, event.y_root)

    def _on_key(self, _event) -> None:
        self._hover_diag = None
        self._tip.hide()

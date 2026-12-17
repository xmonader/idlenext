"""Go to definition and find references, run off the Tk thread.

Jedi can take seconds on a large file, so the lookup runs on one background
thread. The Tk thread shows a status message, collects the answer with an
``after`` poll, and drops it if the user has since switched file or edited
the buffer.
"""

import logging
import os
import queue
import threading
import tkinter as tk
from typing import Callable, List, Optional, Tuple

from idlenext.ui.dialogs.references import Reference, ReferencesWindow

logger = logging.getLogger(__name__)

POLL_MS = 20
MAX_REFERENCES = 2000
MAX_LINE_CHARS = 200
JEDI_MISSING = ("Jedi is needed for this. Install it with: pip install jedi "
                "(or pip install idlenext[completion])")


class _LatestWorker:
    """One daemon thread that runs the newest submitted job; older waiting jobs are dropped."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._job: Optional[Tuple[int, Callable[[], object]]] = None
        self._thread: Optional[threading.Thread] = None
        self._closed = False
        self.results: "queue.Queue[Tuple[int, object, Optional[BaseException]]]" = queue.Queue()

    def submit(self, token: int, fn: Callable[[], object]) -> None:
        with self._cond:
            if self._closed:
                return
            self._job = (token, fn)
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._loop, name="idlenext-navigation", daemon=True)
                self._thread.start()
            self._cond.notify()

    def shutdown(self) -> None:
        with self._cond:
            self._closed = True
            self._job = None
            self._cond.notify_all()

    def _loop(self) -> None:
        while True:
            with self._cond:
                while self._job is None and not self._closed:
                    self._cond.wait()
                if self._closed:
                    return
                token, fn = self._job
                self._job = None
            try:
                self.results.put((token, fn(), None))
            except Exception as exc:  # reported on the Tk thread
                logger.warning("code navigation lookup failed", exc_info=True)
                self.results.put((token, None, exc))


def _same_file(a: str, b: Optional[str]) -> bool:
    if not b:
        return False
    return os.path.realpath(a) == os.path.realpath(b)


def _line_texts(refs: List[Tuple[str, int, int]], current_path: Optional[str],
                source: str) -> List[str]:
    """Source line of each reference (the current buffer wins over the disk copy)."""
    cache = {}
    out = []
    for path, line, _col in refs:
        if path not in cache:
            if _same_file(path, current_path):
                cache[path] = source.split("\n")
            else:
                try:
                    with open(path, encoding="utf-8", errors="replace") as f:
                        cache[path] = f.read().split("\n")
                except OSError:
                    cache[path] = []
        lines = cache[path]
        text = lines[line - 1].strip() if 0 < line <= len(lines) else ""
        out.append(text[:MAX_LINE_CHARS] + ("\u2026" if len(text) > MAX_LINE_CHARS else ""))
    return out


class CodeNavigation:
    """Menu commands for a window: go to definition and find references."""

    def __init__(self, window) -> None:
        self._window = window
        self._worker = _LatestWorker()
        self._generation = 0
        self._poll_id: Optional[str] = None
        self._origin = None
        self._status = ""
        self._word = ""
        self._on_done: Optional[Callable[[object], None]] = None
        self._window_list: Optional[ReferencesWindow] = None

    # -- commands -------------------------------------------------------------

    def go_to_definition(self) -> None:
        self._start("Finding definition\u2026", self._definition_job, self._show_definition)

    def find_references(self) -> None:
        self._start("Finding references\u2026", self._references_job, self._show_references)

    def shutdown(self) -> None:
        self._worker.shutdown()
        if self._poll_id is not None:
            try:
                self._window.after_cancel(self._poll_id)
            except tk.TclError:
                pass
            self._poll_id = None

    # -- request plumbing -----------------------------------------------------

    def _start(self, message: str, job_for, on_done) -> None:
        window = self._window
        editor = window._get_current_editor()
        if editor is None:
            return
        if not editor._completer.has_jedi:
            window.status_bar.set_message(JEDI_MISSING, 8000, kind="error")
            return
        source = editor.get_text()
        line, col = editor.get_cursor_position()
        word = editor.text.get("insert wordstart", "insert wordend").strip()
        self._generation += 1
        self._origin = (editor, editor.edit_version, editor.filepath)
        self._status = message
        self._on_done = on_done
        self._word = word
        window.status_bar.set_message(message, kind="info")
        self._worker.submit(self._generation,
                            job_for(editor._completer, source, line, col - 1, editor.filepath))
        if self._poll_id is None:
            self._poll_id = window.after(POLL_MS, self._poll)

    def _poll(self) -> None:
        self._poll_id = None
        latest = None
        while True:
            try:
                latest = self._worker.results.get_nowait()
            except queue.Empty:
                break
            if latest[0] == self._generation:
                break
            latest = None
        if latest is None:
            if self._on_done is not None:
                self._poll_id = self._window.after(POLL_MS, self._poll)
            return
        _token, result, error = latest
        on_done, self._on_done = self._on_done, None
        self._clear_status()
        if error is not None:
            self._window.status_bar.set_message(f"Lookup failed: {error}", 5000, kind="error")
            return
        if not self._origin_unchanged():
            return  # the user moved on: this answer is for a different place
        on_done(result)

    def _origin_unchanged(self) -> bool:
        editor, version, filepath = self._origin
        try:
            return (editor.winfo_exists() and self._window._get_current_editor() is editor
                    and editor.edit_version == version and editor.filepath == filepath)
        except tk.TclError:
            return False

    def _clear_status(self) -> None:
        bar = self._window.status_bar
        if bar.message_var.get() == self._status:
            bar.set_message("")

    # -- jobs (run on the worker thread: no Tk) --------------------------------

    @staticmethod
    def _definition_job(completer, source, line, col, filepath):
        return lambda: completer.get_definition(source, line, col, filepath)

    @staticmethod
    def _references_job(completer, source, line, col, filepath):
        def run():
            refs = completer.get_references(source, line, col, filepath)[:MAX_REFERENCES]
            return list(zip(refs, _line_texts(refs, filepath, source), strict=True))
        return run

    # -- results (Tk thread) --------------------------------------------------

    def _show_definition(self, definition) -> None:
        if not definition:
            self._window.status_bar.set_message("Definition not found", 3000)
            return
        path, line, col = definition
        self.open_location(path, line, col)

    def _show_references(self, found) -> None:
        window = self._window
        if not found:
            window.status_bar.set_message("No references found", 3000)
            return
        rows: List[Reference] = []
        root = getattr(window, "_project_path", None)
        for (path, line, col), text in found:
            absolute = os.path.abspath(path)
            if root and absolute.startswith(os.path.abspath(root) + os.sep):
                shown = os.path.relpath(absolute, root)
            else:
                home = os.path.expanduser("~")
                shown = "~" + absolute[len(home):] if absolute.startswith(home + os.sep) else absolute
            rows.append((shown, line, col, text, path))
        rows.sort(key=lambda r: (r[0], r[1], r[2]))
        if self._window_list is None or not self._window_list.winfo_exists():
            self._window_list = ReferencesWindow(window.parent, self.open_location)
        self._window_list.set_references(self._word, rows)
        self._window_list.lift()

    def open_location(self, path: str, line: int, col: int) -> None:
        """Open ``path`` and put the cursor at 1-based ``line``, 0-based ``col``."""
        window = self._window
        current = window._get_current_editor()
        if current is None or not _same_file(path, current.filepath):
            window._open_file(path)
            current = window._get_current_editor()
            if current is None or not _same_file(path, current.filepath):
                return
        current.set_cursor_position(line, col + 1)
        current.focus()

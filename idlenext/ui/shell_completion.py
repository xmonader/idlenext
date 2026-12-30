"""Tab and Ctrl+Space completion at the shell prompt.

An idle worker is asked for the names in its live namespace; it looks them up
without running user code. When it cannot answer (running code, not started,
or an expression that is not a plain dotted name) Jedi reads the shell history.
"""

import json
import re
import tkinter as tk
from typing import List, Optional

from idlenext.services.completion.completer import (
    JEDI_MISSING_EVENT, Completer, Completion, word_typed_since)
from idlenext.services.completion.popup import CompletionPopup

# "a.b." followed by the partial word being completed
_CHAIN = re.compile(r"((?:[^\W\d]\w*\.)*)(\w*)$")
_POLL_MS = 30


class ShellCompletion:
    """Owns the shell's completion popup and the request behind it."""

    def __init__(self, shell) -> None:
        self.shell = shell
        self.text = shell.text
        self.completer = Completer()
        self.popup = CompletionPopup(self.text, on_select=self._insert,
                                     on_need_details=self._request_details)
        self._request_id = 0
        # (insert index, line prefix) of the request in flight, else None
        self._asked: Optional[tuple] = None
        self._items: List[Completion] = []  # the answer the popup narrows
        self._items_at: Optional[tuple] = None
        self._narrowed_at: Optional[tuple] = None  # cursor the popup was filtered for
        self._poll_id: Optional[str] = None
        self.text.bind("<KeyRelease>", self._on_key_release, add="+")
        self.text.bind("<Button-1>", lambda _e: self.dismiss(), add="+")
        self.text.bind("<FocusOut>", self._on_focus_out, add="+")

    # -- keys -----------------------------------------------------------------

    def handle_key(self, keysym: str) -> bool:
        """Let an open popup take Up, Down, Return, Tab or Escape."""
        if keysym == "Escape":
            was_busy = self._asked is not None or self.popup.is_visible()
            self.dismiss()
            return was_busy
        if not self.popup.is_visible():
            return False
        if keysym in ("Up", "Down"):
            self.popup.move_selection(-1 if keysym == "Up" else 1)
        else:
            self.popup.select_current()
        return True

    def request(self) -> None:
        """Ask for completions of the word before the cursor."""
        if not self.completer.has_jedi:
            self.text.event_generate(JEDI_MISSING_EVENT)
        index = self.text.index("insert")
        prefix = self.text.get("prompt_end", "insert")
        self.dismiss()
        self._asked = (index, prefix)
        line = prefix.split("\n")[-1]
        chain = _CHAIN.search(line)
        base = chain.group(1)[:-1]
        plain = not line[:chain.start()].endswith(".")  # not f().x or a[0].x
        if not (plain and self.shell.ask_worker_names(self._request_id, base)):
            self._ask_jedi()

    def _ask_jedi(self) -> None:
        lines = self.shell.get_history() + self._asked[1].split("\n")
        self.completer.submit(self._request_id, "\n".join(lines), len(lines),
                              len(lines[-1]))
        self._schedule_poll()

    def worker_answered(self, request_id: int, names) -> None:
        """Names from the worker; None means it could not resolve them."""
        if request_id != self._request_id or self._asked is None:
            return
        if names is None:
            self._ask_jedi()
            return
        self._show([Completion(name=name, type=kind) for name, kind in names])

    # -- popup ----------------------------------------------------------------

    def _show(self, items: List[Completion]) -> None:
        asked, self._asked = self._asked, None
        if self._word_since(asked) is None:
            return  # the line changed: this answer is for something else
        self._items, self._items_at = items, asked
        self._narrow()

    def _word_since(self, asked: tuple) -> Optional[str]:
        """The word to complete now, or None if ``asked`` no longer fits."""
        index = self.text.index("insert")
        prefix = self.text.get("prompt_end", "insert")
        if word_typed_since(asked[0], asked[1], index, prefix) is None:
            return None
        return re.search(r"\w*$", prefix).group()

    def _cursor(self) -> tuple:
        return self.text.index("insert"), self.text.get("prompt_end", "insert")

    def _narrow(self) -> None:
        self._narrowed_at = self._cursor()
        word = self._word_since(self._items_at)
        bbox = self.text.bbox("insert")
        matches = [] if word is None else [
            c for c in self._items
            if c.name.lower().startswith(word.lower())
            and (word.startswith("_") or not c.name.startswith("_"))]
        if not matches or not bbox:
            self.popup.hide()
            return
        self.popup.show(matches, self.text.winfo_rootx() + bbox[0],
                        self.text.winfo_rooty() + bbox[1] + bbox[3])

    def _on_key_release(self, event) -> None:
        if not self.popup.is_visible() or self._cursor() == self._narrowed_at:
            return  # Up and Down move the selection, not the cursor
        if self._word_since(self._items_at) is not None:
            self._narrow()
        elif event.keysym == "BackSpace":
            self.request()  # shorter than what was asked for
        else:
            self.popup.hide()

    def _insert(self, completion: Completion) -> None:
        word = re.search(r"\w*$", self.text.get("prompt_end", "insert")).group()
        if word:
            self.text.delete(f"insert-{len(word)}c", "insert")
        self.text.insert("insert", completion.name)

    def _on_focus_out(self, _event) -> None:
        def close_if_unfocused() -> None:
            try:
                if self.text.focus_get() is not self.text:
                    self.dismiss()
            except (tk.TclError, KeyError):
                pass  # widget gone, or focus is in a popdown with no Python name
        self.text.after_idle(close_if_unfocused)

    def dismiss(self) -> None:
        """Close the popup and drop any request in flight."""
        self._request_id += 1
        self._asked = None
        self.popup.hide()

    # -- Jedi answers -----------------------------------------------------------

    def _request_details(self, rows) -> None:
        self.completer.submit_details(rows)
        self._schedule_poll()

    def _schedule_poll(self) -> None:
        if self._poll_id is None:
            self._poll_id = self.text.after(_POLL_MS, self._poll)

    def _poll(self) -> None:
        self._poll_id = None
        for request_id, items in self.completer.poll_results():
            if request_id == self._request_id and self._asked is not None:
                self._show(items)
        arrived = self.completer.poll_details()
        for completion, signature, docstring in arrived:
            completion.signature, completion.docstring = signature, docstring
            completion.resolve = None
        if arrived and self.popup.is_visible():
            self.popup.refresh_details()
        if self._asked is not None or (self.popup.is_visible()
                                       and self.popup.awaiting_details()):
            self._schedule_poll()

    def shutdown(self) -> None:
        if self._poll_id is not None:
            try:
                self.text.after_cancel(self._poll_id)
            except tk.TclError:
                pass
            self._poll_id = None
        self.completer.shutdown()


def complete_command(request_id: int, base: str) -> str:
    """The protocol line that asks the worker for the names under ``base``."""
    return json.dumps({"cmd": "complete", "id": request_id, "base": base}) + "\n"

"""Call tips for one editor: ask the completer's worker, show the answer.

A tip appears after "(" or "," is typed, follows the cursor while it is
visible, and goes away on ")", Escape, a click elsewhere or focus loss.
The editor keeps keyboard focus throughout; the popup is a separate,
non-focusable window that sits above the cursor line.
"""

import tkinter as tk
from typing import Optional, Tuple

UPDATE_DELAY_MS = 60   # cursor moves are coalesced into one request
POLL_MS = 15


class CalltipController:
    def __init__(self, editor) -> None:
        self.editor = editor
        self.popup = editor._calltip_popup
        self._req = 0
        self._ctx: Optional[Tuple[int, str]] = None  # (request id, cursor index)
        self._poll_id: Optional[str] = None
        self._update_id: Optional[str] = None

    # -- triggers -------------------------------------------------------------

    def typed_open_or_comma(self, _event=None) -> None:
        self._request()

    def typed_close(self, _event=None) -> None:
        self.dismiss()

    def cursor_moved(self) -> None:
        """Refresh a visible tip after the cursor moved (coalesced)."""
        if not self.popup.is_visible() or self._update_id is not None:
            return
        self._update_id = self.editor.after(UPDATE_DELAY_MS, self._update)

    def dismiss(self) -> None:
        """Hide the tip and ignore any answer still on its way."""
        self._req += 1
        self._ctx = None
        self._cancel("_update_id")
        self.popup.hide()

    def destroy(self) -> None:
        self._cancel("_update_id")
        self._cancel("_poll_id")

    # -- request / answer -----------------------------------------------------

    def _cancel(self, name: str) -> None:
        after_id = getattr(self, name)
        if after_id is not None:
            try:
                self.editor.after_cancel(after_id)
            except tk.TclError:
                pass
            setattr(self, name, None)

    def _update(self) -> None:
        self._update_id = None
        if self.popup.is_visible():
            self._request()

    def _request(self) -> None:
        editor = self.editor
        completer = editor._completer
        if not completer.has_jedi or editor.plain_reason:
            return
        pos = editor.text.index("insert")
        line, col = map(int, pos.split("."))
        self._req += 1
        self._ctx = (self._req, pos)
        completer.submit_signatures(self._req, editor.text.get("1.0", "end-1c"),
                                    line, col, editor.filepath)
        if self._poll_id is None:
            self._poll_id = editor.after(POLL_MS, self._poll)

    def _poll(self) -> None:
        self._poll_id = None
        ctx = self._ctx
        latest = None
        for req_id, signatures in self.editor._completer.poll_signature_results():
            if ctx is not None and req_id == ctx[0]:
                latest = signatures
        if ctx is None:
            return
        if latest is None:
            self._poll_id = self.editor.after(POLL_MS, self._poll)  # still running
            return
        self._ctx = None
        text = self.editor.text
        if text.index("insert") != ctx[1]:
            return  # the cursor moved on: a newer request is on its way
        if not latest:
            self.popup.hide()
            return
        anchor = text.index("insert")
        bracket = latest[0].bracket
        if bracket:
            candidate = f"{bracket[0]}.{bracket[1]}"
            if text.bbox(candidate) and text.bbox(candidate)[1] == (text.bbox("insert") or (0, -1))[1]:
                anchor = candidate  # same visual line: line the tip up with the "("
        box = text.bbox(anchor) or text.bbox("insert")
        if not box:
            self.popup.hide()
            return
        line_box = text.bbox("insert") or box
        self.popup.show(latest, text.winfo_rootx() + box[0], text.winfo_rooty() + box[1] + box[3],
                        line_top=text.winfo_rooty() + line_box[1])

"""Capturing a key combination: the event-to-key conversion and the small dialog that records it."""

import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from idlenext.core.keymap import KEYSYM_CHARS, format_key
from idlenext.ui import design
from idlenext.ui.widgets import Dialog

# Tk event state bits (X11; Alt is also 0x20000 on Windows).
_SHIFT, _CONTROL, _ALT = 0x1, 0x4, 0x8 | 0x20000

_MODIFIER_KEYSYMS = frozenset((
    "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R", "Meta_L", "Meta_R",
    "Super_L", "Super_R", "Hyper_L", "Hyper_R", "Caps_Lock", "Num_Lock", "Scroll_Lock",
    "ISO_Level3_Shift", "Mode_switch", "ISO_Level5_Shift",
))
_DISPLAY_NAMES = {"Prior": "PageUp", "Next": "PageDown", "space": "Space"}


def event_to_key(keysym: str, state: int) -> Optional[str]:
    """The display key ("Ctrl+Shift+K") for a key press, or None for a bare modifier key.

    A character key that Shift produced (exclam, plus, ...) is shown without
    Shift, since the keysym already says it; letters keep Shift.
    """
    if keysym in _MODIFIER_KEYSYMS:
        return None
    mods = []
    if state & _CONTROL:
        mods.append("Ctrl")
    if state & _ALT:
        mods.append("Alt")
    shift = bool(state & _SHIFT)
    if keysym == "ISO_Left_Tab":
        keysym, shift = "Tab", True
    if len(keysym) == 1:
        key = keysym.upper()
    elif keysym in KEYSYM_CHARS and keysym != "space":
        key = KEYSYM_CHARS[keysym]
        shift = False
    else:
        key = _DISPLAY_NAMES.get(keysym, keysym)
    if shift:
        mods.append("Shift")
    return format_key(tuple(mods), key)


def tk_accepts(widget: tk.Misc, seq: str) -> bool:
    """True if Tk accepts ``seq`` as an event pattern."""
    try:
        widget.bind_class("IdleNextKeyProbe", seq, lambda e: None)
        widget.bind_class("IdleNextKeyProbe", seq, "")
    except tk.TclError:
        return False
    return True


class KeyCaptureDialog(Dialog):
    """Waits for one key combination and hands it to ``on_key``; Escape alone cancels."""

    def __init__(self, parent, command_label: str, on_key: Callable[[str], None]):
        super().__init__(parent, "Change shortcut")
        self._on_key = on_key
        self._done = False
        body = self.body
        self.title_label(command_label, body).pack(anchor="w")
        ttk.Label(body, text="Press the new key combination.", style="Dialog.TLabel").pack(
            anchor="w", pady=(design.SP_3, 0))
        ttk.Label(body, text="Escape cancels.", style="DialogMuted.TLabel").pack(
            anchor="w", pady=(design.SP_1, design.SP_3))
        self.add_buttons(None, [("Cancel", self.destroy)], cancel=self.destroy)
        self.buttons["Cancel"].configure(takefocus=0)
        self.bind("<KeyPress>", self._on_press)
        self.present(self)

    def _finish(self, key: Optional[str]) -> None:
        if self._done:
            return
        self._done = True
        self.destroy()
        if key is not None:
            self._on_key(key)

    def _on_press(self, event) -> str:
        key = event_to_key(event.keysym, event.state)
        if key is not None:  # a modifier alone: keep waiting for the key that goes with it
            self._finish(key)
        return "break"

    def _on_return(self, event=None) -> str:
        self._on_press(event)
        return "break"

    def _on_escape(self, event=None) -> str:
        if event is not None and event.state & (_CONTROL | _ALT):
            return self._on_press(event)
        self._finish(None)
        return "break"

"""Status bar widget for IdleNext.

A slim, flat strip: transient messages and run/debug state on the left,
file/cursor facts on the right. Items are separated by spacing, not bevels;
items with an action highlight on hover.
"""

import tkinter as tk
from typing import Callable, Optional, Tuple

from idlenext.core.utils import detect_python
from idlenext.ui import design
from idlenext.ui.widgets import Tooltip

BAR_HEIGHT = 24

_ERROR_WORDS = ("error", "failed", "could not", "not saved", "were not saved")
_ICONS = {"success": "✓", "error": "✕"}


def classify_message(message: str) -> str:
    """Guess a message kind ('success', 'error' or 'info') from its text."""
    low = message.lower()
    if low.startswith("saved"):
        return "success"
    if any(word in low for word in _ERROR_WORDS):
        return "error"
    return "info"


class StatusItem(tk.Label):
    """A flat status bar item; clickable (with hover) once an action is set."""

    def __init__(self, parent, bar: "StatusBar", fg_key: str = "text_muted",
                 font_name: str = "ui_small", **kwargs):
        super().__init__(parent, borderwidth=0, highlightthickness=0,
                         padx=design.SP_2, **kwargs)
        self._bar = bar
        self._fg_key = fg_key
        self._action: Optional[Callable[[], None]] = None
        self._hover = False
        self.configure(font=design.font(self, font_name))
        self.bind("<Enter>", self._on_enter, add="+")
        self.bind("<Leave>", self._on_leave, add="+")
        self.bind("<Button-1>", self._on_click, add="+")

    def set_action(self, action: Optional[Callable[[], None]]) -> None:
        self._action = action
        self.configure(cursor="hand2" if action else "")
        self.apply_colors()

    @property
    def clickable(self) -> bool:
        return self._action is not None

    def set_fg_key(self, key: str) -> None:
        self._fg_key = key
        self.apply_colors()

    def apply_colors(self) -> None:
        t = design.current(self)
        hovered = self._hover and self.clickable
        self.configure(
            background=t["hover_bg"] if hovered else t["window_bg"],
            foreground=t["text"] if hovered and self._fg_key == "text_muted"
            else t[self._fg_key])

    def invoke(self) -> None:
        if self._action:
            self._action()

    def _on_enter(self, _event) -> None:
        self._hover = True
        self.apply_colors()

    def _on_leave(self, _event) -> None:
        self._hover = False
        self.apply_colors()

    def _on_click(self, _event) -> None:
        self.invoke()


class StatusBar(tk.Frame):
    """Status bar: messages and run state left; cursor, indent, encoding right."""

    def __init__(self, parent):
        super().__init__(parent, borderwidth=0, highlightthickness=0)
        self._message_timer: Optional[str] = None
        self._on_goto_line: Optional[Callable[[], None]] = None
        self._on_stop: Optional[Callable[[], None]] = None
        self._on_python: Optional[Callable[[], None]] = None
        self._python_tip = ""

        self.position_var = tk.StringVar(master=self, value="Ln 1, Col 1")
        self.indent_var = tk.StringVar(master=self, value="Spaces: 4")
        self.encoding_var = tk.StringVar(master=self, value="UTF-8")
        self.newline_var = tk.StringVar(master=self, value="LF")
        _, version = detect_python()
        self.python_var = tk.StringVar(master=self, value=f"Python {version}")
        self.mode_var = tk.StringVar(master=self, value="INS")
        self.selection_var = tk.StringVar(master=self, value="")
        self.modified_var = tk.StringVar(master=self, value="")
        self.message_var = tk.StringVar(master=self, value="")
        self.run_var = tk.StringVar(master=self, value="")
        self.debug_var = tk.StringVar(master=self, value="")
        self.problems_var = tk.StringVar(master=self, value="")
        self.problem_text_var = tk.StringVar(master=self, value="")

        self._hairline = tk.Frame(self, height=1, borderwidth=0,
                                  highlightthickness=0)
        self._hairline.pack(fill="x", side="top")
        self._row = tk.Frame(self, height=BAR_HEIGHT - 1, borderwidth=0,
                             highlightthickness=0)
        self._row.pack(fill="x", side="top")
        self._row.pack_propagate(False)

        row = self._row
        self.python_label = StatusItem(row, self, textvariable=self.python_var)
        self.newline_label = StatusItem(row, self, textvariable=self.newline_var)
        self.encoding_label = StatusItem(row, self, textvariable=self.encoding_var)
        self.indent_label = StatusItem(row, self, textvariable=self.indent_var)
        self.position_label = StatusItem(row, self, textvariable=self.position_var)
        self.selection_label = StatusItem(row, self, textvariable=self.selection_var)
        self.modified_label = StatusItem(row, self, textvariable=self.modified_var)
        self.mode_label = StatusItem(row, self, textvariable=self.mode_var)
        self.run_label = StatusItem(row, self, fg_key="accent_text",
                                    textvariable=self.run_var)
        self.stop_label = StatusItem(row, self, fg_key="error", text="\u25A0 Stop")
        self.debug_label = StatusItem(row, self, fg_key="warning",
                                      textvariable=self.debug_var)
        self.problems_label = StatusItem(row, self, textvariable=self.problems_var)
        self.problem_text_label = StatusItem(row, self, fg_key="error",
                                             textvariable=self.problem_text_var)
        self.message_icon = StatusItem(row, self, fg_key="text_muted")
        self.message_label = StatusItem(row, self, textvariable=self.message_var)
        self.message_label.configure(anchor="w")
        self._message_kind = "info"

        self._items = (self.python_label, self.newline_label, self.encoding_label,
                       self.indent_label, self.position_label, self.selection_label,
                       self.modified_label, self.mode_label, self.run_label,
                       self.stop_label, self.debug_label, self.problems_label,
                       self.problem_text_label, self.message_icon, self.message_label)

        # Which optional items are visible; layout is rebuilt from these flags
        # so pack order is always deterministic.
        self._visible = {self.selection_label: False, self.modified_label: False,
                         self.mode_label: False, self.run_label: False,
                         self.stop_label: False, self.debug_label: False,
                         self.problems_label: False, self.problem_text_label: False,
                         self.message_icon: False}
        self._layout()

        self.stop_label.set_action(self._click_stop)
        self.position_label.set_action(self._click_goto)
        self.python_label.set_action(self._click_python)
        self._python_tooltip = Tooltip(self.python_label, lambda: self._python_tip)

        self._apply_colors()
        top = self.winfo_toplevel()
        self._event_binding = top.bind(design.APPEARANCE_EVENT,
                                       self._on_appearance, add="+")

    # Theming

    def _on_appearance(self, _event=None) -> None:
        try:
            if self.winfo_exists():
                self._apply_colors()
        except tk.TclError:
            pass

    def _apply_colors(self) -> None:
        t = design.current(self)
        for w in (self, self._row):
            w.configure(background=t["window_bg"])
        self._hairline.configure(background=t["border"])
        for item in self._items:
            item.apply_colors()
        self._paint_message()

    # Cursor / file facts

    def set_callbacks(self, on_goto_line: Optional[Callable[[], None]] = None,
                      on_stop: Optional[Callable[[], None]] = None) -> None:
        """Register actions for the Ln/Col item and the Stop affordance."""
        self._on_goto_line = on_goto_line
        self._on_stop = on_stop

    def set_python_action(self, on_click: Optional[Callable[[], None]]) -> None:
        """Register the action for clicking the interpreter item."""
        self._on_python = on_click

    def _click_python(self) -> None:
        if self._on_python:
            self._on_python()

    def set_interpreter(self, label: str, tip: str = "") -> None:
        """Show the active interpreter, e.g. 'Python 3.11 (.venv)'; ``tip`` is its path."""
        self.python_var.set(label)
        self._python_tip = tip

    def _click_goto(self) -> None:
        if self._on_goto_line:
            self._on_goto_line()

    def _click_stop(self) -> None:
        if self._on_stop:
            self._on_stop()

    def set_position(self, line: int, col: int) -> None:
        """Update cursor position display."""
        self.position_var.set(f"Ln {line}, Col {col}")

    def set_selection(self, lines: int = 0, chars: int = 0) -> None:
        """Update selection info display."""
        if lines > 0 or chars > 0:
            if lines > 1:
                self.selection_var.set(f"{lines} lines, {chars} chars")
            else:
                self.selection_var.set(f"{chars} chars")
        else:
            self.selection_var.set("")
        self._set_visible(self.selection_label, bool(self.selection_var.get()))

    def set_encoding(self, encoding: str) -> None:
        """Update encoding display."""
        self.encoding_var.set(encoding.upper())

    def set_newline(self, newline: str) -> None:
        """Update line ending display from the file's newline string."""
        self.newline_var.set({"\r\n": "CRLF", "\r": "CR"}.get(newline, "LF"))

    def set_indent(self, use_tabs: bool, width: int) -> None:
        """Update indentation display."""
        self.indent_var.set("Tabs: %d" % width if use_tabs else "Spaces: %d" % width)

    def set_mode(self, insert_mode: bool) -> None:
        """Update insert/overwrite mode; the item only shows in overwrite mode."""
        self.mode_var.set("INS" if insert_mode else "OVR")
        self._set_visible(self.mode_label, not insert_mode)

    def set_modified(self, modified: bool) -> None:
        """Update modified indicator."""
        self.modified_var.set("● Modified" if modified else "")
        self._set_visible(self.modified_label, modified)

    def _set_visible(self, item: StatusItem, visible: bool) -> None:
        if self._visible[item] != visible:
            self._visible[item] = visible
            self._layout()

    def _layout(self) -> None:
        """Pack visible items: right side right-to-left, left side left-to-right."""
        for item in self._items:
            item.pack_forget()
        right = (self.python_label, self.newline_label, self.encoding_label,
                 self.indent_label, self.mode_label, self.position_label,
                 self.modified_label, self.selection_label, self.problems_label)
        for item in right:
            if self._visible.get(item, True):
                item.pack(side="right", fill="y")
        for item in (self.run_label, self.stop_label, self.debug_label,
                     self.problem_text_label, self.message_icon):
            if self._visible[item]:
                item.pack(side="left", fill="y")
        self.message_label.pack(side="left", fill="both", expand=True)

    def set_python_version(self, version: str) -> None:
        """Update Python version display."""
        self.python_var.set(f"Python {version}")

    # Messages

    def set_message(self, message: str, duration: Optional[int] = None,
                    kind: Optional[str] = None) -> None:
        """Show a message on the left, optionally clearing after ``duration`` ms.

        ``kind`` is 'info', 'success' or 'error'; inferred from the text if omitted.
        """
        # A newer message must not be wiped by an older message's timer.
        if self._message_timer is not None:
            self.after_cancel(self._message_timer)
            self._message_timer = None
        self.message_var.set(message)
        self._message_kind = (kind or classify_message(message)) if message else "info"
        self._paint_message()
        if duration:
            self._message_timer = self.after(duration, self._clear_message)

    def _clear_message(self) -> None:
        self._message_timer = None
        self.message_var.set("")
        self._message_kind = "info"
        self._paint_message()

    def _show_message_icon(self, glyph: str) -> None:
        self.message_icon.configure(text=glyph)
        self.message_label.configure(padx=0 if glyph else design.SP_2)
        self._set_visible(self.message_icon, bool(glyph))

    def _paint_message(self) -> None:
        kind = self._message_kind
        key = {"success": "success", "error": "error"}.get(kind, "text_muted")
        glyph = _ICONS.get(kind, "") if self.message_var.get() else ""
        self._show_message_icon(glyph)
        self.message_icon.set_fg_key(key)
        self.message_label.set_fg_key(key)

    # Run / debug state

    def set_running(self, label: Optional[str]) -> None:
        """Show '\u25CF Running <label>' plus a Stop item; ``None`` hides both.

        An empty label gives an unnamed run ('\u25CF Running').
        """
        if label is None:
            self.run_var.set("")
        else:
            self.run_var.set(f"\u25CF Running {label}".rstrip())
        self._set_visible(self.run_label, label is not None)
        self._set_visible(self.stop_label, label is not None)

    def set_debug_state(self, text: Optional[str]) -> None:
        """Show a debugging state such as 'Debugging \u2014 paused at line 4'."""
        self.debug_var.set(text or "")
        self._set_visible(self.debug_label, bool(text))

    # Live error checking

    def set_problems(self, counts: Optional[Tuple[int, int]],
                     on_click: Optional[Callable[[], None]] = None) -> None:
        """Show '(errors) (warnings)' counts, or hide the item when ``counts`` is None."""
        if counts is None:
            self.problems_var.set("")
        else:
            errors, warnings = counts
            self.problems_var.set(f"\u2715 {errors}  \u25B2 {warnings}")
            self.problems_label.set_fg_key(
                "error" if errors else "warning" if warnings else "text_muted")
            self.problems_label.set_action(on_click)
        self._set_visible(self.problems_label, counts is not None)

    def set_problem_text(self, text: Optional[str], is_error: bool = True) -> None:
        """Show the message of the problem on the cursor's line; None hides it."""
        self.problem_text_var.set(text or "")
        if text:
            self.problem_text_label.set_fg_key("error" if is_error else "warning")
        self._set_visible(self.problem_text_label, bool(text))

"""Tests for shared widgets and dialog chrome (requires a display)."""

import tkinter as tk
from tkinter import ttk

import pytest

from idlenext.ui import design
from idlenext.ui.widgets import Dialog, PlaceholderEntry, Tooltip


@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    design.apply_appearance(r, "light")
    r.geometry("600x400+200+150")
    r.update()
    _pump(r, 150)  # let the window manager place the window
    yield r
    r.destroy()


def _pump(root, ms):
    done = []
    root.after(ms, lambda: done.append(1))
    while not done:
        root.update()


def test_tooltip_shows_after_delay_and_hides_on_leave(root):
    b = ttk.Button(root, text="x")
    b.pack()
    root.update()
    tip = Tooltip(b, "Hello", delay=60)
    b.event_generate("<Enter>")
    assert not tip.is_visible()
    _pump(root, 150)
    assert tip.is_visible()
    b.event_generate("<Leave>")
    assert not tip.is_visible()


def test_tooltip_leave_before_delay_never_shows(root):
    b = ttk.Button(root, text="x")
    b.pack()
    tip = Tooltip(b, "Hello", delay=80)
    b.event_generate("<Enter>")
    b.event_generate("<Leave>")
    _pump(root, 160)
    assert not tip.is_visible()


def test_tooltip_show_at_uses_given_text_and_hides(root):
    b = ttk.Button(root, text="x")
    b.pack()
    root.update()
    tip = Tooltip(b, "", delay=40)
    tip.show_at("Tab path", 100, 100)
    assert not tip.is_visible()
    _pump(root, 120)
    assert tip.is_visible()
    tip.hide()
    assert not tip.is_visible()
    tip.show_at("Gone", 0, 0)
    tip.hide()  # cancels the pending show
    _pump(root, 120)
    assert not tip.is_visible()


class _D(Dialog):
    def __init__(self, parent):
        super().__init__(parent, "T")
        self.log = []
        self.entry = ttk.Entry(self.body)
        self.entry.pack()
        self.add_buttons(("OK", lambda: self.log.append("ok")),
                         [("Other", lambda: self.log.append("other"))],
                         cancel=lambda: (self.log.append("cancel"), self.destroy()))
        self.present(self.entry)


def test_dialog_enter_is_primary_escape_cancels(root):
    d = _D(root)
    d.update()
    assert d.focus_get() == d.entry
    d.entry.event_generate("<Return>")
    assert d.log == ["ok"]
    d.buttons["Other"].focus_set()
    d.update()
    d.event_generate("<Return>")
    d.entry.event_generate("<Escape>")
    assert d.log[-1] == "cancel"
    assert not d.winfo_exists()


def test_dialog_centered_and_transient(root):
    d = _D(root)
    d.update()
    cx = d.winfo_rootx() + d.winfo_width() // 2
    assert abs(cx - (root.winfo_rootx() + root.winfo_width() // 2)) <= 60
    assert str(d.transient()) == str(root)
    d.destroy()


def test_theme_switch_recolours_open_dialog(root):
    d = _D(root)
    light = d.cget("background")
    design.apply_appearance(root, "dark")
    root.update()
    assert d.cget("background") == design.DARK["elevated_bg"] != light
    assert ttk.Style(root).lookup("Dialog.TLabel", "background") == design.DARK["elevated_bg"]
    d.destroy()


def test_placeholder_entry_hint_toggles_and_is_not_value(root):
    e = PlaceholderEntry(root, placeholder="Search")
    e.pack()
    root.update()
    assert e._hint.winfo_ismapped()
    assert e.get() == ""
    e.insert(0, "a")
    root.update()
    assert not e._hint.winfo_ismapped()


def test_find_dialog_enter_finds_whole_word_wraps_and_counts(root):
    from idlenext.ui.dialogs.find_replace import FindReplaceDialog
    calls = []
    d = FindReplaceDialog(root, on_find=lambda *a: calls.append(a) or "1.0",
                          on_count=lambda *a: (3, 12))
    d.update()
    d.find_var.set("a.b")
    d.word_var.set(True)
    d.find_entry.event_generate("<Return>")
    assert calls == [(r"\b(?:a\.b)\b", False, True)]
    assert d.status_var.get() == "3 of 12"
    d.find_entry.event_generate("<Escape>")
    assert not d.winfo_exists()


def test_find_dialog_invalid_regex_uses_error_style(root):
    import re
    from idlenext.ui.dialogs.find_replace import FindReplaceDialog

    def bad(*a):
        raise re.error("boom")
    d = FindReplaceDialog(root, on_find=bad)
    d.find_var.set("(")
    d._do_find()
    assert str(d.status_label.cget("style")) == "DialogError.TLabel"
    d.destroy()

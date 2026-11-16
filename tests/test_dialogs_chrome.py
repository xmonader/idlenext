"""Keyboard behaviour and theming of the simple dialogs (requires a display)."""

import tkinter as tk
from tkinter import ttk

import pytest

from idlenext import __version__
from idlenext.ui import design
from idlenext.ui.dialogs import AboutDialog, GotoLineDialog


@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    design.apply_appearance(r, "light")
    r.geometry("800x500+200+150")
    r.update()
    yield r
    r.destroy()


def test_goto_enter_jumps_and_closes(root):
    got = []
    d = GotoLineDialog(root, 3, 50, on_goto=got.append)
    d.update()
    assert d.focus_get() == d.line_entry
    d.line_var.set("42")
    d.line_entry.event_generate("<Return>")
    assert got == [42] and not d.winfo_exists()


@pytest.mark.parametrize("raw,msg", [("abc", "valid number"), ("0", "between 1 and 50"),
                                     ("51", "between 1 and 50"), ("", "valid number")])
def test_goto_invalid_stays_open_with_inline_error(root, raw, msg):
    got = []
    d = GotoLineDialog(root, 1, 50, on_goto=got.append)
    d.update()
    d.line_var.set(raw)
    d.line_entry.event_generate("<Return>")
    assert got == [] and d.winfo_exists()
    assert msg in d.error_var.get()
    d.line_var.set("5")  # editing clears the error
    assert d.error_var.get() == ""
    d.destroy()


def test_goto_escape_cancels(root):
    got = []
    d = GotoLineDialog(root, 1, 50, on_goto=got.append)
    d.update()
    d.line_entry.event_generate("<Escape>")
    assert got == [] and not d.winfo_exists()


def test_about_shows_version_and_closes_on_enter_and_escape(root):
    d = AboutDialog(root)
    d.update()
    texts = [w.cget("text") for w in d.body.winfo_children() if isinstance(w, ttk.Label)]
    assert f"Version {__version__}" in texts and "IdleNext" in texts
    d.event_generate("<Return>")
    assert not d.winfo_exists()
    d = AboutDialog(root)
    d.update()
    d.event_generate("<Escape>")
    assert not d.winfo_exists()


def test_app_icon_installs_all_sizes(root):
    from idlenext.resources.icon import install_app_icon
    icons = install_app_icon(root)
    assert sorted(i.width() for i in icons) == [16, 32, 48, 64, 128]

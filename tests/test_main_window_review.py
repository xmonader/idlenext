"""Regression tests for MainWindow find/replace, path identity and save handling."""

import tkinter as tk
from tkinter import messagebox

import pytest

from idlenext.core.settings import Settings
from idlenext.ui.main_window import MainWindow


@pytest.fixture
def env(tmp_path, monkeypatch):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    win = MainWindow(root, Settings(tmp_path / "settings.json"))
    for name in ("showerror", "showwarning", "showinfo"):
        monkeypatch.setattr(messagebox, name, lambda *a, **k: None)
    yield root, win
    try:
        win.shell.shutdown()
        root.destroy()
    except tk.TclError:
        pass


def new_editor(win, text):
    win._new_file()
    ed = win._get_current_editor()
    ed.set_text(text)
    return ed


def test_replace_all_honours_case_sensitive(env):
    _, win = env
    ed = new_editor(win, "Foo foo FOO\n")
    assert win._do_replace_all("foo", "bar", True) == 1
    assert ed.get_text() == "Foo bar FOO\n"
    assert win._do_replace_all("foo", "x", False) == 2
    assert ed.get_text() == "x bar x\n"

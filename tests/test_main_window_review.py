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


def test_find_regex_selects_match_length(env):
    _, win = env
    ed = new_editor(win, "abc 12345 def\n")
    ed.text.mark_set("insert", "1.0")
    win._do_find(r"\d+", False, True)
    assert ed.text.get("sel.first", "sel.last") == "12345"


def test_replace_all_regex(env):
    _, win = env
    ed = new_editor(win, "a1 b22 c333\n")
    assert win._do_replace_all(r"\d+", "#", False, True) == 3
    assert ed.get_text() == "a# b# c#\n"
    assert win._do_replace_all("(", "x", False, True) == 0  # invalid regex: no crash


def test_replace_regex_and_literal_flag(env):
    _, win = env
    ed = new_editor(win, "a.b axb\n")
    ed.text.mark_set("insert", "1.0")
    assert win._do_replace("a.b", "Z", False, False) == 1
    assert ed.get_text() == "Z axb\n"  # literal: '.' not a wildcard
    ed.set_text("axb a.b\n")
    assert win._do_replace("a.b", "Z", False, True) == 1
    assert ed.get_text() == "Z a.b\n"  # regex: '.' matches x


def test_dialog_passes_regex_flag(env):
    from idlenext.ui.dialogs.find_replace import FindReplaceDialog
    root, _ = env
    got = []
    dlg = FindReplaceDialog(root, on_replace=lambda *a: got.append(a) or 1,
                            on_replace_all=lambda *a: got.append(a) or 1)
    dlg.find_var.set("x"); dlg.replace_var.set("y"); dlg.regex_var.set(True)
    dlg._do_replace(); dlg._do_replace_all()
    assert got == [("x", "y", False, True)] * 2
    dlg.destroy()

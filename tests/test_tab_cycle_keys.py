"""Rebinding the tab-cycling keys removes only the tab manager's own bindings."""

import tkinter as tk
from tkinter import ttk

import pytest

from idlenext.core.settings import Settings
from idlenext.ui.main_window import MainWindow
from idlenext.ui.tab_manager import TabManager


@pytest.fixture
def env(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.geometry("1000x700")
    win = MainWindow(root, Settings(tmp_path / "settings.json"))
    root.update()
    win._new_file()
    root.update()
    yield root, win
    win.shell.shutdown()
    root.destroy()


def press(root, widget, sequence):
    widget.focus_force()
    root.update()
    widget.event_generate(sequence, when="tail")
    root.update()


def kill_line_probe(root, editor):
    editor.set_text("hello world\nsecond")
    editor.text.mark_set("insert", "1.3")
    press(root, editor.text, "<Control-k>")
    return editor.text.get("1.0", "end-1c")


@pytest.mark.parametrize("opened_while_moved", [False, True])
def test_ctrl_k_guard_returns_when_next_tab_leaves_it(env, opened_while_moved):
    root, win = env
    win.keymap.assign("next_tab", "Ctrl+K")
    if opened_while_moved:
        win._new_file()
        root.update()
    editor = win._get_current_editor()
    win.keymap.reset("next_tab")
    root.update()
    assert kill_line_probe(root, editor) == "hello world\nsecond"


def test_toggle_comment_and_next_tab_can_trade_keys_and_back(env):
    root, win = env
    win._new_file()
    root.update()
    win.keymap.assign("toggle_comment", "Ctrl+Tab", swap=True)  # next_tab gets Ctrl+/
    editor = win._get_current_editor()
    assert editor.text.bind("<Control-Tab>")
    before = win.tab_manager.get_current_tab_id()
    press(root, editor.text, "<Control-slash>")
    assert win.tab_manager.get_current_tab_id() != before
    win.keymap.reset_all()
    root.update()
    editor = win._get_current_editor()
    assert editor.text.bind("<Control-slash>")
    editor.set_text("y = 1\n")
    press(root, editor.text, "<Control-slash>")
    assert editor.get_text() == "# y = 1\n"
    before = win.tab_manager.get_current_tab_id()
    press(root, win._get_current_editor().text, "<Control-Tab>")
    assert win.tab_manager.get_current_tab_id() != before


@pytest.mark.parametrize("add", ["+", None], ids=["appended", "replacing"])
def test_a_handler_someone_else_bound_on_a_cycle_key_survives_a_rebind(root, add):
    tabs = TabManager(root)
    tabs.pack(fill="both", expand=True)
    frame = ttk.Frame(tabs)
    frame.text = tk.Text(frame)
    frame.text.pack()
    frame.pack()
    tabs.add_tab(frame)
    calls = []
    frame.text.bind("<Control-Tab>", lambda e: calls.append(1), add=add)

    tabs.set_cycle_keys(["<Control-j>"], ["<Control-Shift-J>"])

    root.deiconify()
    root.update()
    press(root, frame.text, "<Control-Tab>")
    assert calls == [1]
    assert frame.text.bind("<Control-j>")

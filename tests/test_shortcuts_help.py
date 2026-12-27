"""Keyboard shortcuts window: F1 and Help menu open it, rows come from the menus, search filters."""

import tkinter as tk

import pytest

from idlenext.core.settings import Settings
from idlenext.ui import main_window as main_window_module
from idlenext.ui.dialogs.shortcuts import KeyboardShortcutsDialog
from idlenext.ui.main_window import MainWindow


@pytest.fixture
def env(tmp_path, monkeypatch):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.geometry("1200x800")
    win = MainWindow(root, Settings(tmp_path / "settings.json"))
    root.update()
    opened = []
    real_dialog = KeyboardShortcutsDialog

    class RecordingDialog(real_dialog):
        def __init__(self, parent, rows):
            super().__init__(parent, rows)
            opened.append(self)

    monkeypatch.setattr(main_window_module, "KeyboardShortcutsDialog", RecordingDialog,
                        raising=False)
    yield root, win, opened
    try:
        win.shell.shutdown()
        root.destroy()
    except tk.TclError:
        pass


def row_tuples(dialog):
    return [(r.group, r.label, r.shortcut) for r in dialog.visible_rows()]


def test_f1_opens_the_keyboard_shortcuts_window(env):
    root, win, opened = env
    win.parent.focus_force()
    root.update()
    win.parent.event_generate("<F1>", when="tail")
    root.update()

    assert len(opened) == 1
    assert ("Edit", "Toggle comment", "Ctrl+/") in row_tuples(opened[0])


def test_help_menu_entry_opens_the_window(env):
    root, win, opened = env
    help_menu = win.nametowidget(win.menubar.entrycget(win.menubar.index("Help"), "menu"))
    help_menu.invoke(help_menu.index("Keyboard shortcuts\u2026"))
    root.update()

    assert len(opened) == 1


def test_rows_cover_every_menu_accelerator(env):
    root, win, opened = env
    win._show_shortcuts()
    root.update()
    shown = set(row_tuples(opened[0]))

    checked = 0
    for index in range(win.menubar.index("end") + 1):
        if win.menubar.type(index) != "cascade":
            continue
        menu = win.nametowidget(win.menubar.entrycget(index, "menu"))
        group = win.menubar.entrycget(index, "label")
        for i in range(menu.index("end") + 1):
            if menu.type(i) == "command" and menu.entrycget(i, "accelerator"):
                label, accel = menu.entrycget(i, "label"), menu.entrycget(i, "accelerator")
                assert (group, label, accel) in shown, f"{group} > {label} ({accel}) not listed"
                checked += 1
    assert checked > 30


def test_search_filters_rows_and_clears(env):
    root, win, opened = env
    win._show_shortcuts()
    root.update()
    dialog = opened[0]
    total = len(dialog.visible_rows())

    dialog.search_var.set("comment")
    root.update()
    assert row_tuples(dialog) == [("Edit", "Toggle comment", "Ctrl+/")]

    dialog.search_var.set("ctrl+/")
    root.update()
    assert ("Edit", "Toggle comment", "Ctrl+/") in row_tuples(dialog)

    dialog.search_var.set("zoom reset")
    root.update()
    assert row_tuples(dialog) == [("View", "Reset zoom", "Ctrl+0")]

    dialog.search_var.set("no such shortcut xyz")
    root.update()
    assert row_tuples(dialog) == []

    dialog.search_var.set("")
    root.update()
    assert len(dialog.visible_rows()) == total

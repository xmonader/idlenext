"""Format-menu commands run from the real menu and the command palette."""

import tkinter as tk

import pytest

from idlenext.core.settings import Settings
from idlenext.ui.main_window import MainWindow


@pytest.fixture
def env(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.geometry("1000x700")
    settings = Settings(tmp_path / "settings.json")
    win = MainWindow(root, settings)
    root.update()
    yield root, win
    try:
        win.shell.shutdown()
        root.destroy()
    except tk.TclError:
        pass


def invoke_menu(win, label):
    """Run a menu entry the way a click does, by its label."""
    menubar = win.menubar
    for i in range(menubar.index("end") + 1):
        if menubar.type(i) == "cascade":
            sub = menubar.nametowidget(menubar.entrycget(i, "menu"))
            for j in range(sub.index("end") + 1 if sub.index("end") is not None else 0):
                if sub.type(j) == "command" and sub.entrycget(j, "label") == label:
                    sub.invoke(j)
                    return
    raise AssertionError(f"no menu entry {label!r}")


def test_format_menu_strip_trailing_whitespace_is_one_undo_step(env):
    root, win = env
    ed = win._get_current_editor()
    ed.set_text("x = 1   \ny\t\n")
    ed.text.edit_reset()
    invoke_menu(win, "Strip trailing whitespace")
    assert ed.get_text() == "x = 1\ny\n"
    win._undo()
    assert ed.get_text() == "x = 1   \ny\t\n"


def test_format_menu_tabify_and_untabify_entries_exist(env):
    root, win = env
    ed = win._get_current_editor()
    ed.set_text("        x\n")
    ed.text.edit_reset()
    invoke_menu(win, "Tabify region")
    assert ed.get_text() == "\t\tx\n"
    invoke_menu(win, "Untabify region")
    assert ed.get_text() == "        x\n"

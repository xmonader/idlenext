"""A tab renders as tab_width columns of the editor font, in every open editor."""

import tkinter as tk
import tkinter.font as tkfont

import pytest

from idlenext.core.settings import Settings
from idlenext.ui.main_window import MainWindow


@pytest.fixture
def env(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.geometry("1200x800")
    win = MainWindow(root, Settings(tmp_path / "settings.json"))
    root.update()
    win._new_file()
    root.update()
    yield root, win
    try:
        win.shell.shutdown()
        root.destroy()
    except tk.TclError:
        pass


def editor(win):
    return win._editors[win.tab_manager.get_current_tab_id()]


def tab_columns(root, ed):
    """How many "0" characters wide the leading tab of line 1 is drawn."""
    ed.set_text("\tx\n")
    root.update()
    shown = ed.text.bbox("1.1")[0] - ed.text.bbox("1.0")[0]
    return shown / tkfont.Font(font=ed.text.cget("font")).measure("0")


def test_tab_renders_as_the_tab_width_setting(env):
    root, win = env
    win.settings.set("tab_width", 4)
    win._apply_theme()
    assert tab_columns(root, editor(win)) == pytest.approx(4, abs=0.1)


def test_new_indent_width_reaches_every_open_editor(env, monkeypatch):
    root, win = env
    win._new_file()
    root.update()
    monkeypatch.setattr("idlenext.ui.main_window.simpledialog.askinteger",
                        lambda *a, **k: 2)
    win._change_indent_width()
    assert len(win._editors) >= 2
    for ed in win._editors.values():
        assert tab_columns(root, ed) == pytest.approx(2, abs=0.1)


def test_tab_width_follows_font_zoom(env):
    root, win = env
    win.settings.set("tab_width", 4)
    win._apply_theme()
    win._zoom_in()
    win._zoom_in()
    root.update()
    assert tab_columns(root, editor(win)) == pytest.approx(4, abs=0.1)

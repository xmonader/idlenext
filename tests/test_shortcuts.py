"""App shortcuts must run exactly once and never fall through to Tk's Text bindings."""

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


def focus(root, widget):
    widget.focus_force()
    root.update()
    assert root.focus_get() is widget


def press(root, widget, seq):
    widget.event_generate(seq)
    root.update()


def stub(win, monkeypatch, name):
    calls = []
    monkeypatch.setattr(win, name, lambda *a, **k: calls.append(name))
    return calls


@pytest.mark.parametrize("seq,method", [
    ("<Control-o>", "_open_file"),
    ("<Control-h>", "_show_replace"),
    ("<Control-f>", "_show_find"),
    ("<Control-g>", "_show_goto"),
    ("<Control-n>", "_new_file"),
])
def test_shortcut_runs_once_and_does_not_edit_editor(env, monkeypatch, seq, method):
    root, win = env
    ed = win._get_current_editor()
    ed.set_text("abc\ndef\n")
    ed.text.mark_set("insert", "1.2")
    calls = stub(win, monkeypatch, method)
    focus(root, ed.text)
    before = ed.get_text()
    press(root, ed.text, seq)
    assert calls == [method]
    assert ed.get_text() == before
    assert ed.text.index("insert") == "1.2"


def test_select_all_selects_text_once(env):
    root, win = env
    ed = win._get_current_editor()
    ed.set_text("abc\ndef")
    focus(root, ed.text)
    press(root, ed.text, "<Control-a>")
    assert ed.text.get("sel.first", "sel.last").rstrip("\n") == "abc\ndef"


@pytest.mark.parametrize("seq", ["<Control-d>", "<Control-k>"])
def test_ctrl_d_and_k_are_harmless_in_editor(env, seq):
    root, win = env
    ed = win._get_current_editor()
    ed.set_text("abc\ndef\n")
    ed.text.mark_set("insert", "1.1")
    focus(root, ed.text)
    press(root, ed.text, seq)
    assert ed.get_text() == "abc\ndef\n"


@pytest.mark.parametrize("seq", ["<Control-y>", "<Control-Shift-Z>"])
def test_both_redo_keys_redo(env, seq):
    root, win = env
    ed = win._get_current_editor()
    ed.text.insert("1.0", "hello")
    ed.text.edit_separator()
    focus(root, ed.text)
    press(root, ed.text, "<Control-z>")
    assert ed.get_text() == ""
    press(root, ed.text, seq)
    assert ed.get_text() == "hello"


def test_ctrl_y_does_not_paste_when_nothing_to_redo(env):
    root, win = env
    ed = win._get_current_editor()
    root.clipboard_clear()
    root.clipboard_append("PASTED")
    focus(root, ed.text)
    press(root, ed.text, "<Control-y>")
    assert "PASTED" not in ed.get_text()


def test_labels_agree_on_redo(env):
    root, win = env
    menu = win.menubar.nametowidget(win.menubar.entrycget(2, "menu"))
    labels = {menu.entrycget(i, "label"): menu.entrycget(i, "accelerator")
              for i in range(menu.index("end") + 1) if menu.type(i) == "command"}
    assert labels["Redo"] == "Ctrl+Y"
    palette = {c.name: c.shortcut for c in win._get_all_commands()}
    assert palette["Redo"] == "Ctrl+Y"


@pytest.mark.parametrize("seq,method", [
    ("<Control-o>", "_open_file"),
    ("<Control-h>", "_show_replace"),
])
def test_shell_shortcuts_do_not_edit_shell_text(env, monkeypatch, seq, method):
    root, win = env
    calls = stub(win, monkeypatch, method)
    st = win.shell.text
    focus(root, st)
    before = st.get("1.0", "end")
    press(root, st, seq)
    assert calls == [method]
    assert st.get("1.0", "end") == before


def test_menu_toggle_comment_comments_the_current_line(env):
    root, win = env
    ed = win._get_current_editor()
    ed.set_text("x = 1\n")
    focus(root, ed.text)
    press(root, ed.text, "<Control-slash>")
    assert ed.get_text() == "# x = 1\n"
    win._toggle_comment()
    assert ed.get_text() == "x = 1\n"


def test_apply_pushes_display_preferences_to_open_editors(env):
    root, win = env
    ed = win._get_current_editor()
    win.settings.set("show_line_numbers", False, save=False)
    win._apply_theme()  # what the preferences dialog's Apply calls
    root.update()
    assert not ed.line_numbers.winfo_ismapped()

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


def test_toggle_tabs_flips_the_setting_and_the_status_bar(env):
    root, win = env
    invoke_menu(win, "Toggle tabs")
    assert win.settings.get("use_tabs") is True
    assert win.status_bar.indent_var.get() == "Tabs: 4"
    invoke_menu(win, "Toggle tabs")
    assert win.settings.get("use_tabs") is False
    assert win.status_bar.indent_var.get() == "Spaces: 4"


def test_new_indent_width_sets_tab_width_and_status_bar(env, monkeypatch):
    from tkinter import simpledialog
    root, win = env
    monkeypatch.setattr(simpledialog, "askinteger", lambda *a, **k: 2)
    invoke_menu(win, "New indent width\u2026")
    assert win.settings.tab_width == 2
    assert win.status_bar.indent_var.get() == "Spaces: 2"


def test_new_indent_width_cancel_keeps_the_width(env, monkeypatch):
    from tkinter import simpledialog
    root, win = env
    monkeypatch.setattr(simpledialog, "askinteger", lambda *a, **k: None)
    invoke_menu(win, "New indent width\u2026")
    assert win.settings.tab_width == 4


def test_format_menu_format_paragraph_entry_reflows(env):
    root, win = env
    ed = win._get_current_editor()
    ed.set_text("alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi rho sigma tau upsilon phi chi psi omega\n")
    ed.text.edit_reset()
    invoke_menu(win, "Format paragraph")
    assert all(len(line) <= 72 for line in ed.get_text().split("\n"))
    assert "\n" in ed.get_text().rstrip("\n")


def test_format_menu_comment_out_and_uncomment_round_trip(env):
    root, win = env
    ed = win._get_current_editor()
    ed.set_text("x = 1\ny = 2\n")
    ed.text.edit_reset()
    ed.text.tag_add("sel", "1.0", "2.end")
    invoke_menu(win, "Comment out region")
    assert ed.get_text() == "# x = 1\n# y = 2\n"
    ed.text.tag_add("sel", "1.0", "2.end")
    invoke_menu(win, "Uncomment region")
    assert ed.get_text() == "x = 1\ny = 2\n"


def count_edits(ed):
    """Wrap the Text widget's delete and insert; returns the call counter."""
    calls = []
    for name in ("delete", "insert"):
        original = getattr(ed.text, name)

        def wrapper(*args, _o=original, _n=name, **kw):
            calls.append(_n)
            return _o(*args, **kw)
        setattr(ed.text, name, wrapper)
    return calls


@pytest.mark.parametrize("command, expected_head", [
    ("strip_trailing_whitespace", "def f0(a):\n    return a  # c\n"),
    ("tabify_region", "def f0(a):   \n\treturn a  # c  \n"),
    ("comment_region", "# def f0(a):   \n#     return a  # c  \n"),
])
def test_format_commands_on_many_lines_edit_the_text_in_a_constant_number_of_calls(env, command, expected_head):
    root, win = env
    ed = win._get_current_editor()
    ed.set_text("".join(
        "def f%d(a):   \n    return a  # c  \n" % i for i in range(3000)))
    ed.text.tag_add("sel", "1.0", "end-1c")
    ed.text.mark_set("insert", "7.3")
    calls = count_edits(ed)
    getattr(ed, command)()
    assert len(calls) <= 2, calls
    assert ed.get_text().startswith(expected_head)
    assert ed.text.index("insert") == "7.3"
    assert ed.text.tag_ranges("sel")
    del ed.text.delete, ed.text.insert
    win._undo()
    assert ed.get_text().startswith("def f0(a):   \n    return a  # c  \n")

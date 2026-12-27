"""Run with arguments: dialog, per-file memory and sys.argv in the script."""

import textwrap
import tkinter as tk

import pytest

from idlenext.core.settings import Settings
from idlenext.ui.dialogs.run_arguments import split_arguments
from idlenext.ui.main_window import MainWindow
from tests.test_shell import wait_until


@pytest.fixture
def env(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    win = MainWindow(root, Settings(tmp_path / "settings.json"), start_empty=True)
    yield root, win
    try:
        win.shell.shutdown()
        win.debugger.stop()
        root.destroy()
    except tk.TclError:
        pass


def shell_text(win):
    return win.shell.text.get("1.0", "end-1c")


def dialog_of(root):
    for w in root.winfo_children():
        if isinstance(w, tk.Toplevel) and w.title() == "Run with arguments":
            return w
    return None


def drive_dialog(root, *steps):
    """Answer the dialog once per step: a text to accept, or None to cancel.

    Returns a list that collects what the dialog showed before each answer:
    (initial text, error text).
    """
    seen = []
    pending = list(steps)

    def tick():
        dlg = dialog_of(root)
        if dlg is None:
            if pending:
                root.after(20, tick)
            return
        seen.append((dlg.name_var.get(), dlg.error_var.get()))
        step = pending.pop(0)
        if step is None:
            dlg.destroy()
        else:
            dlg.name_var.set(step)
            dlg.error_var.set("")
            dlg._accept()
            seen.append(("", dlg.error_var.get()))
            if dialog_of(root) is not None and pending:
                root.after(20, tick)
                return
        if pending:
            root.after(20, tick)

    root.after(20, tick)
    return seen


def open_script(win, tmp_path, name="a.py"):
    path = tmp_path / name
    path.write_text(textwrap.dedent("""
        import sys
        print('ARGV', sys.argv[1:])
    """))
    win._open_file(str(path))
    return str(path)


def test_shell_run_file_passes_arguments_to_argv(env, tmp_path):
    root, win = env
    path = open_script(win, tmp_path)
    win.shell.run_file(path, ["one", "two words"])
    assert wait_until(root, lambda: "ARGV ['one', 'two words']" in shell_text(win))
    assert f"= RESTART: {path} =" in shell_text(win)


def test_split_arguments_uses_shell_quoting():
    assert split_arguments("a 'b c' \"d e\" f\\ g") == ["a", "b c", "d e", "f g"]
    assert split_arguments("") == []
    with pytest.raises(ValueError):
        split_arguments("a 'unterminated")


def test_run_menu_and_palette_list_run_with_arguments(env):
    root, win = env
    run_menu = win.nametowidget(win.menubar.entrycget(
        win.menubar.index("Run"), "menu"))
    labels = [run_menu.entrycget(i, "label")
              for i in range(run_menu.index("end") + 1)
              if run_menu.type(i) == "command"]
    assert "Run with arguments\u2026" in labels
    assert "Run with arguments\u2026" in [c.name for c in win._get_all_commands()]


def test_dialog_runs_the_file_with_the_typed_arguments(env, tmp_path):
    root, win = env
    open_script(win, tmp_path)
    drive_dialog(root, "x 'y z' --flag=1")
    win._run_file(ask_args=True)
    assert wait_until(root, lambda: "ARGV ['x', 'y z', '--flag=1']" in shell_text(win))


def test_bad_quoting_shows_an_error_and_runs_nothing(env, tmp_path):
    root, win = env
    open_script(win, tmp_path)
    seen = drive_dialog(root, "a 'oops", None)
    win._run_file(ask_args=True)
    assert any("Cannot read the arguments" in err for _, err in seen), seen
    assert "ARGV" not in shell_text(win)
    assert not win.shell.is_running()


def test_arguments_are_remembered_per_file(env, tmp_path):
    root, win = env
    first = open_script(win, tmp_path, "a.py")
    drive_dialog(root, "alpha")
    win._run_file(ask_args=True)
    assert wait_until(root, lambda: "ARGV ['alpha']" in shell_text(win))
    second = open_script(win, tmp_path, "b.py")
    seen = drive_dialog(root, None)
    win._run_file(ask_args=True)
    assert seen[0][0] == ""               # another file starts empty
    win._open_file(first)
    seen = drive_dialog(root, None)
    win._run_file(ask_args=True)
    assert seen[0][0] == "alpha"          # the first file remembers
    assert second != first


def test_plain_run_file_passes_no_arguments(env, tmp_path):
    root, win = env
    open_script(win, tmp_path)
    drive_dialog(root, "alpha")
    win._run_file(ask_args=True)
    assert wait_until(root, lambda: "ARGV ['alpha']" in shell_text(win))
    win._run_file()
    assert wait_until(root, lambda: "ARGV []" in shell_text(win))

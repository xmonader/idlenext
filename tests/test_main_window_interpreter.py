"""Interpreter selection through the real main window."""

import stat
import time
import tkinter as tk
from tkinter import messagebox

import pytest

from idlenext.core.settings import Settings
from idlenext.ui.main_window import MainWindow
from tests.helpers_env import MARKER_MODULE, make_venv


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


@pytest.fixture(scope="module")
def venv_project(tmp_path_factory):
    root = tmp_path_factory.mktemp("mwproj")
    make_venv(root / ".venv", marker="mw-venv")
    (root / "main.py").write_text(f"import {MARKER_MODULE} as m\nprint('ran in', m.NAME)\n")
    return root


def wait_until(root, cond, timeout=30.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        root.update()
        if cond():
            return True
        time.sleep(0.01)
    return False


def shell_text(win):
    return win.shell.text.get("1.0", "end-1c")


def test_status_bar_shows_project_venv_after_opening_folder(env, venv_project):
    root, win = env
    win._set_project(str(venv_project))
    assert "(.venv)" in win.status_bar.python_var.get()
    assert win.status_bar.python_var.get().startswith("Python 3.")
    assert win.shell._worker is None            # opening a folder starts nothing


def test_run_file_uses_the_project_venv(env, venv_project):
    root, win = env
    win._set_project(str(venv_project))
    win._open_file(str(venv_project / "main.py"))
    win._run_file()
    assert wait_until(root, lambda: "Process finished" in shell_text(win))
    assert "ran in mw-venv" in shell_text(win)


def test_opening_a_folder_never_executes_a_planted_interpreter(env, tmp_path):
    root, win = env
    ran = tmp_path / "executed"
    proj = tmp_path / "evil"
    (proj / ".venv" / "bin").mkdir(parents=True)
    (proj / ".venv" / "pyvenv.cfg").write_text("version = 3.12.1\n")
    fake = proj / ".venv" / "bin" / "python"
    fake.write_text(f"#!/bin/sh\ntouch {ran}\necho 'IDLENEXT_PROBE 3.12.1'\n")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    (proj / "a.py").write_text("x = 1\n")

    win._set_project(str(proj))
    win._open_file(str(proj / "a.py"))
    editor = win._get_current_editor()
    editor.set_text("import os\nos.pa")
    win.interpreter.show_picker()           # listing candidates must not run them either
    assert wait_until(root, lambda: "found" in win.interpreter._picker.status_var.get())
    win.interpreter._picker.destroy()
    root.update()
    time.sleep(0.5)
    assert "3.12.1" in win.status_bar.python_var.get()
    assert win.shell._worker is None
    assert not ran.exists(), "opening the folder executed a program from it"


def test_choosing_an_interpreter_persists_updates_status_and_restarts_shell(env, venv_project, tmp_path):
    root, win = env
    win._set_project(str(venv_project))
    win.shell.text.insert("end-1c", "1")
    win.shell._on_return(None)
    assert wait_until(root, lambda: not win.shell._worker_busy)
    old_worker = win.shell._worker
    other = tmp_path / "other"
    other_python = str(make_venv(other, marker="picked"))
    win.interpreter.on_choice(other_python, (3, 14, 0))
    assert win.project.python_interpreter == other_python
    assert "(other)" in win.status_bar.python_var.get()
    assert wait_until(root, lambda: win.shell._worker is None)
    assert "Interpreter changed to Python" in shell_text(win)
    assert old_worker is not win.shell._worker
    win.shell.text.insert("end-1c", f"import {MARKER_MODULE} as m; m.NAME")
    win.shell._on_return(None)
    assert wait_until(root, lambda: "'picked'" in shell_text(win))


def test_palette_and_run_menu_open_the_picker(env, monkeypatch):
    root, win = env
    opened = []
    monkeypatch.setattr(win.interpreter, "show_picker", lambda: opened.append(1))
    cmd = next(c for c in win._get_all_commands()
               if c.name == "Select interpreter\u2026")
    cmd.callback()
    run_menu = None
    for i in range(win.menubar.index("end") + 1):
        if win.menubar.type(i) == "cascade" and win.menubar.entrycget(i, "label") == "Run":
            run_menu = win.nametowidget(win.menubar.entrycget(i, "menu"))
    idx = [i for i in range(run_menu.index("end") + 1)
           if run_menu.type(i) == "command"
           and run_menu.entrycget(i, "label") == "Select interpreter\u2026"]
    assert len(idx) == 1
    run_menu.invoke(idx[0])
    assert opened == [1, 1]


def test_clicking_the_status_item_opens_the_picker(env, monkeypatch):
    root, win = env
    opened = []
    monkeypatch.setattr(win.interpreter, "show_picker", lambda: opened.append(1))
    win.status_bar.set_python_action(lambda: win.interpreter.show_picker())
    win.status_bar.python_label.invoke()
    assert opened == [1]


def test_deleted_venv_gives_message_with_action_never_another_interpreter(env, tmp_path, monkeypatch):
    root, win = env
    gone = str(tmp_path / "vanished" / "bin" / "python")
    win.interpreter.selection.set_choice(gone)
    win.interpreter.refresh(announce=False)
    assert "not found" in win.status_bar.python_var.get()
    script = tmp_path / "s.py"
    script.write_text("print('should not run')\n")
    win._open_file(str(script))
    win._run_file()
    text = shell_text(win)
    assert "no longer exists" in text and "Choose interpreter" in text
    assert "should not run" not in text and "Traceback" not in text
    opened = []
    monkeypatch.setattr(win.interpreter, "show_picker", lambda: opened.append(1))
    win.shell.on_choose_interpreter = lambda: win.interpreter.show_picker()
    win.shell._on_action_click(None)
    assert opened == [1]


def test_debug_with_missing_interpreter_offers_a_choice(env, tmp_path, monkeypatch):
    root, win = env
    win.interpreter.selection.set_choice(str(tmp_path / "vanished" / "bin" / "python"))
    script = tmp_path / "d.py"
    script.write_text("print(1)\n")
    win._open_file(str(script))
    asked = []
    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: asked.append(a) or False)
    win._start_debug()
    assert asked and "no longer exists" in asked[0][1]
    assert not win.debugger.is_running


def test_a_picker_left_open_never_applies_its_choice_to_another_project(env, tmp_path):
    root, win = env
    first, second = tmp_path / "first", tmp_path / "second"
    for p in (first, second):
        p.mkdir()
    win._set_project(str(first))
    win.interpreter.show_picker()
    picker = win.interpreter._picker
    other_python = "/usr/bin/some-python"
    win._set_project(str(second))
    root.update()
    if picker.winfo_exists():
        # Whatever the dialog still offers, choosing must not touch the second project.
        picker._finish(other_python, (3, 12, 0))
    root.update()
    assert win.project.python_interpreter != other_python
    assert not picker.winfo_exists(), "the picker for the old project is still open"
    assert win.interpreter._picker is None or not win.interpreter._picker.winfo_exists()


def test_a_late_answer_from_a_picker_of_another_project_is_ignored(env, tmp_path, monkeypatch):
    root, win = env
    first, second = tmp_path / "first2", tmp_path / "second2"
    for p in (first, second):
        p.mkdir()
    win._set_project(str(first))
    monkeypatch.setattr(win.interpreter, "_close_picker_of_other_project", lambda: None)
    win.interpreter.show_picker()
    picker = win.interpreter._picker
    win._set_project(str(second))
    picker._finish("/usr/bin/some-python", (3, 12, 0))
    assert win.project.python_interpreter != "/usr/bin/some-python"

"""The interpreter picker dialog."""

import stat
import sys
import time
import tkinter as tk

import pytest

from idlenext.core import interpreters as ip
from idlenext.ui.dialogs.interpreter_picker import InterpreterPickerDialog
from tests.helpers_env import make_venv


@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    r.withdraw()
    yield r
    r.destroy()


def wait_until(root, cond, timeout=30.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        root.update()
        if cond():
            return True
        time.sleep(0.01)
    return False


def script(path, body):
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


def rows(dlg):
    return [dlg.tree.item(i, "values") for i in dlg.tree.get_children()]


def open_picker(root, tmp_path, found, selected=None, **kw):
    chosen = []
    dlg = InterpreterPickerDialog(
        root, "auto", None, lambda c, v: chosen.append((c, v)),
        discover_fn=lambda project: found, **kw)
    assert wait_until(root, lambda: "found" in dlg.status_var.get())
    return dlg, chosen


def test_lists_automatic_then_discovered_with_name_version_path(root, tmp_path):
    a = ip.Interpreter("/opt/a/bin/python3.11", (3, 11, 4), None, "path", "python3.11")
    dlg, _ = open_picker(root, tmp_path, [a])
    try:
        got = rows(dlg)
        assert got[0][0] == "Automatic"
        assert ("python3.11", "3.11.4", "/opt/a/bin/python3.11") in got
    finally:
        dlg.destroy()


def test_picking_a_non_python_is_refused_with_message(root, tmp_path):
    fake = script(tmp_path / "pretend", "#!/bin/sh\necho hi\n")
    dlg, chosen = open_picker(
        root, tmp_path, [ip.Interpreter(fake, None, None, "path", "pretend")])
    try:
        dlg.tree.selection_set(dlg.tree.get_children()[1])
        dlg._select()
        assert wait_until(root, lambda: dlg.error_var.get() != "")
        assert "not a Python interpreter" in dlg.error_var.get()
        assert chosen == [] and dlg.winfo_exists()
    finally:
        dlg.destroy()


def test_picking_old_python_is_refused(root, tmp_path):
    old = script(tmp_path / "python3.7", "#!/bin/sh\necho 'IDLENEXT_PROBE 3.7.2'\n")
    dlg, chosen = open_picker(root, tmp_path, [ip.Interpreter(old, None, None, "path", "old")])
    try:
        dlg.tree.selection_set(dlg.tree.get_children()[1])
        dlg._select()
        assert wait_until(root, lambda: dlg.error_var.get() != "")
        assert "3.7.2" in dlg.error_var.get() and "3.8" in dlg.error_var.get()
        assert chosen == []
    finally:
        dlg.destroy()


def test_hanging_interpreter_times_out_without_freezing_the_ui(root, tmp_path):
    hang = script(tmp_path / "hang", "#!/bin/sh\nsleep 30\n")
    dlg, chosen = open_picker(root, tmp_path, [ip.Interpreter(hang, None, None, "path", "hang")],
                              validate_timeout=0.5)
    try:
        dlg.tree.selection_set(dlg.tree.get_children()[1])
        dlg._select()
        assert wait_until(root, lambda: dlg.error_var.get() != "", timeout=15)
        assert "did not answer" in dlg.error_var.get()
    finally:
        dlg.destroy()


def test_picking_a_real_venv_returns_its_unresolved_path_and_version(root, tmp_path):
    python = str(make_venv(tmp_path / "v"))
    dlg, chosen = open_picker(
        root, tmp_path, [ip.describe(python, "path", "v")])
    try:
        dlg.tree.selection_set(dlg.tree.get_children()[1])
        dlg._select()
        assert wait_until(root, lambda: chosen)
        assert chosen[0][0] == python
        assert chosen[0][1][:2] == sys.version_info[:2]
    finally:
        if dlg.winfo_exists():
            dlg.destroy()


def test_picking_automatic_needs_no_check(root, tmp_path):
    dlg, chosen = open_picker(root, tmp_path, [])
    try:
        dlg.tree.selection_set(dlg.tree.get_children()[0])
        dlg._select()
        assert chosen == [("auto", None)]
    finally:
        if dlg.winfo_exists():
            dlg.destroy()

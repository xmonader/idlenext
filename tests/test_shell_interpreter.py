"""The shell runs user code with the selected interpreter."""

import os
import sys
import time
import tkinter as tk

import pytest

from idlenext.core import interpreters as ip
from idlenext.ui.shell import PythonShell
from tests.helpers_env import MARKER_MODULE, installed_pythons, make_venv


@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    r.withdraw()
    yield r
    r.destroy()


@pytest.fixture(scope="module")
def venv(tmp_path_factory):
    base = tmp_path_factory.mktemp("shellenv")
    python = make_venv(base / ".venv", marker="shell-venv")
    return base, python


def wait_until(root, cond, timeout=30.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        root.update()
        if cond():
            return True
        time.sleep(0.01)
    return False


def content(shell):
    return shell.text.get("1.0", "end-1c")


def type_line(root, shell, line):
    wait_until(root, lambda: not shell._worker_busy)
    shell.text.insert("end-1c", line)
    shell._on_return(None)
    assert wait_until(root, lambda: not shell._worker_busy)


def make_shell(root, interp_or_fn):
    s = PythonShell(root)
    s.pack()
    if callable(interp_or_fn):
        s.interpreter_provider = interp_or_fn
    else:
        s.interpreter_provider = lambda: interp_or_fn
    return s


def test_repl_runs_in_the_project_venv(root, venv):
    base, _ = venv
    shell = make_shell(root, ip.resolve(ip.AUTO, str(base)))
    try:
        type_line(root, shell, f"import {MARKER_MODULE} as m; m.NAME")
        assert "'shell-venv'" in content(shell)
        type_line(root, shell, "import os; os.environ['VIRTUAL_ENV']")
        assert str(base / ".venv") in content(shell)
    finally:
        shell.shutdown()


def test_run_file_runs_in_the_project_venv(root, venv, tmp_path):
    base, _ = venv
    script = tmp_path / "t.py"
    script.write_text(f"import {MARKER_MODULE} as m\nprint('ran in', m.NAME)\n")
    shell = make_shell(root, ip.resolve(ip.AUTO, str(base)))
    try:
        shell.run_file(str(script))
        assert wait_until(root, lambda: "Process finished" in content(shell))
        assert "ran in shell-venv" in content(shell)
    finally:
        shell.shutdown()


def test_run_selection_uses_the_venv(root, venv):
    base, _ = venv
    shell = make_shell(root, ip.resolve(ip.AUTO, str(base)))
    try:
        shell.run_selection(f"import {MARKER_MODULE} as m\nprint('sel', m.NAME)")
        assert wait_until(root, lambda: "sel shell-venv" in content(shell))
    finally:
        shell.shutdown()


def other_pythons():
    return installed_pythons()


@pytest.mark.parametrize("version", sorted(other_pythons()))
def test_worker_and_script_run_on_every_installed_python(root, tmp_path, version):
    path = other_pythons()[version]
    major, minor = map(int, version.split("."))
    interp = ip.resolve(path, None)
    script = tmp_path / "v.py"
    script.write_text("import sys\nprint('script', sys.version_info[:2])\n")
    shell = make_shell(root, interp)
    try:
        type_line(root, shell, "import sys; sys.version_info[:2]")
        assert f"({major}, {minor})" in content(shell)
        type_line(root, shell, "def f(x):\n    return x * 2\n\nf(21)")
        assert "42" in content(shell)
        type_line(root, shell, "1/0")
        assert "ZeroDivisionError" in content(shell)
        shell.run_selection("print('sel ok')")
        assert wait_until(root, lambda: "sel ok" in content(shell))
        shell.run_file(str(script))
        assert wait_until(root, lambda: f"script ({major}, {minor})" in content(shell))
    finally:
        shell.shutdown()


def test_worker_source_parses_as_python_3_8():
    import ast
    from idlenext.ui.shell import _WORKER_SRC
    ast.parse(_WORKER_SRC, feature_version=(3, 8))


def test_banner_shows_the_selected_version(root):
    shell = make_shell(root, ip.describe("/x/bin/python3.9", "custom"))
    try:
        shell._write("", "system")
        shell.clear()
        shell._show_welcome()
        assert "Python 3.9" in content(shell)
    finally:
        shell.shutdown()


def test_banner_follows_what_the_worker_really_runs(root, tmp_path):
    # The path name says 3.9 but the program is the current interpreter.
    link = tmp_path / "python3.9"
    link.symlink_to(os.path.realpath(sys._base_executable))
    shell = make_shell(root, ip.describe(str(link), "custom"))
    try:
        type_line(root, shell, "1")
        v = sys.version_info
        assert f"Python {v.major}.{v.minor}.{v.micro}" in content(shell)
    finally:
        shell.shutdown()


def test_missing_interpreter_gives_message_and_action_not_traceback(root, tmp_path):
    gone = str(tmp_path / "gone" / "bin" / "python")

    def provider():
        raise ip.InterpreterMissing(f"The Python interpreter {gone} no longer exists.", gone)

    shell = make_shell(root, provider)
    chosen = []
    shell.on_choose_interpreter = lambda: chosen.append(True)
    script = tmp_path / "s.py"
    script.write_text("print('should not run')\n")
    try:
        shell.run_file(str(script))
        shell.run_selection("print('nor this')")
        type_line(root, shell, "1 + 1")
        text = content(shell)
        assert "no longer exists" in text and "Choose interpreter" in text
        assert "Traceback" not in text and "should not run" not in text
        assert shell._worker is None and shell._script is None
        shell._on_action_click(None)
        assert chosen == [True]
    finally:
        shell.shutdown()


def test_change_restarts_an_idle_worker_and_announces_the_version(root, venv):
    base, _ = venv
    state = {"interp": ip.resolve(ip.AUTO, None)}
    shell = make_shell(root, lambda: state["interp"])
    try:
        type_line(root, shell, "x = 1")
        first = shell._worker
        state["interp"] = ip.resolve(ip.AUTO, str(base))
        shell.apply_interpreter_change()
        assert wait_until(root, lambda: shell._worker is None)
        assert "Interpreter changed to Python" in content(shell)
        assert "(.venv)" in content(shell)
        type_line(root, shell, f"import {MARKER_MODULE} as m; m.NAME")
        assert "'shell-venv'" in content(shell)
        assert shell._worker is not first
    finally:
        shell.shutdown()


def test_change_does_not_kill_running_code(root, venv):
    base, _ = venv
    state = {"interp": ip.resolve(ip.AUTO, None)}
    shell = make_shell(root, lambda: state["interp"])
    try:
        shell.run_selection("import time; time.sleep(1.5); print('finished late')")
        assert wait_until(root, lambda: shell._worker_busy)
        state["interp"] = ip.resolve(ip.AUTO, str(base))
        shell.apply_interpreter_change()
        assert "next restart" in content(shell)
        assert wait_until(root, lambda: "finished late" in content(shell))
        shell.reset()
        type_line(root, shell, f"import {MARKER_MODULE} as m; m.NAME")
        assert "'shell-venv'" in content(shell)
    finally:
        shell.shutdown()


@pytest.mark.parametrize("version", sorted(other_pythons()))
def test_pasted_future_import_applies_now_and_to_later_input(root, version):
    shell = make_shell(root, ip.resolve(other_pythons()[version], None))
    try:
        type_line(root, shell,
                  "from __future__ import annotations\n"
                  "def f(x: Undefined): pass\n"
                  "print(f.__annotations__)")
        text = content(shell)
        assert "{'x': 'Undefined'}" in text, text
        assert "NameError" not in text
        type_line(root, shell, "def g(y: Other): pass")
        type_line(root, shell, "")
        type_line(root, shell, "g.__annotations__")
        assert "{'y': 'Other'}" in content(shell), content(shell)
        type_line(root, shell, "def h(z: Third): pass\nh.__annotations__")
        assert "{'z': 'Third'}" in content(shell), content(shell)
    finally:
        shell.shutdown()

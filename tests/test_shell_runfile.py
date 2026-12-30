"""Run File runs the script inside the shell's interpreter (like CPython IDLE),
so the script's variables stay available at the prompt."""

import subprocess
import sys
import textwrap
import tkinter as tk

import pytest

from idlenext.ui.shell import PythonShell
from tests.test_shell import content, type_line, wait_until


@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    r.withdraw()
    yield r
    r.destroy()


@pytest.fixture
def shell(root):
    s = PythonShell(root)
    s.pack()
    yield s
    s.shutdown()


def write(tmp_path, body, name="s.py"):
    path = tmp_path / name
    path.write_text(textwrap.dedent(body), encoding="utf-8")
    return str(path)


def finished(root, shell):
    return wait_until(root, lambda: not shell.is_running(), 15)


def test_script_variables_are_readable_in_the_shell(root, shell, tmp_path):
    shell.run_file(write(tmp_path, "answer = 6 * 7\n"))
    assert finished(root, shell)
    type_line(shell, "answer")
    assert wait_until(root, lambda: "\n42\n" in content(shell))


def test_run_restarts_the_interpreter_and_names_the_file(root, shell, tmp_path):
    type_line(shell, "old = 1")
    assert wait_until(root, lambda: not shell.is_running())
    path = write(tmp_path, "print('old' in dir())\n")
    shell.run_file(path)
    assert finished(root, shell)
    out = content(shell)
    assert f"= RESTART: {path} =" in out
    assert "\nFalse\n" in out


def test_script_runs_as_main_with_file_argv_cwd_and_path(root, shell, tmp_path):
    path = write(tmp_path, """
        import os, sys
        print(__name__, __file__, sys.argv, os.getcwd(), sys.path[0])
    """)
    shell.run_file(path)
    assert finished(root, shell)
    d = str(tmp_path)
    assert f"__main__ {path} [{path!r}] {d} {d}" in content(shell)


def test_script_can_import_a_sibling_module(root, shell, tmp_path):
    (tmp_path / "helper.py").write_text("VALUE = 'from-helper'\n")
    shell.run_file(write(tmp_path, "import helper\nprint(helper.VALUE)\n"))
    assert finished(root, shell)
    assert "from-helper" in content(shell)


def test_input_works_during_the_run(root, shell, tmp_path):
    shell.run_file(write(tmp_path, "name = input('who? ')\nprint('hi', name)\n"))
    assert wait_until(root, lambda: "who?" in content(shell))
    assert shell.is_running()
    type_line(shell, "bob")
    assert finished(root, shell)
    assert "hi bob" in content(shell)
    type_line(shell, "name")
    assert wait_until(root, lambda: "'bob'" in content(shell))


def test_interrupt_stops_the_script_and_keeps_its_variables(root, shell, tmp_path):
    shell.run_file(write(tmp_path, """
        import time
        started = True
        print('looping', flush=True)
        while True:
            time.sleep(0.05)
    """))
    assert wait_until(root, lambda: "looping" in content(shell))
    shell._on_interrupt(None)
    assert finished(root, shell)
    assert "KeyboardInterrupt" in content(shell)
    type_line(shell, "started")
    assert wait_until(root, lambda: "\nTrue\n" in content(shell))


def test_traceback_points_at_the_users_file_not_the_worker(root, shell, tmp_path):
    path = write(tmp_path, """
        def boom():
            raise ValueError("bad value")

        boom()
    """)
    shell.run_file(path)
    assert finished(root, shell)
    out = content(shell)
    assert f'File "{path}", line 3, in boom' in out
    assert f'File "{path}", line 5, in <module>' in out
    assert "ValueError: bad value" in out
    assert "<string>" not in out and "code.py" not in out


def test_syntax_error_names_the_users_file(root, shell, tmp_path):
    path = write(tmp_path, "x = (1,\n")
    shell.run_file(path)
    assert finished(root, shell)
    assert f'File "{path}"' in content(shell)
    assert "SyntaxError" in content(shell)


def test_crash_is_reported_and_the_shell_recovers(root, shell, tmp_path):
    shell.run_file(write(tmp_path, "import os, signal\nos.kill(os.getpid(), signal.SIGSEGV)\n"))
    assert wait_until(root, lambda: "exited with code" in content(shell), 15)
    assert finished(root, shell)
    type_line(shell, "20 + 22")
    assert wait_until(root, lambda: "\n42\n" in content(shell))


def test_running_again_starts_from_fresh_state(root, shell, tmp_path):
    path = write(tmp_path, "try:\n    n += 1\nexcept NameError:\n    n = 1\nprint('n =', n)\n")
    shell.run_file(path)
    assert finished(root, shell)
    shell.run_file(path)
    assert finished(root, shell)
    assert content(shell).count("n = 1") == 2


def test_running_while_busy_replaces_the_running_script(root, shell, tmp_path):
    slow = write(tmp_path, "import time\nprint('slow', flush=True)\ntime.sleep(60)\n", "slow.py")
    fast = write(tmp_path, "print('fast')\n", "fast.py")
    shell.run_file(slow)
    assert wait_until(root, lambda: "slow" in content(shell))
    old = shell._worker
    shell.run_file(fast)
    assert finished(root, shell)
    assert old.popen.poll() is not None
    assert "fast" in content(shell)


def test_there_is_no_separate_script_process(shell):
    assert not hasattr(shell, "_script")


def python_stderr(path):
    """What ``python path`` prints for a file it refuses to run."""
    done = subprocess.run([sys.executable, path], capture_output=True, timeout=30)
    assert done.returncode == 1 and not done.stdout
    return done.stderr.decode("utf-8", "replace")


@pytest.mark.parametrize("body", [
    b'x = "caf\xe9"\nprint("ran")\n',
    b'\xef\xbb\xbfx = "\xe9"\nprint("ran")\n',
    b'# coding: utf-8\nx = "\xe9"\nprint("ran")\n',
    b'# coding: cp1252\nx = "\x81"\nprint("ran")\n',
    b'# coding: ascii\nx = "\xc3\xa9"\nprint("ran")\n',
    b'# coding: nope\nprint("ran")\n',
    b'\xef\xbb\xbf# coding: latin-1\nprint("ran")\n',
], ids=["no-cookie", "bom", "utf-8", "cp1252", "ascii", "unknown", "bom-and-cookie"])
def test_undecodable_file_shows_the_error_python_prints(root, shell, tmp_path, body):
    path = tmp_path / "bad.py"
    path.write_bytes(body)
    shell.run_file(str(path))
    assert finished(root, shell)
    out = content(shell)
    assert python_stderr(str(path)) in out
    assert "\nran\n" not in out and "Traceback" not in out
    type_line(shell, "1+1")
    assert wait_until(root, lambda: "\n2\n" in content(shell))


def test_bad_byte_far_down_names_its_line(root, shell, tmp_path):
    path = tmp_path / "late.py"
    path.write_bytes(b"x = 1\n" * 500 + b"s = '\xe9'\n")
    shell.run_file(str(path))
    assert finished(root, shell)
    assert python_stderr(str(path)) in content(shell)


@pytest.mark.parametrize("body", [
    b'# -*- coding: latin-1 -*-\nprint("caf\xe9")\n',
    b'#!/usr/bin/env python\r\n# coding: latin-1\r\nprint("caf\xe9")\r\n',
    b'\xef\xbb\xbfprint("caf\xc3\xa9")\n',
], ids=["cookie", "second-line-cookie", "utf-8-bom"])
def test_file_python_accepts_runs(root, shell, tmp_path, body):
    path = tmp_path / "ok.py"
    path.write_bytes(body)
    shell.run_file(str(path))
    assert finished(root, shell)
    assert "\ncaf\u00e9\n" in content(shell)


def test_unknown_coding_cookie_is_a_one_line_error_and_the_shell_survives(root, shell, tmp_path):
    path = tmp_path / "nope.py"
    path.write_bytes(b"# -*- coding: nope -*-\nprint('ran')\n")
    shell.run_file(str(path))
    assert finished(root, shell)
    out = content(shell)
    assert "tokenize" not in out
    assert "Interpreter exited" not in out
    type_line(shell, "1+1")
    assert wait_until(root, lambda: "\n2\n" in content(shell))


def test_undecodable_declared_encoding_is_reported_without_killing_the_worker(root, shell, tmp_path):
    path = tmp_path / "bad.py"
    path.write_bytes(b"# -*- coding: ascii -*-\nx = '\xc3\xa9'\n")
    shell.run_file(str(path))
    assert finished(root, shell)
    out = content(shell)
    assert "Traceback" not in out and "Interpreter exited" not in out
    type_line(shell, "2+2")
    assert wait_until(root, lambda: "\n4\n" in content(shell))

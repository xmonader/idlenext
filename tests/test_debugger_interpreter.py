"""The debugger child runs on the selected interpreter."""

import ast
import textwrap

import pytest

from idlenext.core import interpreters as ip
from idlenext.services.debugger import debugger as dbgmod
from idlenext.services.debugger.breakpoints import BreakpointManager
from idlenext.services.debugger.debugger import IdleNextDebugger
from tests.helpers_env import MARKER_MODULE, installed_pythons, make_venv
from tests.test_debugger import Recorder


@pytest.fixture(scope="module")
def venv(tmp_path_factory):
    base = tmp_path_factory.mktemp("dbgenv")
    make_venv(base / ".venv", marker="debug-venv")
    return base


def program(tmp_path, body):
    p = tmp_path / "prog.py"
    p.write_text(textwrap.dedent(body), encoding="utf-8")
    return str(p)


def test_debuggee_runs_in_the_project_venv(tmp_path, venv):
    path = program(tmp_path, f"""\
        import os, sys
        import {MARKER_MODULE} as m
        print("env", m.NAME, os.environ.get("VIRTUAL_ENV") == {str(venv / '.venv')!r})
    """)
    dbg = IdleNextDebugger(BreakpointManager())
    dbg.interpreter_provider = lambda: ip.resolve(ip.AUTO, str(venv))
    rec = Recorder(dbg)
    dbg.start_file(path)
    assert rec.finished.wait(30)
    assert rec.output() == "env debug-venv True\n", rec.output("stderr")


def test_running_session_keeps_its_interpreter(tmp_path, venv):
    path = program(tmp_path, f"""\
        import {MARKER_MODULE} as m
        x = 1
        print(m.NAME)
    """)
    state = {"i": ip.resolve(ip.AUTO, str(venv))}
    mgr = BreakpointManager()
    mgr.add(path, 2)
    dbg = IdleNextDebugger(mgr)
    dbg.interpreter_provider = lambda: state["i"]
    rec = Recorder(dbg, on_line=None)
    dbg.start_file(path)
    assert rec.paused.wait(30)
    state["i"] = ip.resolve(ip.AUTO, None)         # the user switches meanwhile
    dbg.continue_execution()
    assert rec.finished.wait(30)
    assert rec.output() == "debug-venv\n"


def test_missing_interpreter_raises_clearly_and_starts_nothing(tmp_path):
    path = program(tmp_path, "print(1)\n")
    gone = str(tmp_path / "gone" / "bin" / "python")
    dbg = IdleNextDebugger(BreakpointManager())
    dbg.interpreter_provider = lambda: ip.resolve(gone, None)
    with pytest.raises(ip.InterpreterMissing, match="no longer exists"):
        dbg.start_file(path)
    assert dbg._session is None


def test_child_program_parses_as_python_3_8():
    with open(dbgmod._CHILD, encoding="utf-8") as f:
        ast.parse(f.read(), feature_version=(3, 8))


def installed():
    return installed_pythons()


@pytest.mark.parametrize("version", sorted(installed()))
def test_debugger_works_on_every_installed_python(tmp_path, version):
    path = program(tmp_path, """\
        import sys, threading
        def f(n):
            total = 0
            for i in range(n):
                total += i
            return total
        t = threading.Thread(target=lambda: print("thread ok"))
        t.start(); t.join()
        print("v", sys.version_info[:2], f(3))
        raise ValueError("boom")
    """)
    mgr = BreakpointManager()
    mgr.add(path, 5)
    dbg = IdleNextDebugger(mgr)
    dbg.interpreter_provider = lambda: ip.resolve(installed()[version], None)
    rec = Recorder(dbg)
    dbg.start_file(path)
    assert rec.finished.wait(60), rec.output("stderr")
    major, minor = map(int, version.split("."))
    assert f"v ({major}, {minor}) 3" in rec.output()
    assert "thread ok" in rec.output()
    assert 5 in rec.lines()
    assert any(e.type == "exception" for e in rec.events)


def test_missing_interpreter_leaves_no_pipes_open(tmp_path, monkeypatch):
    """Retrying with a deleted venv must not use up file descriptors."""
    opened = []
    real_pipe = dbgmod.os.pipe

    def recording_pipe():
        fds = real_pipe()
        opened.extend(fds)
        return fds

    monkeypatch.setattr(dbgmod.os, "pipe", recording_pipe)
    dbg = IdleNextDebugger(BreakpointManager())
    dbg.interpreter_provider = lambda: ip.resolve(str(tmp_path / "gone"), None)
    with pytest.raises(ip.InterpreterMissing):
        dbg.start_file(program(tmp_path, "print(1)\n"))
    still_open = []
    for fd in opened:
        try:
            dbgmod.os.fstat(fd)
            still_open.append(fd)
        except OSError:
            continue
    assert still_open == []

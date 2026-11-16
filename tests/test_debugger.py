"""Tests for the bdb-based debugger (runs real scripts in the debug thread)."""

import os
import textwrap
import threading
import time

from idlenext.services.debugger.breakpoints import BreakpointManager
from idlenext.services.debugger.debugger import IdleNextDebugger


class Recorder:
    """Collects events and optionally auto-responds to pauses."""

    def __init__(self, dbg, on_line=None):
        self.dbg = dbg
        self.events = []
        self.on_line = on_line or (lambda ev: dbg.continue_execution())
        self.finished = threading.Event()
        dbg.set_event_callback(self.handle)

    def handle(self, ev):
        self.events.append(ev)
        if ev.type == "line":
            # Respond from another thread, like the UI would.
            threading.Thread(target=self.on_line, args=(ev,), daemon=True).start()
        if ev.type == "finished":
            self.finished.set()

    def lines(self):
        return [e.lineno for e in self.events if e.type == "line"]


def write(tmp_path, body, name="prog.py"):
    p = tmp_path / name
    p.write_text(textwrap.dedent(body), encoding="utf-8")
    return str(p)


def test_conditional_breakpoint_honours_condition(tmp_path):
    path = write(tmp_path, """\
        for i in range(5):
            x = i
        y = 1
    """)
    mgr = BreakpointManager()
    mgr.add(path, 2, condition="i == 3")
    dbg = IdleNextDebugger(mgr)
    seen = []

    def respond(ev):
        seen.append(dbg._current_frame.f_locals.get("i") if dbg._current_frame else None)
        dbg.continue_execution()

    rec = Recorder(dbg, on_line=respond)
    dbg.start_file(path)
    assert rec.finished.wait(10)
    # bdb always pauses on the first line; then only the i == 3 hit at line 2.
    assert rec.lines() == [1, 2]
    assert seen[-1] == 3


def test_condition_can_use_module_globals_inside_function(tmp_path):
    path = write(tmp_path, """\
        LIMIT = 2
        def f(n):
            return n
        for k in range(4):
            f(k)
    """)
    mgr = BreakpointManager()
    mgr.add(path, 3, condition="n == LIMIT")
    dbg = IdleNextDebugger(mgr)
    rec = Recorder(dbg, on_line=lambda ev: dbg.continue_execution())
    dbg.start_file(path)
    assert rec.finished.wait(10)
    assert rec.lines() == [1, 3]


def test_breakpoint_added_while_paused_is_hit(tmp_path):
    path = write(tmp_path, """\
        a = 1
        b = 2
        c = 3
        d = 4
    """)
    mgr = BreakpointManager()
    mgr.add(path, 1)
    dbg = IdleNextDebugger(mgr)

    def respond(ev):
        if ev.lineno == 1:
            mgr.add(path, 4)
        dbg.continue_execution()

    rec = Recorder(dbg, on_line=respond)
    dbg.start_file(path)
    assert rec.finished.wait(10)
    assert rec.lines() == [1, 4]


def test_stale_stop_command_does_not_kill_next_session(tmp_path):
    path = write(tmp_path, "x = 1\ny = 2\n")
    dbg = IdleNextDebugger()
    dbg.stop()  # idle stop must not poison the next run
    rec = Recorder(dbg)
    dbg.start_file(path)
    assert rec.finished.wait(10)
    assert [e.type for e in rec.events if e.type in ("stopped", "finished")] == ["finished"]


def test_stop_kills_runaway_code(tmp_path):
    path = write(tmp_path, """\
        import time
        n = 0
        while True:
            n += 1
    """)
    dbg = IdleNextDebugger()
    rec = Recorder(dbg)
    dbg.start_file(path)
    time.sleep(0.3)
    assert dbg.is_running
    dbg.stop()
    assert rec.finished.wait(5)
    assert not dbg._thread.is_alive()
    assert not dbg.is_running


def test_stop_while_paused(tmp_path):
    path = write(tmp_path, "a = 1\nb = 2\n")
    mgr = BreakpointManager()
    mgr.add(path, 1)
    dbg = IdleNextDebugger(mgr)
    paused = threading.Event()
    rec = Recorder(dbg, on_line=lambda ev: paused.set())
    dbg.start_file(path)
    assert paused.wait(10)
    dbg.stop()
    assert rec.finished.wait(5)
    assert "stopped" in [e.type for e in rec.events]


def test_sys_exit_is_normal_finish(tmp_path):
    path = write(tmp_path, "import sys\nsys.exit(0)\n")
    dbg = IdleNextDebugger()
    rec = Recorder(dbg)
    dbg.start_file(path)
    assert rec.finished.wait(10)
    assert not [e for e in rec.events if e.type == "exception"]


def test_uncaught_exception_reported_and_finishes(tmp_path):
    path = write(tmp_path, "raise ValueError('boom')\n")
    dbg = IdleNextDebugger()
    rec = Recorder(dbg)
    dbg.start_file(path)
    assert rec.finished.wait(10)
    assert any(e.type == "exception" and "boom" in e.exception for e in rec.events)


def test_callback_exception_does_not_kill_debuggee(tmp_path):
    path = write(tmp_path, "x = 1\n")
    dbg = IdleNextDebugger()
    done = threading.Event()

    def bad(ev):
        if ev.type == "finished":
            done.set()
        raise RuntimeError("ui bug")

    dbg.set_event_callback(bad)
    dbg.start_file(path)
    time.sleep(0.2)
    dbg.continue_execution()
    assert done.wait(10)


def test_user_file_named_like_debugger_not_filtered(tmp_path):
    d = tmp_path / "idlenext_debugger"
    d.mkdir()
    path = write(d, "x = 1\n", name="threading.py.py")
    dbg = IdleNextDebugger()
    assert not dbg._is_debugger_frame(path)
    assert dbg._is_debugger_frame(os.path.abspath(
        __import__("idlenext.services.debugger.debugger", fromlist=["x"]).__file__))

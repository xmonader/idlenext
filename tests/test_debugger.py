"""Tests for the out-of-process debugger (real child processes)."""

import os
import sys
import subprocess
import textwrap
import threading
import time

from idlenext.services.debugger.breakpoints import BreakpointManager
from idlenext.services.debugger.debugger import IdleNextDebugger


class Recorder:
    """Collects events; auto-responds to pauses from another thread."""

    def __init__(self, dbg, on_line="continue"):
        self.dbg = dbg
        self.events = []
        self.on_line = on_line
        self.finished = threading.Event()
        self.paused = threading.Event()
        dbg.set_event_callback(self.handle)

    def handle(self, ev):
        self.events.append(ev)
        if ev.type in ("line", "exception") and ev.stack:
            self.paused.set()
            if callable(self.on_line):
                threading.Thread(target=self.on_line, args=(ev,), daemon=True).start()
            elif self.on_line == "continue":
                threading.Thread(target=self.dbg.continue_execution, daemon=True).start()
        if ev.type == "finished":
            self.finished.set()

    def lines(self):
        return [e.lineno for e in self.events if e.type == "line"]

    def output(self, stream="stdout"):
        return "".join(e.text for e in self.events if e.type == "output" and e.stream == stream)

    def types(self):
        return [e.type for e in self.events]


def write(tmp_path, body, name="prog.py"):
    p = tmp_path / name
    p.write_text(textwrap.dedent(body), encoding="utf-8")
    return str(p)


def child_pid(dbg):
    return dbg._session.proc.pid


def test_breakpoint_hit_and_output(tmp_path):
    path = write(tmp_path, """\
        print("hello")
        a = 1
        b = 2
        print("done")
    """)
    mgr = BreakpointManager()
    mgr.add(path, 3)
    dbg = IdleNextDebugger(mgr)
    rec = Recorder(dbg)
    dbg.start_file(path)
    assert rec.finished.wait(15)
    assert rec.lines() == [3]
    bp_ev = [e for e in rec.events if e.type == "line"][0]
    assert bp_ev.breakpoint and mgr.get(path, 3).hit_count == 1
    assert dbg._session.proc.poll() == 0
    assert rec.output() == "hello\ndone\n"
    assert rec.types()[-1] == "finished"


def test_step_and_step_over(tmp_path):
    path = write(tmp_path, """\
        def f():
            return 1
        x = f()
        y = 2
    """)
    dbg = IdleNextDebugger()
    steps = iter(["step_over", "step", "continue_execution"])
    rec = Recorder(dbg, on_line=lambda ev: getattr(dbg, next(steps))())
    dbg.start_file(path, stop_on_entry=True)
    assert rec.finished.wait(15)
    # first line is `def`, next() -> line 3, step() enters f -> line 2
    assert rec.lines()[:3] == [1, 3, 2]


def test_conditional_breakpoint_and_globals_in_condition(tmp_path):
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
    rec = Recorder(dbg)
    dbg.start_file(path)
    assert rec.finished.wait(15)
    assert rec.lines() == [3]


def test_breakpoint_added_while_paused_is_hit(tmp_path):
    path = write(tmp_path, "a = 1\nb = 2\nc = 3\nd = 4\n")
    mgr = BreakpointManager()
    mgr.add(path, 1)
    dbg = IdleNextDebugger(mgr)

    def respond(ev):
        if ev.lineno == 1:
            mgr.add(path, 4)
        dbg.continue_execution()

    rec = Recorder(dbg, on_line=respond)
    dbg.start_file(path)
    assert rec.finished.wait(15)
    assert rec.lines() == [1, 4]


def test_evaluate_execute_and_locals(tmp_path):
    path = write(tmp_path, "x = 40\ny = x + 2\n")
    mgr = BreakpointManager()
    dbg = IdleNextDebugger(mgr)
    rec = Recorder(dbg, on_line=None)
    dbg.start_file(path, stop_on_entry=True)
    assert rec.paused.wait(15)
    dbg.step_over()
    time.sleep(0.5)
    assert dbg.evaluate("x + 2") == "42"
    dbg.execute("x = 1")
    assert dbg.evaluate("x") == "1"
    assert dbg.get_locals()["x"] == "40"  # snapshot taken at the pause
    try:
        dbg.evaluate("nope")
        raise AssertionError("expected RuntimeError")
    except RuntimeError as e:
        assert "NameError" in str(e)
    dbg.stop()
    assert rec.finished.wait(5)


def test_evaluate_when_not_paused_raises():
    dbg = IdleNextDebugger()
    try:
        dbg.evaluate("1")
        raise AssertionError("expected RuntimeError")
    except RuntimeError:
        pass


def test_stop_kills_infinite_loop_and_reaps_child(tmp_path):
    path = write(tmp_path, "while True:\n    pass\n")
    dbg = IdleNextDebugger()
    rec = Recorder(dbg)
    dbg.start_file(path)
    time.sleep(0.7)
    assert dbg.is_running
    session = dbg._session
    dbg.stop()
    assert rec.finished.wait(10)
    assert session.proc.poll() is not None  # reaped, no zombie
    assert not dbg.is_running
    assert rec.types()[-2:] == ["stopped", "finished"]
    assert session.cmd_w.closed and session.evt_r.closed and session.proc.stdout.closed
    try:
        os.kill(session.proc.pid, 0)
        alive = True
    except ProcessLookupError:
        alive = False
    assert not alive


def test_stop_while_paused(tmp_path):
    path = write(tmp_path, "a = 1\nb = 2\n")
    dbg = IdleNextDebugger()
    rec = Recorder(dbg, on_line=None)
    dbg.start_file(path, stop_on_entry=True)
    assert rec.paused.wait(15)
    dbg.stop()
    assert rec.finished.wait(10)
    assert "stopped" in rec.types()


def test_os_exit_in_debuggee_does_not_affect_ide(tmp_path):
    path = write(tmp_path, "import os\nprint('bye', flush=True)\nos._exit(3)\n")
    dbg = IdleNextDebugger()
    rec = Recorder(dbg)
    dbg.start_file(path)
    assert rec.finished.wait(15)
    assert rec.output() == "bye\n"
    assert dbg._session.proc.returncode == 3
    assert rec.types()[-1] == "finished" and "stopped" not in rec.types()
    assert not dbg.is_running


def test_segfault_in_debuggee_is_contained(tmp_path):
    path = write(tmp_path, "import ctypes\nctypes.string_at(0)\n")
    dbg = IdleNextDebugger()
    rec = Recorder(dbg)
    dbg.start_file(path)
    assert rec.finished.wait(15)
    assert dbg._session.proc.returncode != 0


def test_sys_exit_is_normal_finish(tmp_path):
    path = write(tmp_path, "import sys\nsys.exit(0)\n")
    dbg = IdleNextDebugger()
    rec = Recorder(dbg)
    dbg.start_file(path)
    assert rec.finished.wait(15)
    assert not [e for e in rec.events if e.type == "exception"]


def test_uncaught_exception_reported_with_traceback_on_stderr(tmp_path):
    path = write(tmp_path, "raise ValueError('boom')\n")
    dbg = IdleNextDebugger()
    rec = Recorder(dbg)
    dbg.start_file(path)
    assert rec.finished.wait(15)
    assert any(e.type == "exception" and "boom" in e.exception for e in rec.events)
    assert "ValueError: boom" in rec.output("stderr")


def test_non_utf8_source_with_coding_cookie_and_bad_bytes(tmp_path):
    p = tmp_path / "latin.py"
    p.write_bytes(b"# -*- coding: latin-1 -*-\nprint('caf\xe9')\n")
    dbg = IdleNextDebugger()
    rec = Recorder(dbg)
    dbg.start_file(str(p))
    assert rec.finished.wait(15)
    assert rec.output() == "café\n"

    q = tmp_path / "bad.py"
    q.write_bytes(b"x = '\xff'\n")
    rec2 = Recorder(IdleNextDebugger())
    rec2.dbg.start_file(str(q))
    assert rec2.finished.wait(15)
    assert any(e.type == "exception" for e in rec2.events)


def test_missing_file_reports_and_finishes(tmp_path):
    dbg = IdleNextDebugger()
    rec = Recorder(dbg)
    dbg.start_file(str(tmp_path / "nope.py"))
    assert rec.finished.wait(15)
    assert any(e.type == "exception" for e in rec.events)


def test_restart_does_not_inherit_old_session(tmp_path):
    path = write(tmp_path, "while True:\n    pass\n")
    dbg = IdleNextDebugger()
    rec = Recorder(dbg)
    dbg.start_file(path)
    time.sleep(0.5)
    first = dbg._session
    quick = write(tmp_path, "print('second')\n", name="quick.py")
    dbg.start_file(quick)
    assert first.proc.poll() is not None
    deadline = time.time() + 15
    while time.time() < deadline and rec.types().count("finished") < 2:
        time.sleep(0.05)
    assert "second\n" in rec.output()


def test_callback_exception_does_not_break_session(tmp_path):
    path = write(tmp_path, "x = 1\n")
    dbg = IdleNextDebugger()
    done = threading.Event()

    def bad(ev):
        if ev.type == "line":
            threading.Thread(target=dbg.continue_execution, daemon=True).start()
        if ev.type == "finished":
            done.set()
        raise RuntimeError("ui bug")

    dbg.set_event_callback(bad)
    dbg.start_file(path)
    assert done.wait(15)


def test_resume_commands_ignored_when_not_paused(tmp_path):
    path = write(tmp_path, "import time\ntime.sleep(0.5)\nx = 1\n")
    dbg = IdleNextDebugger()
    rec = Recorder(dbg)
    dbg.start_file(path)
    time.sleep(0.2)
    for _ in range(3):
        dbg.step()  # running: must not queue up steps
    assert rec.finished.wait(15)
    assert rec.lines() == []


def test_large_output_and_huge_variable_do_not_hang(tmp_path):
    path = write(tmp_path, """\
        big = list(range(3_000_000))
        print("x" * 2_000_000)
        y = 1
    """)
    mgr = BreakpointManager()
    mgr.add(path, 3)
    dbg = IdleNextDebugger(mgr)
    rec = Recorder(dbg)
    dbg.start_file(path)
    assert rec.finished.wait(30)
    assert len(rec.output()) == 2_000_001
    ev = [e for e in rec.events if e.type == "line"][-1]
    assert len(ev.stack[-1].locals["big"][0]) < 400


def test_no_orphan_when_parent_dies(tmp_path):
    path = write(tmp_path, "while True:\n    pass\n")
    code = (
        "import sys,time\n"
        "from idlenext.services.debugger.debugger import IdleNextDebugger\n"
        "d=IdleNextDebugger(); d.set_event_callback(lambda e: None)\n"
        f"d.start_file({path!r}); time.sleep(0.5); print(d._session.proc.pid, flush=True)\n"
        "import os; os._exit(0)\n"
    )
    out = subprocess.run([__import__("sys").executable, "-c", code],
                         capture_output=True, text=True, timeout=30,
                         cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    pid = int(out.stdout.split()[-1])
    deadline = time.time() + 5
    while time.time() < deadline:
        try:
            os.kill(pid, 0)
            with open(f"/proc/{pid}/stat") as f:
                if f.read().split()[2] == "Z":
                    break
        except (ProcessLookupError, FileNotFoundError):
            break
        time.sleep(0.1)
    else:
        os.kill(pid, 9)
        raise AssertionError("orphaned debuggee survived parent death")


def test_default_runs_to_completion_without_pausing(tmp_path):
    path = write(tmp_path, "print('a')\nprint('b')\n")
    dbg = IdleNextDebugger(BreakpointManager())
    rec = Recorder(dbg, on_line=None)
    dbg.start_file(path)
    assert rec.finished.wait(15)
    assert rec.lines() == [] and rec.output() == "a\nb\n"


def test_breakpoint_on_first_line_pauses_by_default(tmp_path):
    path = write(tmp_path, "x = 1\ny = 2\n")
    mgr = BreakpointManager()
    mgr.add(path, 1)
    dbg = IdleNextDebugger(mgr)
    rec = Recorder(dbg)
    dbg.start_file(path)
    assert rec.finished.wait(15)
    assert rec.lines() == [1]
    assert [e for e in rec.events if e.type == "line"][0].breakpoint


def test_false_condition_on_first_line_does_not_pause(tmp_path):
    path = write(tmp_path, "x = 1\ny = 2\n")
    mgr = BreakpointManager()
    mgr.add(path, 1, condition="False")
    dbg = IdleNextDebugger(mgr)
    rec = Recorder(dbg, on_line=None)
    dbg.start_file(path)
    assert rec.finished.wait(15)
    assert rec.lines() == []


def test_stop_on_entry_pauses_on_first_line(tmp_path):
    path = write(tmp_path, "x = 1\ny = 2\n")
    dbg = IdleNextDebugger()
    rec = Recorder(dbg)
    dbg.start_file(path, stop_on_entry=True)
    assert rec.finished.wait(15)
    assert rec.lines() == [1]


def test_debuggee_input_receives_sent_line_and_eof(tmp_path):
    path = write(tmp_path, """
        a = input()
        print("got:" + a)
        try:
            input()
        except EOFError:
            print("eof")
        """)
    dbg = IdleNextDebugger()
    rec = Recorder(dbg, on_line=None)
    dbg.start_file(path)
    assert dbg.send_input("héllo\n")
    deadline = time.time() + 10
    while "got:" not in rec.output() and time.time() < deadline:
        time.sleep(0.05)
    dbg.close_input()
    assert rec.finished.wait(15)
    assert rec.output() == "got:héllo\neof\n"
    assert dbg.send_input("x\n") is False


def test_send_input_without_session_returns_false():
    assert IdleNextDebugger().send_input("x\n") is False


def test_send_input_to_non_reading_debuggee_does_not_block(tmp_path):
    import time
    dbg = IdleNextDebugger()
    Recorder(dbg)
    p = write(tmp_path, "import time\ntime.sleep(30)\n")
    dbg.start_file(p)
    try:
        t0 = time.monotonic()
        dbg.send_input("x" * (1024 * 1024))
        assert time.monotonic() - t0 < 1.0
        # a flood far beyond the buffer is refused, still without blocking
        t0 = time.monotonic()
        assert dbg.send_input("y" * (32 * 1024 * 1024)) is False
        assert time.monotonic() - t0 < 1.0
    finally:
        dbg.stop()


def test_send_input_reaches_debuggee_and_eof(tmp_path):
    dbg = IdleNextDebugger()
    rec = Recorder(dbg)
    p = write(tmp_path, "import sys\nprint('got', sys.stdin.read().strip())\n")
    dbg.start_file(p)
    assert dbg.send_input("hello\n")
    dbg.close_input()
    assert rec.finished.wait(10)
    assert "got hello" in rec.output()


# -- helpers for the live-control tests ------------------------------------

def wait_until(cond, timeout=15.0, interval=0.01):
    """Poll cond() until it is truthy or the timeout expires; returns the last value."""
    end = time.monotonic() + timeout
    while True:
        value = cond()
        if value or time.monotonic() >= end:
            return value
        time.sleep(interval)


def main_thread_sleeping(dbg):
    """True while the debuggee's main thread is blocked in the kernel (Linux /proc)."""
    try:
        with open(f"/proc/{child_pid(dbg)}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] == "S"
    except OSError:
        return False


def stop_and_wait(dbg, rec):
    dbg.stop()
    assert rec.finished.wait(15)


# -- breakpoints and pause while the program runs ---------------------------

LOOP = """\
    import time
    print("ready", flush=True)
    n = 0
    while True:
        n += 1
        time.sleep(0.2)
"""


def test_breakpoint_added_while_running_is_hit(tmp_path):
    path = write(tmp_path, LOOP)
    mgr = BreakpointManager()
    dbg = IdleNextDebugger(mgr)
    rec = Recorder(dbg, on_line=None)
    dbg.start_file(path)
    try:
        assert wait_until(lambda: "ready" in rec.output())
        mgr.add(path, 5)
        assert rec.paused.wait(10), "breakpoint added at runtime never triggered"
        assert rec.lines()[0] == 5
    finally:
        stop_and_wait(dbg, rec)


def test_breakpoint_removed_while_running_stops_triggering(tmp_path):
    path = write(tmp_path, LOOP.replace('"ready"', '"tick"').replace(
        "time.sleep(0.2)", 'print("tick", flush=True)\n        time.sleep(0.1)'))
    mgr = BreakpointManager()
    mgr.add(path, 5)
    dbg = IdleNextDebugger(mgr)
    rec = Recorder(dbg, on_line=None)
    dbg.start_file(path)
    try:
        assert rec.paused.wait(10)
        dbg.continue_execution()
        mgr.remove(path, 5)
        ticks = lambda: rec.output().count("tick")
        base = ticks()
        assert wait_until(lambda: ticks() >= base + 4), "program stalled at a removed breakpoint"
        assert rec.lines() == [5], "removed breakpoint still triggered"
    finally:
        stop_and_wait(dbg, rec)


def test_breakpoint_disabled_while_running_stops_triggering(tmp_path):
    path = write(tmp_path, LOOP.replace('"ready"', '"tick"').replace(
        "time.sleep(0.2)", 'print("tick", flush=True)\n        time.sleep(0.1)'))
    mgr = BreakpointManager()
    mgr.add(path, 5)
    dbg = IdleNextDebugger(mgr)
    rec = Recorder(dbg, on_line=None)
    dbg.start_file(path)
    try:
        assert rec.paused.wait(10)
        dbg.continue_execution()
        mgr.enable(path, 5, False)
        base = rec.output().count("tick")
        assert wait_until(lambda: rec.output().count("tick") >= base + 4), \
            "program stalled at a disabled breakpoint"
        assert rec.lines() == [5]
        mgr.enable(path, 5, True)  # and enabling it again works while running
        assert wait_until(lambda: len(rec.lines()) == 2), "re-enabled breakpoint never triggered"
    finally:
        stop_and_wait(dbg, rec)


def test_pause_stops_busy_loop_in_function(tmp_path):
    path = write(tmp_path, """\
        def spin():
            print("ready", flush=True)
            while True:
                pass
        spin()
    """)
    dbg = IdleNextDebugger(BreakpointManager())
    rec = Recorder(dbg, on_line=None)
    dbg.start_file(path)
    try:
        assert wait_until(lambda: "ready" in rec.output())
        dbg.pause()
        assert dbg.pause_pending
        assert rec.paused.wait(10), "pause never stopped the busy loop"
        ev = [e for e in rec.events if e.type == "line"][0]
        assert ev.function == "spin" and ev.lineno in (3, 4)
        assert not dbg.pause_pending
        assert [f.function for f in ev.stack] == ["<module>", "spin"]
    finally:
        stop_and_wait(dbg, rec)


def test_pause_stops_a_busy_thread_while_main_waits_in_join(tmp_path):
    path = write(tmp_path, """\
        import threading, time
        def spin():
            time.sleep(0.3)  # main is blocked in join() by the time "ready" shows
            print("ready", flush=True)
            while True:
                pass
        t = threading.Thread(target=spin, daemon=True)
        t.start()
        t.join()
    """)
    dbg = IdleNextDebugger(BreakpointManager())
    rec = Recorder(dbg, on_line=None)
    dbg.start_file(path)
    try:
        assert wait_until(lambda: "ready" in rec.output())
        dbg.pause()
        assert rec.paused.wait(10), "pause did not reach the busy thread"
        ev = [e for e in rec.events if e.type == "line"][0]
        assert ev.function == "spin" and ev.stack[-1].function == "spin"
    finally:
        stop_and_wait(dbg, rec)


def test_pause_during_c_sleep_is_pending_until_it_returns(tmp_path):
    path = write(tmp_path, """\
        import time
        print("ready", flush=True)
        time.sleep(1.5)
        x = 1
        y = 2
        time.sleep(30)
    """)
    dbg = IdleNextDebugger(BreakpointManager())
    rec = Recorder(dbg, on_line=None)
    dbg.start_file(path)
    try:
        assert wait_until(lambda: "ready" in rec.output())
        assert wait_until(lambda: main_thread_sleeping(dbg)), "debuggee never blocked in sleep"
        t0 = time.monotonic()
        dbg.pause()
        assert dbg.pause_pending and not rec.paused.is_set()
        assert rec.paused.wait(10)
        assert time.monotonic() - t0 > 0.5, "paused before the sleep returned"
        assert rec.lines()[0] in (4, 5)
    finally:
        stop_and_wait(dbg, rec)


# -- threads -----------------------------------------------------------------

THREAD_PROG = """\
    import sys, threading

    def work(name):
        x = name * 2
        sys.stdout.write(name + " after\\n")  # one write: print() would let threads mix lines

    ts = [threading.Thread(target=work, args=(n,)) for n in ("a", "b")]
    for t in ts:
        t.start()
"""


def test_breakpoint_in_thread_target_triggers(tmp_path):
    path = write(tmp_path, THREAD_PROG)
    mgr = BreakpointManager()
    mgr.add(path, 4)
    dbg = IdleNextDebugger(mgr)
    rec = Recorder(dbg)
    dbg.start_file(path)
    assert rec.finished.wait(15)
    stops = [e for e in rec.events if e.type == "line"]
    assert [e.lineno for e in stops] == [4, 4], "thread breakpoints never triggered"
    assert stops[0].function == "work" and stops[0].stack[-1].function == "work"
    assert sorted(rec.output().split()) == ["a", "after", "after", "b"], \
        "main must wait for the non-daemon threads like Python does"


def test_only_one_thread_is_paused_at_a_time(tmp_path):
    path = write(tmp_path, THREAD_PROG)
    mgr = BreakpointManager()
    mgr.add(path, 4)
    dbg = IdleNextDebugger(mgr)
    rec = Recorder(dbg, on_line=None)
    dbg.start_file(path)
    try:
        assert rec.paused.wait(10)
        # Negative check: the second thread must stay blocked while the first is paused.
        time.sleep(0.5)
        assert rec.lines() == [4] and rec.output() == ""
        dbg.continue_execution()
        assert wait_until(lambda: len(rec.lines()) == 2), "second thread never got its turn"
        dbg.continue_execution()
        assert rec.finished.wait(15)
        assert rec.output().count("after") == 2
    finally:
        stop_and_wait(dbg, rec) if not rec.finished.is_set() else None


def test_thread_exception_pauses_and_program_goes_on(tmp_path):
    path = write(tmp_path, """\
        import threading
        def work():
            data = {"k": 1}
            raise RuntimeError("thread boom")
        t = threading.Thread(target=work)
        t.start()
        t.join()
        print("main goes on", flush=True)
    """)
    dbg = IdleNextDebugger(BreakpointManager())
    rec = Recorder(dbg)
    dbg.start_file(path)
    assert rec.finished.wait(15)
    ev = [e for e in rec.events if e.type == "exception"]
    assert len(ev) == 1 and ev[0].stack[-1].function == "work" and ev[0].lineno == 4
    assert "thread boom" in ev[0].exception and "data" in ev[0].stack[-1].locals
    assert "main goes on" in rec.output()
    assert "RuntimeError: thread boom" in rec.output("stderr")


# -- uncaught exceptions and exit --------------------------------------------

def test_uncaught_exception_pauses_at_raising_frame(tmp_path):
    path = write(tmp_path, """\
        x = 1
        def f(a):
            b = a * 2
            raise KeyError(b)
        f(3)
        print("unreachable")
    """)
    mgr = BreakpointManager()
    mgr.add(path, 1)
    dbg = IdleNextDebugger(mgr)
    rec = Recorder(dbg)
    dbg.start_file(path)
    assert rec.finished.wait(15)
    ev = [e for e in rec.events if e.type == "exception" and e.stack]
    assert len(ev) == 1, "no pause on the uncaught exception"
    e = ev[0]
    assert e.post_mortem and e.lineno == 4 and e.function == "f"
    assert [f.function for f in e.stack] == ["<module>", "f"]
    assert e.stack[-1].locals["b"][0] == "6" and "KeyError" in e.exception
    assert rec.output() == ""
    err = rec.output("stderr")
    assert "KeyError: 6" in err
    assert "_child.py" not in err and "bdb.py" not in err
    assert err.count("prog.py") == 2  # <module> and f only
    assert [e for e in rec.events if e.type == "finished"][0].exit_code == 1


def test_handled_exception_does_not_pause_even_when_stepping(tmp_path):
    path = write(tmp_path, """\
        try:
            raise ValueError("handled")
        except ValueError:
            pass
        def g():
            try:
                {}["k"]
            except KeyError:
                return 1
        g()
        print("end")
    """)
    dbg = IdleNextDebugger(BreakpointManager())
    rec = Recorder(dbg, on_line=lambda ev: dbg.step())
    dbg.start_file(path, stop_on_entry=True)
    assert rec.finished.wait(15)
    assert not [e for e in rec.events if e.type == "exception"]
    assert rec.output() == "end\n"
    assert 8 in rec.lines()


def test_exit_codes_and_sys_exit_message(tmp_path):
    for body, code, err in (("import sys\nsys.exit(3)\n", 3, ""),
                            ("import sys\nsys.exit('bye now')\n", 1, "bye now\n"),
                            ("raise SystemExit\n", 0, ""),
                            ("print('ok')\n", 0, "")):
        path = write(tmp_path, body)
        dbg = IdleNextDebugger(BreakpointManager())
        rec = Recorder(dbg)
        dbg.start_file(path)
        assert rec.finished.wait(15)
        assert not [e for e in rec.events if e.type == "exception"], body
        assert rec.output("stderr") == err, body
        assert [e for e in rec.events if e.type == "finished"][0].exit_code == code, body


def test_stopped_session_reports_no_exit_code(tmp_path):
    path = write(tmp_path, "import time\ntime.sleep(60)\n")
    dbg = IdleNextDebugger(BreakpointManager())
    rec = Recorder(dbg, on_line=None)
    dbg.start_file(path)
    time.sleep(0.3)
    stop_and_wait(dbg, rec)
    assert [e for e in rec.events if e.type == "finished"][0].exit_code is None


# -- stepping only through user code ----------------------------------------

LIB_PROG = """\
    import json
    def cb(o):
        return str(o)
    x = json.dumps({"a": 1})
    y = json.dumps(object(), default=cb)
    print(x, y)
"""


def test_step_into_skips_stdlib_but_reaches_user_callbacks(tmp_path):
    path = write(tmp_path, LIB_PROG)
    dbg = IdleNextDebugger(BreakpointManager())
    rec = Recorder(dbg, on_line=lambda ev: dbg.step())
    dbg.start_file(path, stop_on_entry=True)
    assert rec.finished.wait(20)
    stops = [(os.path.basename(e.filename), e.lineno) for e in rec.events if e.type == "line"]
    assert all(name == "prog.py" for name, _ in stops), stops
    assert [ln for _, ln in stops] == [1, 2, 4, 5, 3, 6], stops


def test_step_out_of_callback_returns_to_next_user_line(tmp_path):
    path = write(tmp_path, LIB_PROG)
    mgr = BreakpointManager()
    mgr.add(path, 3)
    dbg = IdleNextDebugger(mgr)
    rec = Recorder(dbg, on_line=lambda ev: dbg.step_out())
    dbg.start_file(path)
    assert rec.finished.wait(20)
    stops = [(os.path.basename(e.filename), e.lineno) for e in rec.events if e.type == "line"]
    assert stops == [("prog.py", 3), ("prog.py", 6)], stops


def test_breakpoint_in_library_file_still_triggers(tmp_path):
    path = write(tmp_path, "import json\njson.dumps({})\nprint('end')\n")
    lib = subprocess.run([sys.executable, "-c", "import json;print(json.__file__)"],
                         capture_output=True, text=True, check=True).stdout.strip()
    with open(lib, encoding="utf-8") as f:
        target = next(i for i, l in enumerate(f, 1)
                      if l.strip().startswith("return _default_encoder.encode(obj)"))
    mgr = BreakpointManager()
    mgr.add(lib, target)
    dbg = IdleNextDebugger(mgr)
    rec = Recorder(dbg)
    dbg.start_file(path)
    assert rec.finished.wait(20)
    stops = [(e.filename, e.lineno) for e in rec.events if e.type == "line"]
    assert stops == [(lib, target)], stops


# -- conditions that fail and evaluation in a chosen frame -------------------

def test_condition_that_raises_stops_and_says_why(tmp_path):
    path = write(tmp_path, "a = 1\nb = a + 1\nprint(b)\n")
    mgr = BreakpointManager()
    mgr.add(path, 2, condition="undefined_name > 1")
    dbg = IdleNextDebugger(mgr)
    rec = Recorder(dbg)
    dbg.start_file(path)
    assert rec.finished.wait(15)
    stops = [e for e in rec.events if e.type == "line"]
    assert [e.lineno for e in stops] == [2] and stops[0].breakpoint
    assert "NameError" in stops[0].condition_error and "undefined_name" in stops[0].condition_error


def test_false_and_true_conditions_carry_no_error(tmp_path):
    path = write(tmp_path, "for i in range(3):\n    pass\n")
    mgr = BreakpointManager()
    mgr.add(path, 2, condition="i == 2")
    dbg = IdleNextDebugger(mgr)
    rec = Recorder(dbg)
    dbg.start_file(path)
    assert rec.finished.wait(15)
    stops = [e for e in rec.events if e.type == "line"]
    assert len(stops) == 1 and stops[0].condition_error is None


NESTED = """\
    def inner(n):
        local_in = n * 10
        return local_in

    def outer():
        local_out = 7
        return inner(local_out)

    outer()
"""


def test_evaluate_in_selected_frame(tmp_path):
    path = write(tmp_path, NESTED)
    mgr = BreakpointManager()
    mgr.add(path, 3)
    dbg = IdleNextDebugger(mgr)
    rec = Recorder(dbg, on_line=None)
    dbg.start_file(path)
    try:
        assert rec.paused.wait(10)
        stack = rec.events[-1].stack
        assert [f.function for f in stack] == ["<module>", "outer", "inner"]
        assert dbg.evaluate("local_in") == "70"                 # default: innermost
        assert dbg.evaluate("local_in", frame=2) == "70"
        assert dbg.evaluate("local_out", frame=1) == "7"
        assert dbg.evaluate("callable(outer)", frame=0) == "True"
        try:
            dbg.evaluate("local_out", frame=2)                  # not visible in inner
            raise AssertionError("expected NameError")
        except RuntimeError as e:
            assert "NameError" in str(e)
        dbg.continue_execution()
        assert rec.finished.wait(15)
    finally:
        if not rec.finished.is_set():
            stop_and_wait(dbg, rec)


def test_evaluate_async_reports_through_events(tmp_path):
    path = write(tmp_path, NESTED)
    mgr = BreakpointManager()
    mgr.add(path, 3)
    dbg = IdleNextDebugger(mgr)
    rec = Recorder(dbg, on_line=None)
    dbg.start_file(path)
    try:
        assert rec.paused.wait(10)
        dbg.evaluate_async("local_in + 1", frame=2)
        dbg.evaluate_async("nope", frame=2)
        assert wait_until(lambda: len([e for e in rec.events if e.type == "evaluated"]) == 2)
        by_expr = {e.expression: e for e in rec.events if e.type == "evaluated"}
        assert by_expr["local_in + 1"].text == "71" and by_expr["local_in + 1"].exception is None
        assert "NameError" in by_expr["nope"].exception
    finally:
        stop_and_wait(dbg, rec)


def test_evaluate_async_when_running_reports_an_error(tmp_path):
    path = write(tmp_path, "import time\nprint('ready', flush=True)\ntime.sleep(30)\n")
    dbg = IdleNextDebugger(BreakpointManager())
    rec = Recorder(dbg, on_line=None)
    dbg.start_file(path)
    try:
        assert wait_until(lambda: "ready" in rec.output())
        dbg.evaluate_async("1 + 1")
        assert wait_until(lambda: any(e.type == "evaluated" for e in rec.events))
        ev = [e for e in rec.events if e.type == "evaluated"][0]
        assert "not paused" in ev.exception
    finally:
        stop_and_wait(dbg, rec)


def test_step_out_reaches_caller_in_another_file_that_had_no_breakpoint(tmp_path):
    write(tmp_path, "def f():\n    a = 1\n    return a\n", name="helper.py")
    main = write(tmp_path, "import helper\nvalue = helper.f()\nprint(value)\n", name="main.py")
    mgr = BreakpointManager()
    mgr.add(str(tmp_path / "helper.py"), 3)
    dbg = IdleNextDebugger(mgr)
    rec = Recorder(dbg, on_line=lambda ev: dbg.step_out())
    dbg.start_file(main)
    assert rec.finished.wait(15)
    stops = [(os.path.basename(e.filename), e.lineno) for e in rec.events if e.type == "line"]
    assert stops == [("helper.py", 3), ("main.py", 3)], stops


def test_untraced_program_runs_close_to_full_speed(tmp_path):
    """No breakpoints, no stepping: the debuggee must not pay for a line trace."""
    # CPU time of the running thread: tracing costs CPU, other load does not count
    body = """\
        import time
        def f(x):
            return x + 1
        t = time.thread_time()
        n = 0
        for i in range(200000):
            n = f(n)
        print(time.thread_time() - t)
    """
    path = write(tmp_path, body)
    dbg = IdleNextDebugger(BreakpointManager())
    rec = Recorder(dbg, on_line=None)
    dbg.start_file(path)
    assert rec.finished.wait(60)
    traced = float(rec.output())
    plain = subprocess.run([sys.executable, path], capture_output=True, text=True,
                           check=True).stdout
    # Per-line tracing costs 10x or more; per-call dispatch only is within a few times.
    assert traced < max(float(plain) * 6, 0.25), (traced, float(plain))


def test_evaluate_after_a_thread_exception_does_not_stop_at_breakpoints(tmp_path):
    path = write(tmp_path, """\
        import threading
        def helper():
            return 42
        def work():
            return 1 / 0
        t = threading.Thread(target=work)
        t.start()
        t.join()
    """)
    mgr = BreakpointManager()
    mgr.add(path, 3)
    dbg = IdleNextDebugger(mgr)
    rec = Recorder(dbg, on_line=None)
    dbg.start_file(path)
    try:
        assert rec.paused.wait(15)
        assert rec.events[-1].type == "exception", rec.types()
        assert dbg.evaluate("helper()") == "42"
        dbg.continue_execution()
        assert rec.finished.wait(15)
    finally:
        dbg.stop()

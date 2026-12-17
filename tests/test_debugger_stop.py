"""Stopping the debugger returns at once and ends the debuggee's whole process group."""

import os
import re
import signal
import textwrap
import threading
import time

import pytest

from idlenext.services.debugger.debugger import IdleNextDebugger

posix_only = pytest.mark.skipif(os.name != "posix", reason="process groups are POSIX")

SPAWN = textwrap.dedent("""\
    import subprocess, sys, time
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    print("grandchild", p.pid, flush=True)
    %s
""")


def _alive(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (FileNotFoundError, ProcessLookupError):
        return False
    except OSError:
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False


def _wait_for(cond, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class Rec:
    def __init__(self, dbg):
        self.events = []
        self.finished = threading.Event()
        dbg.set_event_callback(self.on)

    def on(self, ev):
        self.events.append(ev)
        if ev.type == "finished":
            self.finished.set()

    def grandchild(self):
        text = "".join(e.text for e in list(self.events) if e.type == "output")
        m = re.search(r"grandchild (\d+)\n", text)
        return int(m.group(1)) if m else None


def _script(tmp_path, tail):
    p = tmp_path / "prog.py"
    p.write_text(SPAWN % tail)
    return str(p)


@posix_only
def test_stop_returns_quickly_and_kills_a_surviving_grandchild(tmp_path):
    dbg = IdleNextDebugger()
    rec = Rec(dbg)
    dbg.start_file(_script(tmp_path, "time.sleep(60)"))
    assert _wait_for(lambda: rec.grandchild() is not None), "grandchild never reported"
    pid = rec.grandchild()
    try:
        t0 = time.monotonic()
        dbg.stop()
        took = time.monotonic() - t0
        assert took < 0.3, f"stop() blocked the caller for {took:.2f}s"
        assert _wait_for(lambda: not _alive(pid), 5.0), "the grandchild survived Stop"
        assert rec.finished.wait(10)
    finally:
        if _alive(pid):
            os.kill(pid, signal.SIGKILL)


@posix_only
def test_a_background_process_started_by_a_finished_program_is_left_alone(tmp_path):
    dbg = IdleNextDebugger()
    rec = Rec(dbg)
    t0 = time.monotonic()
    dbg.start_file(_script(tmp_path, "pass"))
    try:
        assert rec.finished.wait(15)
        took = time.monotonic() - t0
        pid = rec.grandchild()
        assert pid is not None
        assert took < 3.0, f"finished took {took:.2f}s"
        assert _alive(pid), "a normal end must not kill background processes"
        assert rec.events[-1].exit_code == 0
    finally:
        pid = rec.grandchild()
        if pid and _alive(pid):
            os.kill(pid, signal.SIGKILL)


def test_stop_does_not_wait_for_pipe_readers(tmp_path):
    p = tmp_path / "prog.py"
    p.write_text("import time\nprint('up', flush=True)\ntime.sleep(60)\n")
    dbg = IdleNextDebugger()
    rec = Rec(dbg)
    dbg.start_file(str(p))
    assert _wait_for(lambda: any(e.type == "output" for e in rec.events))
    t0 = time.monotonic()
    dbg.stop()
    assert time.monotonic() - t0 < 0.3
    assert rec.finished.wait(10)
    assert not dbg.is_running

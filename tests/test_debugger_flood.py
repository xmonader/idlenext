"""A debuggee that prints without end must not exhaust memory or freeze the window."""

import os
import time
import tkinter as tk

import pytest

from idlenext.core.settings import Settings
from idlenext.ui.main_window import MainWindow

FLOOD = "while True:\n    print('x' * 80)\n"
BACKLOG_ABORT = 100_000      # a failing run stops here instead of eating memory


@pytest.fixture
def env(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    win = MainWindow(root, Settings(tmp_path / "settings.json"), start_empty=True)
    yield root, win, tmp_path
    try:
        win.debugger.stop()
        win.shell.shutdown()
        root.destroy()
    except tk.TclError:
        pass


def rss_mb():
    with open("/proc/self/statm") as f:
        return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1e6


def start(win, tmp_path, body, name="prog.py"):
    p = tmp_path / name
    p.write_text(body)
    win._open_file(str(p))
    win._start_debug()


def run_ui(root, seconds, win=None, tick=0.005, gaps=None):
    """Pump Tk for ``seconds``; return the worst gap between two ticks.

    When ``gaps`` is a list, the CPU seconds this thread spent on every tick
    are appended to it: unlike the gap, they do not grow while other programs
    hold the processors.
    """
    worst, last, end = 0.0, time.monotonic(), time.monotonic() + seconds
    while time.monotonic() < end:
        busy = time.thread_time()
        root.update()
        now = time.monotonic()
        if gaps is not None:
            gaps.append(time.thread_time() - busy)
        worst, last = max(worst, now - last), now
        if win is not None and win._debug_queue.qsize() > BACKLOG_ABORT:
            raise AssertionError(f"event backlog grew past {BACKLOG_ABORT}")
        time.sleep(tick)
    return worst


def pump(root, cond, timeout=30.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        root.update()
        if cond():
            return True
        time.sleep(0.01)
    return False


def x_lines(win):
    return win.shell.full_text().count("x" * 80)


def test_endless_output_stays_bounded_and_the_window_responsive(env):
    root, win, tmp_path = env
    before = rss_mb()
    start(win, tmp_path, FLOOD)
    gaps = []
    worst = run_ui(root, 3.0, win, gaps=gaps)
    backlog = win._debug_queue.qsize()
    grown = rss_mb() - before
    slow = sum(1 for g in gaps if g > 0.1)
    print(f"backlog={backlog} rss_growth={grown:.0f}MB worst_stall={worst * 1000:.0f}ms "
          f"ticks={len(gaps)} slow_ticks={slow} shown={x_lines(win)}")
    assert backlog < 1000
    assert grown < 150
    # A loaded machine can delay a tick; a window starved by output works on
    # one tick after another for too long, or stalls for seconds at a time.
    assert worst < 1.0
    assert slow <= len(gaps) // 6, f"{slow} of {len(gaps)} ticks kept the window busy over 100 ms"
    assert x_lines(win) > 100, "output should keep flowing while the program runs"


def test_stop_drops_undisplayed_output_at_once(env):
    root, win, tmp_path = env
    start(win, tmp_path, FLOOD)
    run_ui(root, 1.5, win)
    t0 = time.monotonic()
    win._stop_debug()
    took = time.monotonic() - t0
    assert took < 0.3, f"Stop blocked the Tk thread for {took:.2f}s"
    assert win._debug_queue.qsize() < 5
    shown = x_lines(win)
    run_ui(root, 1.5, win)
    assert x_lines(win) - shown <= 1, "output kept appearing after Stop"
    assert pump(root, lambda: not win.debugger.is_running, 10)


def test_control_events_keep_their_place_between_large_outputs(env):
    root, win, tmp_path = env
    body = ("for i in range(6000):\n    print('A%05d' % i)\n"
            "marker = 1\n"
            "for i in range(6000):\n    print('B%05d' % i)\n")
    p = tmp_path / "prog.py"
    p.write_text(body)
    win._open_file(str(p))
    win.breakpoint_manager.add(str(p), 3)
    win._start_debug()
    shell = win.shell
    assert pump(root, lambda: win.debugger.is_running and win.debugger._session.paused)
    assert pump(root, lambda: "A05999" in shell.full_text(), 30), "output before the pause was lost"
    assert "B00000" not in shell.full_text()
    win._debug_continue()
    assert pump(root, lambda: "[Debug session finished]" in shell.full_text(), 60)
    text = shell.full_text()
    a = [text.index("A%05d" % i) for i in (0, 5999)]
    b = [text.index("B%05d" % i) for i in (0, 5999)]
    assert a[0] < a[1] < b[0] < b[1] < text.index("[Debug session finished]")


def test_queue_merges_output_keeps_order_and_bounds_pieces():
    from idlenext.services.debugger.debugger import DebugEvent
    from idlenext.services.debugger.event_queue import DebugEventQueue
    q = DebugEventQueue(output_limit=100, piece=10)
    q.put(DebugEvent(type="output", stream="stdout", text="a" * 15))
    q.put(DebugEvent(type="output", stream="stdout", text="b" * 15))
    q.put(DebugEvent(type="output", stream="stderr", text="e" * 5))
    q.put(DebugEvent(type="resumed"))
    q.put(DebugEvent(type="output", stream="stderr", text="f" * 5))
    assert q.qsize() == 4
    got = []
    while q.qsize():
        e = q.get_nowait()
        got.append((e.type, e.stream, e.text))
    assert got == [("output", "stdout", "a" * 10), ("output", "stdout", "a" * 5 + "b" * 5),
                   ("output", "stdout", "b" * 10), ("output", "stderr", "e" * 5),
                   ("resumed", "", ""), ("output", "stderr", "f" * 5)]
    assert q.pending_output == 0


def test_queue_blocks_producers_when_full_and_stop_releases_them():
    import threading
    from idlenext.services.debugger.debugger import DebugEvent
    from idlenext.services.debugger.event_queue import DebugEventQueue
    q = DebugEventQueue(output_limit=100, piece=10)
    q.put(DebugEvent(type="output", stream="stdout", text="x" * 100))
    assert not q.wait_for_room(0.05)
    released = threading.Event()
    threading.Thread(target=lambda: (q.wait_for_room(5.0), released.set()), daemon=True).start()
    q.put(DebugEvent(type="exception", exception="boom"))  # control never waits
    q.drop_output()
    assert released.wait(2.0)
    assert q.get_nowait().type == "exception"

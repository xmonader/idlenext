"""Out-of-process debugger.

The debuggee runs under bdb in a child Python process (``_child.py``), so
os._exit(), crashes, blocking C calls or runaway loops cannot take the IDE
down. Control and events travel as JSON lines over two dedicated pipes; the
debuggee's own stdout/stderr come back as 'output' events.

Breakpoint changes and pause requests reach a running program, scripts may use
threads, and only one thread at a time is paused toward the IDE; the rules are
in the docstring of ``_child.py``.

Event callbacks are invoked from background reader threads (never the Tk main
thread); consumers must marshal to the UI thread themselves. Calls to the
callback are serialized.
"""

import atexit
import codecs
import itertools
import json
import logging
import os
import queue
import select
import signal
import subprocess
import threading
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from idlenext.core import interpreters as ip

logger = logging.getLogger(__name__)

_CHILD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_child.py")
_live_procs = set()
_live_lock = threading.Lock()


@atexit.register
def _kill_leftovers() -> None:
    with _live_lock:
        procs = list(_live_procs)
    for p in procs:
        try:
            p.kill()
            p.wait(timeout=2)
        except (OSError, subprocess.SubprocessError):
            pass


@dataclass
class StackFrame:
    """A stack frame snapshot. Variable values are (repr, type_name) tuples."""
    filename: str
    lineno: int
    function: str
    locals: Dict[str, Tuple[str, str]]
    globals: Dict[str, Tuple[str, str]]


@dataclass
class DebugEvent:
    """Event sent from debugger to UI.

    type is one of:
      'line'      paused at filename:lineno (stack populated, breakpoint=bool;
                  condition_error is set when the breakpoint's condition raised)
      'exception' paused on an uncaught exception that is about to end the
                  program or a thread (stack populated, post_mortem=True: only
                  Continue and inspection make sense), or, with an empty
                  stack, an error that ended the run before any user code
      'evaluated' result of evaluate_async: ``expression``, ``text`` (the value)
                  or ``exception`` (why it failed)
      'output'    debuggee output: ``stream`` ('stdout'|'stderr') and ``text``
      'resumed'   Continue or a step command was sent; the program runs again
      'stopped'   the user stopped the session
      'finished'  the debuggee process is gone (always the last event);
                  ``exit_code`` is its exit status, None if the user stopped it
    """
    type: str
    filename: str = ""
    lineno: int = 0
    function: str = ""
    stack: List[StackFrame] = None
    exception: Optional[str] = None
    return_value: Any = None
    stream: str = ""
    text: str = ""
    breakpoint: bool = False
    condition_error: Optional[str] = None
    post_mortem: bool = False
    exit_code: Optional[int] = None
    expression: str = ""

    def __post_init__(self):
        if self.stack is None:
            self.stack = []


_STDIN_CHUNK = 64 * 1024
_STDIN_QUEUE_CHUNKS = 256  # 16 MB of pending input per session


class _Session:
    """State of one child process."""

    def __init__(self, proc: subprocess.Popen, cmd_w, evt_r):
        self.proc = proc
        self.cmd_w = cmd_w
        self.evt_r = evt_r
        self.write_lock = threading.Lock()
        # Debuggee stdin is fed by a writer thread so a child that never
        # reads can only fill this bounded queue, never block the Tk thread.
        self.stdin_q: "queue.Queue[bytes]" = queue.Queue(maxsize=_STDIN_QUEUE_CHUNKS)
        self.stdin_closing = threading.Event()  # EOF after the queue drains
        self.stdin_dead = False
        self.stdin_writer: Optional[threading.Thread] = None
        self.paused = False
        self.pause_pending = False
        self.initialized = False  # init command written; live updates may follow
        self.stop_requested = False
        self.finished_sent = False
        self.done = threading.Event()  # _finish has completed
        self.threads: List[threading.Thread] = []
        self.pending: Dict[int, "queue.Queue"] = {}
        self.last_stack: List[StackFrame] = []


class IdleNextDebugger:
    """Debugger for IdleNext (bdb in a child process)."""

    def __init__(self, breakpoint_manager=None):
        self.breakpoint_manager = breakpoint_manager
        if breakpoint_manager is not None:
            breakpoint_manager.add_listener(self._sync_breakpoints)
        self._event_queue = queue.Queue()
        self._on_event: Optional[Callable[[DebugEvent], None]] = None
        self._emit_lock = threading.Lock()
        # Called by an output reader before it reads its pipe; it blocks up to
        # ``timeout`` seconds and returns True once the consumer has room.
        self._output_throttle: Optional[Callable[[float], bool]] = None
        self._session: Optional[_Session] = None
        self._running = False
        self._ids = itertools.count(1)
        # Returns the interpreter for the next session (may raise
        # ip.InterpreterMissing). Without one the IDE's own is used.
        self.interpreter_provider: Optional[Callable[[], ip.Interpreter]] = None

    # -- events -----------------------------------------------------------

    def set_event_callback(self, callback: Callable[[DebugEvent], None]) -> None:
        """Set callback for debug events (called from reader threads)."""
        self._on_event = callback

    def set_output_throttle(self, wait_for_room: Callable[[float], bool]) -> None:
        """Back-pressure for debuggee output.

        ``wait_for_room(timeout)`` is called from the output reader threads
        before each read of the debuggee's pipes. While it returns False the
        pipes are left unread, so a program that prints faster than the UI
        shows blocks in its own write instead of filling memory.
        """
        self._output_throttle = wait_for_room

    def get_event(self, timeout: Optional[float] = None) -> Optional[DebugEvent]:
        """Get next buffered event (only buffered when no callback is set)."""
        try:
            return self._event_queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def _emit(self, event: DebugEvent) -> None:
        with self._emit_lock:
            if not self._on_event:
                self._event_queue.put(event)
                return
            try:
                self._on_event(event)
            except Exception:
                logger.exception("debug event callback failed")

    # -- breakpoints ------------------------------------------------------

    def _breakpoint_snapshot(self) -> Dict[str, list]:
        snap: Dict[str, list] = {}
        if self.breakpoint_manager:
            for path, bps in self.breakpoint_manager.get_all().items():
                items = [{"line": bp.line, "condition": bp.condition,
                          "ignore": bp.ignore_count}
                         for bp in bps.values() if bp.enabled]
                if items:
                    snap[path] = items
        return snap

    def _sync_breakpoints(self) -> None:
        """Push the current breakpoints to the child, running or paused."""
        s = self._session
        if s is not None and s.initialized and not s.finished_sent:
            self._write(s, {"cmd": "breakpoints",
                            "breakpoints": self._breakpoint_snapshot()})

    # -- process plumbing -------------------------------------------------

    def _write(self, s: _Session, msg: dict) -> bool:
        data = (json.dumps(msg) + "\n").encode("utf-8")
        with s.write_lock:
            try:
                s.cmd_w.write(data)
                s.cmd_w.flush()
                return True
            except (OSError, ValueError):  # child gone / pipe closed
                return False

    def _emit_output(self, s: _Session, stream: str, text: str) -> None:
        """Emit output unless Stop was pressed (checked under the emit lock)."""
        with self._emit_lock:
            if s.stop_requested or not self._on_event:
                if not self._on_event:
                    self._event_queue.put(DebugEvent(type="output", stream=stream, text=text))
                return
            try:
                self._on_event(DebugEvent(type="output", stream=stream, text=text))
            except Exception:
                logger.exception("debug event callback failed")

    @staticmethod
    def _readable(fd: int, timeout: float) -> bool:
        """True if ``fd`` has data or EOF; always True where select cannot watch pipes."""
        if os.name != "posix":
            return True
        try:
            return bool(select.select([fd], [], [], timeout)[0])
        except (OSError, ValueError):
            return True

    def _read_output(self, s: _Session, pipe, stream: str) -> None:
        """Forward one output pipe until EOF.

        Ends early when the debuggee is gone and the pipe holds nothing more,
        so a background process that inherited the pipe cannot keep the
        session open. After Stop everything still in the pipe is discarded.
        """
        dec = codecs.getincrementaldecoder("utf-8")(errors="replace")
        fd = pipe.fileno()
        throttle = self._output_throttle
        try:
            while True:
                while throttle is not None and not s.stop_requested and not throttle(0.1):
                    pass
                if not self._readable(fd, 0.1):
                    if s.proc.poll() is not None:
                        break
                    continue
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                if s.stop_requested:
                    continue
                text = dec.decode(chunk)
                if text:
                    self._emit_output(s, stream, text)
            tail = dec.decode(b"", final=True)
            if tail and not s.stop_requested:
                self._emit_output(s, stream, tail)
        except (OSError, ValueError):
            pass
        finally:
            pipe.close()

    @staticmethod
    def _frames(raw: list) -> List[StackFrame]:
        return [StackFrame(
            filename=f["filename"], lineno=f["lineno"], function=f["function"],
            locals={k: tuple(v) for k, v in f["locals"].items()},
            globals={k: tuple(v) for k, v in f["globals"].items()},
        ) for f in raw]

    def _read_events(self, s: _Session) -> None:
        try:
            for raw in s.evt_r:
                try:
                    msg = json.loads(raw)
                    self._dispatch(s, msg)
                except (ValueError, KeyError, TypeError):
                    logger.warning("bad debugger message: %.200r", raw, exc_info=True)
        except (OSError, ValueError):
            pass
        finally:
            try:
                self._finish(s)
            finally:
                s.done.set()

    def _dispatch(self, s: _Session, msg: dict) -> None:
        kind = msg["type"]
        if kind == "result":
            q = s.pending.get(msg["id"])
            if q:
                q.put((msg["ok"], msg["value"]))
            return
        if kind == "finished":
            return  # synthesized in _finish once the process is reaped
        stack = self._frames(msg.get("stack", []))
        if stack:
            s.last_stack = stack
            s.paused = True
            s.pause_pending = False
        ev = DebugEvent(
            type=kind, filename=msg.get("filename", ""), lineno=msg.get("lineno", 0),
            function=msg.get("function", ""), stack=stack,
            exception=msg.get("exception"), breakpoint=bool(msg.get("breakpoint")),
            condition_error=msg.get("condition_error"),
            post_mortem=bool(msg.get("post_mortem")),
        )
        if kind == "line" and ev.breakpoint and self.breakpoint_manager:
            self.breakpoint_manager.increment_hit_count(ev.filename, ev.lineno)
        self._emit(ev)

    def _finish(self, s: _Session) -> None:
        """Reap the child, drain its output, then emit 'stopped'/'finished'."""
        self._terminate(s.proc)
        # Output readers end once the pipes are drained (see _read_output); a
        # slow consumer can hold them back, so wait for them rather than let
        # 'finished' overtake output.
        for t in s.threads:
            if t is not threading.current_thread():
                t.join(timeout=30.0)
        try:
            s.evt_r.close()
        except OSError:
            pass
        with s.write_lock:
            try:
                s.cmd_w.close()
            except OSError:
                pass
        self._close_stdin(s)
        w = s.stdin_writer
        if w is not None and w is not threading.current_thread():
            w.join(timeout=2.0)
        with _live_lock:
            _live_procs.discard(s.proc)
        for q in list(s.pending.values()):
            q.put((False, "debugger process ended"))
        if s.finished_sent:
            return
        s.finished_sent = True
        s.paused = False
        s.pause_pending = False
        if self._session is s:
            self._running = False
        if s.stop_requested:
            self._emit(DebugEvent(type="stopped"))
        code = None if s.stop_requested else s.proc.returncode
        self._emit(DebugEvent(type="finished", exit_code=code))

    @staticmethod
    def _close_stdin(s: _Session) -> None:
        """Request EOF: the writer closes the pipe once queued input is flushed."""
        s.stdin_closing.set()

    @staticmethod
    def _stdin_writer(s: _Session) -> None:
        """Sole owner of proc.stdin writes; closes it on exit."""
        stdin = s.proc.stdin
        try:
            while True:
                try:
                    chunk = s.stdin_q.get(timeout=0.1)
                except queue.Empty:
                    if s.stdin_closing.is_set():
                        return
                    continue
                try:
                    stdin.write(chunk)
                    stdin.flush()
                except (OSError, ValueError):  # child gone / stdin closed
                    return
        finally:
            s.stdin_dead = True
            try:
                stdin.close()
            except (OSError, ValueError):
                pass  # flush of buffered data failed: child already gone

    @staticmethod
    def _terminate(proc: subprocess.Popen, grace: float = 0.5) -> None:
        """Make sure the process is dead and reaped (terminate, then kill)."""
        if proc.poll() is None and grace:
            # Normal exit takes a moment after 'finished'; give it that, then force.
            try:
                proc.wait(timeout=grace)
            except subprocess.TimeoutExpired:
                pass
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    # -- public API -------------------------------------------------------

    def start_file(self, filepath: str, stop_on_entry: bool = False) -> None:
        """Start debugging a file (decoded by the child per PEP 263).

        By default runs until the first breakpoint/exception or completion;
        with stop_on_entry=True it pauses on the first line.
        """
        self._launch({"path": os.path.abspath(filepath), "code": None,
                      "stop_on_entry": stop_on_entry})

    def start(self, code: str, filename: str = "<string>",
              stop_on_entry: bool = False) -> None:
        """Start debugging a source string (see start_file)."""
        self._launch({"path": None, "code": code, "filename": filename,
                      "stop_on_entry": stop_on_entry})

    def _launch(self, init: dict) -> None:
        if self._session is not None:
            old = self._session
            self.stop()
            # The old session's last events must reach the consumer before the
            # new session's first ones.
            old.done.wait(5.0)
        cwd = os.path.dirname(init["path"]) if init.get("path") else None
        # Resolved once per session: a running session keeps its interpreter
        # even if the choice changes. Raises InterpreterMissing if it is gone.
        interp = (self.interpreter_provider() if self.interpreter_provider
                  else ip.resolve(ip.AUTO, None))
        env = ip.child_env(interp, extra={
            "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
        cmd_r, cmd_w = os.pipe()
        evt_r, evt_w = os.pipe()
        try:
            proc = subprocess.Popen(
                [interp.path, "-u", _CHILD, str(cmd_r), str(evt_w)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, pass_fds=(cmd_r, evt_w),
                cwd=cwd, env=env,
                # Its own session and process group: Stop ends the whole group.
                start_new_session=(os.name == "posix"),
            )
        except BaseException:
            for fd in (cmd_r, cmd_w, evt_r, evt_w):
                os.close(fd)
            raise
        os.close(cmd_r)
        os.close(evt_w)
        s = _Session(proc, os.fdopen(cmd_w, "wb"), os.fdopen(evt_r, "r", encoding="utf-8"))
        with _live_lock:
            _live_procs.add(proc)
        self._session = s
        self._running = True
        s.threads = [
            threading.Thread(target=self._read_output, args=(s, proc.stdout, "stdout"), daemon=True),
            threading.Thread(target=self._read_output, args=(s, proc.stderr, "stderr"), daemon=True),
        ]
        for t in s.threads:
            t.start()
        init = dict(init, cmd="init", breakpoints=self._breakpoint_snapshot())
        s.stdin_writer = threading.Thread(target=self._stdin_writer, args=(s,), daemon=True)
        s.stdin_writer.start()
        self._write(s, init)
        s.initialized = True
        t = threading.Thread(target=self._read_events, args=(s,), daemon=True)
        s.threads.append(t)
        t.start()

    def send_input(self, text: str) -> bool:
        """Queue text for the debuggee's stdin; never blocks the caller. False
        if there is no live session, stdin is closed, or the child is not
        consuming input and the pending-input buffer is full (text dropped)."""
        s = self._session
        if s is None or s.stdin_dead or s.stdin_closing.is_set():
            return False
        data = text.encode("utf-8")
        chunks = [data[i:i + _STDIN_CHUNK] for i in range(0, len(data), _STDIN_CHUNK)]
        if _STDIN_QUEUE_CHUNKS - s.stdin_q.qsize() < len(chunks):
            logger.warning("debuggee is not reading stdin; dropping %d bytes of input", len(data))
            return False
        try:
            for c in chunks:
                s.stdin_q.put_nowait(c)
        except queue.Full:
            logger.warning("debuggee is not reading stdin; input truncated")
            return False
        return True

    def close_input(self) -> None:
        """Close the debuggee's stdin (EOF for input()) after queued input."""
        s = self._session
        if s is not None:
            self._close_stdin(s)

    @staticmethod
    def _kill_group(proc: subprocess.Popen) -> None:
        """Kill the debuggee and everything it started in its process group."""
        try:
            if os.name == "posix":
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
        except (OSError, ProcessLookupError):
            try:
                proc.kill()
            except OSError:
                pass

    def stop(self) -> None:
        """Kill the debuggee and its process group; returns without waiting.

        Output not yet delivered is dropped. The reader threads finish the
        cleanup and then emit 'stopped' and 'finished' (see wait_finished).
        """
        s = self._session
        if s is None or s.finished_sent or s.proc.poll() is not None:
            return  # nothing running; a dead leader's pid may already be reused
        s.stop_requested = True
        s.paused = False
        self._kill_group(s.proc)
        with self._emit_lock:
            pass  # an output callback that began before Stop has returned
        try:
            s.proc.wait(timeout=0.1)  # SIGKILL: a moment, only to reap it
        except subprocess.TimeoutExpired:
            pass

    def _resume(self, cmd: str) -> None:
        s = self._session
        if s is None or not s.paused:
            return  # nothing is waiting for a command
        s.paused = False
        self._emit(DebugEvent(type="resumed"))  # before the command: orders ahead of the next stop
        self._write(s, {"cmd": cmd})

    def pause(self) -> None:
        """Ask a running program to stop at its next Python line.

        A program blocked in C code (a long sleep, a blocking read) stops when
        that call returns; until then ``pause_pending`` is True.
        """
        s = self._session
        if s is None or s.paused or s.pause_pending:
            return
        s.pause_pending = True
        if not self._write(s, {"cmd": "pause"}):
            s.pause_pending = False

    @property
    def pause_pending(self) -> bool:
        """True between pause() and the stop it asked for."""
        s = self._session
        return bool(s and s.pause_pending)

    def step(self) -> None:
        """Step to next line (into functions)."""
        self._resume("step")

    def step_over(self) -> None:
        """Step to next line (over functions)."""
        self._resume("next")

    def step_out(self) -> None:
        """Step out of current function."""
        self._resume("return")

    def continue_execution(self) -> None:
        """Continue execution until next breakpoint."""
        self._resume("continue")

    @property
    def is_running(self) -> bool:
        """Check if a debug session is active (False as soon as Stop was pressed)."""
        s = self._session
        return self._running and not (s is not None and s.stop_requested)

    def wait_finished(self, timeout: float) -> bool:
        """Wait until a stopped or ended session has emitted its last event."""
        s = self._session
        return s is None or s.done.wait(timeout)

    def get_locals(self) -> Dict[str, str]:
        """Locals (name -> repr) of the innermost frame at the last pause."""
        s = self._session
        if s and s.paused and s.last_stack:
            return {k: v[0] for k, v in s.last_stack[-1].locals.items()}
        return {}

    def get_globals(self) -> Dict[str, str]:
        """Globals (name -> repr) of the innermost frame at the last pause."""
        s = self._session
        if s and s.paused and s.last_stack:
            return {k: v[0] for k, v in s.last_stack[-1].globals.items()}
        return {}

    def _request(self, cmd: str, expr: str, frame: Optional[int] = None,
                 timeout: float = 5.0) -> str:
        s = self._session
        if s is None or not s.paused:
            raise RuntimeError("The program is not paused")
        rid = next(self._ids)
        q: "queue.Queue" = queue.Queue()
        s.pending[rid] = q
        try:
            if not self._write(s, {"cmd": cmd, "id": rid, "expr": expr,
                                    "frame": frame}):
                raise RuntimeError("debugger process ended")
            try:
                ok, value = q.get(timeout=timeout)
            except queue.Empty:
                raise TimeoutError("evaluation timed out") from None
        finally:
            s.pending.pop(rid, None)
        if not ok:
            raise RuntimeError(value)
        return value

    def evaluate(self, expression: str, frame: Optional[int] = None) -> str:
        """Evaluate an expression in a frame of the paused program; returns its repr.

        ``frame`` indexes the stack of the last pause event (outermost first);
        None means the innermost frame. Blocks up to 5 seconds: never call it
        on a UI thread (see evaluate_async). Raises RuntimeError if the program
        is not paused or the expression fails, TimeoutError if it does not answer.
        """
        return self._request("eval", expression, frame)

    def evaluate_async(self, expression: str, frame: Optional[int] = None) -> None:
        """Evaluate on a worker thread; the answer arrives as an 'evaluated' event."""
        def work() -> None:
            try:
                text, error = self.evaluate(expression, frame), None
            except (RuntimeError, TimeoutError) as e:
                text, error = "", str(e)
            self._emit(DebugEvent(type="evaluated", expression=expression,
                                  text=text, exception=error))

        threading.Thread(target=work, daemon=True, name="debug-evaluate").start()

    def execute(self, statement: str, frame: Optional[int] = None) -> None:
        """Execute a statement in a frame of the paused program."""
        self._request("exec", statement, frame)

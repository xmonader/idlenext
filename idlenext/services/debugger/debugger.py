"""Debugger implementation using bdb.Bdb."""

import bdb
import ctypes
import logging
import sys
import os
import threading
import queue
from typing import Optional, Callable, Dict, List, Any
from dataclasses import dataclass


logger = logging.getLogger(__name__)

_THIS_FILE = os.path.abspath(__file__)
_SKIPPED_FILES = {
    _THIS_FILE,
    os.path.abspath(bdb.__file__),
    os.path.abspath(threading.__file__),
}


class _DebuggerKill(BaseException):
    """Raised asynchronously in the debuggee thread to abort runaway code.

    Derives from BaseException so user code's ``except Exception`` cannot
    swallow it (bdb.BdbQuit is an Exception subclass).
    """


@dataclass
class StackFrame:
    """Represents a stack frame."""
    filename: str
    lineno: int
    function: str
    locals: Dict[str, Any]
    globals: Dict[str, Any]


@dataclass
class DebugEvent:
    """Event sent from debugger to UI."""
    type: str  # 'line', 'call', 'return', 'exception', 'stopped', 'finished'
    filename: str = ""
    lineno: int = 0
    function: str = ""
    stack: List[StackFrame] = None
    exception: Optional[str] = None
    return_value: Any = None

    def __post_init__(self):
        if self.stack is None:
            self.stack = []


class IdleNextDebugger(bdb.Bdb):
    """Debugger for IdleNext based on bdb.Bdb.

    This debugger runs the target code in a separate thread and
    communicates with the UI through a queue.
    """

    def __init__(self, breakpoint_manager=None):
        """Initialize the debugger.

        Args:
            breakpoint_manager: Optional BreakpointManager instance
        """
        super().__init__()

        self.breakpoint_manager = breakpoint_manager
        self._event_queue = queue.Queue()
        self._command_queue = queue.Queue()
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._current_frame = None
        self._stop_requested = False

        # Event callbacks
        self._on_event: Optional[Callable[[DebugEvent], None]] = None

    def set_event_callback(self, callback: Callable[[DebugEvent], None]) -> None:
        """Set callback for debug events."""
        self._on_event = callback

    def _send_event(self, event: DebugEvent) -> None:
        """Send an event to the UI."""
        if not self._on_event:
            # Only buffer when nobody consumes via callback; otherwise the
            # queue (and the locals it references) would grow without bound.
            self._event_queue.put(event)
            return
        try:
            # NOTE: runs on the debuggee thread; the callback must marshal
            # to the Tk main thread itself.
            self._on_event(event)
        except Exception:
            logger.exception("debug event callback failed")

    def get_event(self, timeout: Optional[float] = None) -> Optional[DebugEvent]:
        """Get next event from queue."""
        try:
            return self._event_queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def _get_stack_frames(self, frame) -> List[StackFrame]:
        """Get stack frames from current position."""
        frames = []
        while frame:
            # Filter out debugger frames
            filename = frame.f_code.co_filename
            if not self._is_debugger_frame(filename):
                frames.append(StackFrame(
                    filename=filename,
                    lineno=frame.f_lineno,
                    function=frame.f_code.co_name,
                    locals=dict(frame.f_locals),
                    globals={k: v for k, v in frame.f_globals.items()
                            if not k.startswith('__')},
                ))
            frame = frame.f_back

        return list(reversed(frames))

    def _is_debugger_frame(self, filename: str) -> bool:
        """Check if a frame belongs to the debugger itself."""
        if filename.startswith('<'):
            return False
        return os.path.abspath(filename) in _SKIPPED_FILES

    # Override bdb methods

    def user_line(self, frame):
        """Called when stopping at a line."""
        if self._stop_requested:
            raise bdb.BdbQuit()

        filename = frame.f_code.co_filename
        lineno = frame.f_lineno

        should_stop = self.stop_here(frame)
        if not should_stop:
            if self.breakpoint_manager:
                # The manager owns conditions / ignore counts; bdb only knows
                # which lines to trap. Frame filenames may differ from the
                # manager's keys only by canonicalization.
                key = filename
                if not self.breakpoint_manager.has(key, lineno):
                    key = self.canonic(filename)
                should_stop = self.breakpoint_manager.should_break(
                    key, lineno, frame.f_locals, frame.f_globals)
            else:
                should_stop = self.break_here(frame)

        if should_stop:
            self._current_frame = frame
            self._send_event(DebugEvent(
                type='line',
                filename=filename,
                lineno=lineno,
                function=frame.f_code.co_name,
                stack=self._get_stack_frames(frame),
            ))
            try:
                self._wait_for_command(frame)
            finally:
                self._current_frame = None

    def user_call(self, frame, argument_list):
        """Called when entering a function."""
        if self._stop_requested:
            raise bdb.BdbQuit()

        # Only stop if stepping into
        if self.stop_here(frame):
            self._current_frame = frame
            self._send_event(DebugEvent(
                type='call',
                filename=frame.f_code.co_filename,
                lineno=frame.f_lineno,
                function=frame.f_code.co_name,
                stack=self._get_stack_frames(frame),
            ))

    def user_return(self, frame, return_value):
        """Called when returning from a function."""
        if self._stop_requested:
            raise bdb.BdbQuit()

        if self.stop_here(frame):
            self._send_event(DebugEvent(
                type='return',
                filename=frame.f_code.co_filename,
                lineno=frame.f_lineno,
                function=frame.f_code.co_name,
                return_value=repr(return_value),
                stack=self._get_stack_frames(frame),
            ))

    def user_exception(self, frame, exc_info):
        """Called when an exception occurs."""
        exc_type, exc_value, exc_tb = exc_info
        self._send_event(DebugEvent(
            type='exception',
            filename=frame.f_code.co_filename,
            lineno=frame.f_lineno,
            function=frame.f_code.co_name,
            exception=f"{exc_type.__name__}: {exc_value}",
            stack=self._get_stack_frames(frame),
        ))
        self._wait_for_command(frame)

    def _sync_breakpoints(self) -> None:
        """Mirror the BreakpointManager's enabled breakpoints into bdb."""
        self.clear_all_breaks()
        if not self.breakpoint_manager:
            return
        for filepath, bps in self.breakpoint_manager.get_all().items():
            for line, bp in list(bps.items()):
                if bp.enabled:
                    err = self.set_break(filepath, line)
                    if err:
                        logger.debug("breakpoint not set: %s", err)

    def _wait_for_command(self, frame):
        """Wait for a command from the UI."""
        while True:
            try:
                cmd = self._command_queue.get(timeout=0.1)

                if cmd in ('continue', 'step', 'next', 'return'):
                    # Pick up breakpoints toggled while paused; must happen
                    # before set_continue decides whether to drop tracing.
                    self._sync_breakpoints()

                if cmd == 'continue':
                    self.set_continue()
                    return
                elif cmd == 'step':
                    self.set_step()
                    return
                elif cmd == 'next':
                    self.set_next(frame)
                    return
                elif cmd == 'return':
                    self.set_return(frame)
                    return
                elif cmd == 'stop':
                    self._stop_requested = True
                    raise bdb.BdbQuit()

            except queue.Empty:
                if self._stop_requested:
                    raise bdb.BdbQuit() from None

    # Public API

    def start(self, code: str, filename: str = "<string>",
              globals_dict: Optional[dict] = None) -> None:
        """Start debugging code.

        Args:
            code: Python code to debug
            filename: Filename for error messages
            globals_dict: Optional globals dictionary
        """
        if self._thread and self._thread.is_alive():
            self.stop()
        self._stop_requested = False
        # Drop commands queued for a previous session (e.g. a 'stop' sent
        # while idle) so they cannot abort or steer this one.
        while True:
            try:
                self._command_queue.get_nowait()
            except queue.Empty:
                break
        self.reset()
        self._running = True

        if globals_dict is None:
            globals_dict = {
                '__name__': '__main__',
                '__file__': filename,
                '__builtins__': __builtins__,
            }

        def run_thread():
            try:
                self._sync_breakpoints()

                # Compile and run
                compiled = compile(code, filename, 'exec')
                self.run(compiled, globals_dict)
                if self._stop_requested:
                    # bdb.run() swallows BdbQuit, so report the stop here.
                    self._send_event(DebugEvent(type='stopped'))

            except (bdb.BdbQuit, _DebuggerKill):
                self._send_event(DebugEvent(type='stopped'))
            except SystemExit:
                pass  # script called sys.exit(): a normal finish
            except Exception as e:
                self._send_event(DebugEvent(
                    type='exception',
                    exception=f"{type(e).__name__}: {e}",
                ))
            finally:
                self._running = False
                self._current_frame = None
                self._send_event(DebugEvent(type='finished'))

        self._thread = threading.Thread(target=run_thread, daemon=True)
        self._thread.start()

    def start_file(self, filepath: str) -> None:
        """Start debugging a file.

        Args:
            filepath: Path to Python file
        """
        with open(filepath, 'r', encoding='utf-8') as f:
            code = f.read()

        # Set up proper globals for file execution
        globals_dict = {
            '__name__': '__main__',
            '__file__': os.path.abspath(filepath),
            '__builtins__': __builtins__,
        }

        # Add file directory to sys.path
        file_dir = os.path.dirname(os.path.abspath(filepath))
        if file_dir not in sys.path:
            sys.path.insert(0, file_dir)

        self.start(code, os.path.abspath(filepath), globals_dict)

    def stop(self) -> None:
        """Stop debugging."""
        self._stop_requested = True
        self._command_queue.put('stop')

        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=0.5)
            if thread.is_alive():
                # Runaway code (no breakpoint, so no trace callbacks): abort it
                # by injecting an exception into the debuggee thread.
                ctypes.pythonapi.PyThreadState_SetAsyncExc(
                    ctypes.c_ulong(thread.ident), ctypes.py_object(_DebuggerKill))
                thread.join(timeout=0.5)

        self._running = thread is not None and thread.is_alive()

    def step(self) -> None:
        """Step to next line (into functions)."""
        self._command_queue.put('step')

    def step_over(self) -> None:
        """Step to next line (over functions)."""
        self._command_queue.put('next')

    def step_out(self) -> None:
        """Step out of current function."""
        self._command_queue.put('return')

    def continue_execution(self) -> None:
        """Continue execution until next breakpoint."""
        self._command_queue.put('continue')

    @property
    def is_running(self) -> bool:
        """Check if debugger is running."""
        return self._running

    def get_locals(self) -> Dict[str, Any]:
        """Get local variables from current frame."""
        if self._current_frame:
            return dict(self._current_frame.f_locals)
        return {}

    def get_globals(self) -> Dict[str, Any]:
        """Get global variables from current frame."""
        if self._current_frame:
            return {k: v for k, v in self._current_frame.f_globals.items()
                   if not k.startswith('__')}
        return {}

    def evaluate(self, expression: str) -> Any:
        """Evaluate an expression in the current frame context.

        Args:
            expression: Python expression to evaluate

        Returns:
            Result of evaluation
        """
        if not self._current_frame:
            raise RuntimeError("No active frame")

        return eval(expression, self._current_frame.f_globals,
                   self._current_frame.f_locals)

    def execute(self, statement: str) -> None:
        """Execute a statement in the current frame context.

        Args:
            statement: Python statement to execute
        """
        if not self._current_frame:
            raise RuntimeError("No active frame")

        exec(statement, self._current_frame.f_globals,
             self._current_frame.f_locals)

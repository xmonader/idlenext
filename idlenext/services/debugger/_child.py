"""Debuggee process: runs a script under bdb and talks JSON lines to the IDE.

Launched as ``python -u _child.py <cmd_fd> <evt_fd>`` by IdleNextDebugger.
Standard library only; deliberately does not import idlenext. The debuggee's
own stdout/stderr are ordinary pipes handled by the parent; stdin is a pipe the parent feeds (send_input).

Parent -> child (cmd_fd), one JSON object per line:
  {"cmd": "init", "path": str, "code": str|null, "filename": str, "breakpoints": BPS,
   "stop_on_entry": bool}
  {"cmd": "breakpoints", "breakpoints": BPS}     any time, running or paused
  {"cmd": "pause"}                               any time; stops at the next Python line
  {"cmd": "continue"|"step"|"next"|"return"}     only while paused
  {"cmd": "eval"|"exec", "id": int, "expr": str, "frame": int|null}   only while paused
BPS = {filepath: [{"line": int, "condition": str|null, "ignore": int}]}
"frame" indexes the stack of the last pause event (outermost first).

Child -> parent (evt_fd):
  {"type": "line"|"exception"|"finished", ...}  (see _Debuggee)
  {"type": "result", "id": int, "ok": bool, "value": str}

Threading model. A reader thread consumes commands for the whole life of the
process, so breakpoint changes and pause requests reach a running program.
Tracing is never switched off (bdb's set_continue would do that when no
breakpoints exist), and threading.settrace puts every thread started by the
script under the same tracer. Only one thread talks to the IDE at a time: a
global lock is held for the whole time a thread is paused. A thread that wants
to stop meanwhile (breakpoint, pause request, uncaught exception) blocks on
that lock until the user resumes the first one, then stops in its turn. Threads
that do not stop keep running. Stepping commands belong to the thread that was
paused: other threads never stop because of a step. A pause request stops
whichever thread reaches a Python line first, and one request stops one thread.
Code that holds a lock the paused thread's expressions need can make an eval
time out in the IDE; Stop always works because it kills the process.
"""

import bdb
import json
import os
import queue
import reprlib
import site
import sys
import sysconfig
import threading
import time
import tokenize
import traceback

MAX_VARS = 500

_repr = reprlib.Repr()
_repr.maxstring = _repr.maxother = 200
_repr.maxlist = _repr.maxtuple = _repr.maxset = _repr.maxdict = 20
_repr.maxlevel = 3

_THIS = os.path.abspath(__file__)
_BDB = os.path.abspath(bdb.__file__)

_cmd_in = None
_evt_out = None
_evt_lock = threading.Lock()

# Computed before main() puts the script's folder first on sys.path, so a
# user's own site.py or sysconfig.py can never be imported in its place. Every
# module the child needs is imported at the top of this file for the same reason.
_LIBRARY_ROOTS = ()

_RESUME = ("continue", "step", "next", "return")


def _safe_repr(value):
    try:
        text = _repr.repr(value)
    except BaseException as e:  # user __repr__ may raise anything
        text = "<repr failed: %s>" % type(e).__name__
    return text.encode("utf-8", "replace").decode("utf-8")


def _send(msg):
    data = json.dumps(msg) + "\n"
    with _evt_lock:
        _evt_out.write(data)
        _evt_out.flush()


def _read_cmd():
    line = _cmd_in.readline()
    if not line:
        os._exit(0)  # parent went away
    return json.loads(line)


def _vars(mapping, skip_callable, skip_dunder):
    out = {}
    for name, value in list(mapping.items()):
        if len(out) >= MAX_VARS:
            break
        if not isinstance(name, str):
            continue
        if skip_dunder and name.startswith("__"):
            continue
        if skip_callable and callable(value):
            continue
        out[name] = [_safe_repr(value), type(value).__name__]
    return out


def _library_roots():
    """Directories holding the standard library and installed packages."""
    found = set()
    for key in ("stdlib", "platstdlib", "purelib", "platlib"):
        path = sysconfig.get_paths().get(key)
        if path:
            found.add(path)
    found.add(os.path.dirname(os.__file__))
    try:
        found.update(site.getsitepackages())
    except AttributeError:  # some embedded/virtualenv builds lack it
        pass
    user = site.getusersitepackages()
    if isinstance(user, str):
        found.add(user)
    roots = set()
    for path in found:
        roots.add(os.path.abspath(path) + os.sep)
        roots.add(os.path.realpath(path) + os.sep)
    return tuple(sorted(roots))


class _Debuggee(bdb.Bdb):
    def __init__(self):
        super().__init__()
        # (abspath, line) -> {"cond": str|None, "ignore": int}. Replaced as a
        # whole by the reader thread, never mutated in place.
        self.bps = {}
        self._bp_files = frozenset()
        self._pause_lock = threading.Lock()
        self._pause_req = False
        self._step_thread = None  # ident of the thread a step/next/return belongs to
        self._resume_q = queue.Queue()
        self._paused_frames = None  # frames of the current pause, outermost first
        self._internal = set()  # idents of our own threads; never traced
        self._roots = _LIBRARY_ROOTS
        self._path_cache = {}
        self._lib_cache = {}

    # -- file classification -----------------------------------------
    def _abs(self, filename):
        path = self._path_cache.get(filename)
        if path is None:
            path = filename if filename.startswith("<") else os.path.abspath(filename)
            self._path_cache[filename] = path
        return path

    def _is_library(self, filename):
        """True for the stdlib, site-packages, frozen modules and our own code."""
        lib = self._lib_cache.get(filename)
        if lib is None:
            path = self._abs(filename)
            lib = (filename.startswith("<frozen") or path in (_THIS, _BDB)
                   or path.startswith(self._roots))
            self._lib_cache[filename] = lib
        return lib

    # -- breakpoints -------------------------------------------------
    def set_breakpoints(self, spec):
        """Replace the breakpoints; safe to call while the program runs."""
        new = {}
        for path, items in spec.items():
            ap = os.path.abspath(path)
            for it in items:
                key = (ap, int(it["line"]))
                old = self.bps.get(key)
                ignore = old["ignore"] if old else int(it.get("ignore") or 0)
                new[key] = {"cond": it.get("condition"), "ignore": ignore}
        self._bp_files = frozenset(path for path, _ in new)
        self.bps = new
        self._arm_frames()

    def break_here(self, frame):
        return (self._abs(frame.f_code.co_filename), frame.f_lineno) in self.bps

    def break_anywhere(self, frame):
        return self._abs(frame.f_code.co_filename) in self._bp_files

    def _breakpoint_hit(self, frame):
        """Returns (stop, condition_error)."""
        bp = self.bps.get((self._abs(frame.f_code.co_filename), frame.f_lineno))
        if bp is None:
            return False, None
        if bp["ignore"] > 0:
            bp["ignore"] -= 1
            return False, None
        if bp["cond"]:
            try:
                if not eval(bp["cond"], frame.f_globals, frame.f_locals):
                    return False, None
            except Exception as e:
                # A broken condition stops so the user notices, with the reason.
                return True, "%s: %s" % (type(e).__name__, e)
        return True, None

    def _arm_frames(self):
        """Make frames that are already running report line events.

        A frame entered while no breakpoint or stop request concerned it has
        no local trace function; without this a breakpoint added later, or a
        pause request, would not see it until the next call.
        """
        for ident, frame in sys._current_frames().items():
            if ident in self._internal:
                continue
            while frame is not None:
                if frame.f_trace is None and not self._is_library(frame.f_code.co_filename):
                    frame.f_trace = self.trace_dispatch
                frame = frame.f_back

    def request_pause(self):
        if self._paused_frames is None:
            self._pause_req = True
            self._arm_frames()

    # -- stopping rules ----------------------------------------------
    def _command_stop(self, frame):
        """Does the active step/next/return stop at this frame (this thread only)?"""
        return (threading.get_ident() == self._step_thread
                and not self._is_library(frame.f_code.co_filename)
                and bdb.Bdb.stop_here(self, frame))

    def stop_here(self, frame):
        if self._is_library(frame.f_code.co_filename):
            return False  # stepping stays in user code; breakpoints use break_here
        return self._pause_req or self._command_stop(frame)

    def global_trace(self, frame, event, arg):
        """Trace function installed with sys.settrace; the interpreter calls it per new frame.

        While nothing needs line events (no stepping, no pause request, no
        breakpoint in this frame's file) the frame is left untraced, so a
        program running free costs one cheap call per function call instead of
        one Python callback per line. Frames that are already running get their
        local trace from _arm_frames when that changes.
        """
        if (self._pause_req or self._step_thread is not None
                or (self._bp_files and self._abs(frame.f_code.co_filename) in self._bp_files)):
            return self.trace_dispatch(frame, event, arg)
        return None

    def set_continue(self):
        # bdb's version removes the trace function when there are no
        # breakpoints, which makes later breakpoints and pause requests useless.
        self._step_thread = None

    # -- stack -------------------------------------------------------
    def _entries(self, frame):
        """(frame, lineno) pairs from the outermost frame down to ``frame``."""
        out = []
        while frame:
            out.append((frame, frame.f_lineno))
            frame = frame.f_back
        out.reverse()
        return out

    def _visible(self, entries):
        """Drop frames of this module and bdb: they are not the user's code."""
        keep = []
        for frame, lineno in entries:
            fn = frame.f_code.co_filename
            if fn.startswith("<") or self._abs(fn) not in (_THIS, _BDB):
                keep.append((frame, lineno))
        return keep

    @staticmethod
    def _describe(entries):
        return [{
            "filename": frame.f_code.co_filename,
            "lineno": lineno,
            "function": frame.f_code.co_name,
            "locals": _vars(frame.f_locals, False, False),
            "globals": _vars(frame.f_globals, True, True),
        } for frame, lineno in entries]

    # -- pausing -----------------------------------------------------
    def _pause(self, entries, kind, apply, still_wanted=None, **extra):
        """Report a stop and wait for the user's command. Returns False if skipped.

        ``apply(cmd)`` runs with the pause lock still held, so the next thread
        to pause cannot see (or overwrite) half-applied stepping state.
        """
        entries = self._visible(entries)
        if not entries:
            return False
        with self._pause_lock:
            if still_wanted is not None and not still_wanted():
                return False  # another thread already satisfied the request
            self._pause_req = False
            while True:  # commands sent for an earlier pause are stale
                try:
                    self._resume_q.get_nowait()
                except queue.Empty:
                    break
            self._paused_frames = [f for f, _ in entries]
            self._arm_frames()  # so step out/over can stop in callers that were never traced
            try:
                top, lineno = entries[-1]
                msg = {"type": kind, "filename": top.f_code.co_filename,
                       "lineno": lineno, "function": top.f_code.co_name,
                       "stack": self._describe(entries)}
                msg.update(extra)
                _send(msg)
                apply(self._wait_for_command())
            finally:
                self._paused_frames = None
        return True

    def _wait_for_command(self):
        while True:
            c = self._resume_q.get()
            if c.get("cmd") in ("eval", "exec"):
                self._evaluate(c)
            else:
                return c

    def _evaluate(self, c):
        frames = self._paused_frames
        idx = c.get("frame")
        frame = frames[idx] if isinstance(idx, int) and 0 <= idx < len(frames) else frames[-1]
        try:
            if c["cmd"] == "eval":
                value = _safe_repr(eval(c["expr"], frame.f_globals, frame.f_locals))
            else:
                exec(c["expr"], frame.f_globals, frame.f_locals)
                value = ""
            _send({"type": "result", "id": c["id"], "ok": True, "value": value})
        except BaseException as e:
            _send({"type": "result", "id": c["id"], "ok": False,
                   "value": "%s: %s" % (type(e).__name__, e)})

    def _apply_resume(self, frame, c):
        cmd = c.get("cmd")
        ident = threading.get_ident()
        if cmd == "step":
            self._step_thread = ident
            self.set_step()
        elif cmd == "next":
            self._step_thread = ident
            self.set_next(frame)
        elif cmd == "return":
            self._step_thread = ident
            caller = frame.f_back
            if caller is not None and not self._is_library(caller.f_code.co_filename):
                self.set_return(frame)
            else:
                self.set_step()  # caller is library code: stop at the next user line
        else:
            self._step_thread = None

    # -- bdb hooks ---------------------------------------------------
    def user_line(self, frame):
        def apply(c):
            self._apply_resume(frame, c)

        entries = self._entries(frame)
        if self._command_stop(frame):
            self._pause(entries, "line", apply, breakpoint=False)
            return
        hit, error = self._breakpoint_hit(frame)
        if hit:
            self._pause(entries, "line", apply, breakpoint=True,
                        condition_error=error)
        elif self._pause_req:
            self._pause(entries, "line", apply, breakpoint=False,
                        still_wanted=lambda: self._pause_req)

    def user_exception(self, frame, exc_info):
        pass  # only exceptions nobody handles stop (see pause_uncaught)

    def pause_uncaught(self, etype, value, tb):
        """Stop on an exception that ended a thread or the program.

        The frames of the traceback are alive, so the stack and variables at
        the raising point are available. Resuming just lets the exit proceed.
        """
        entries = []
        while tb is not None:
            entries.append((tb.tb_frame, tb.tb_lineno))
            tb = tb.tb_next
        return self._pause(entries, "exception", lambda c: None,
                           exception="%s: %s" % (etype.__name__, value),
                           post_mortem=True)

    def thread_excepthook(self, args):
        # The thread is over: without this, an expression evaluated here could
        # hit a breakpoint and wait for the pause lock this thread holds.
        sys.settrace(None)
        if args.exc_type is not SystemExit and args.exc_traceback is not None:
            try:
                self.pause_uncaught(args.exc_type, args.exc_value, args.exc_traceback)
            except Exception:
                traceback.print_exc()
        threading.__excepthook__(args)

    def run_script(self, compiled, globs, stop_on_entry):
        self.reset()
        self.botframe = sys._getframe()  # bdb's "first call" logic is not needed
        self._step_thread = threading.get_ident() if stop_on_entry else None
        sys.settrace(self.global_trace)
        try:
            exec(compiled, globs)
        finally:
            sys.settrace(None)


def _command_reader(dbg):
    """Runs for the life of the process, so commands arrive while it runs."""
    while True:
        c = _read_cmd()
        cmd = c.get("cmd")
        if cmd == "breakpoints":
            dbg.set_breakpoints(c["breakpoints"])
        elif cmd == "pause":
            dbg.request_pause()
        elif cmd in _RESUME or cmd in ("eval", "exec"):
            if dbg._paused_frames is not None:
                dbg._resume_q.put(c)
            elif cmd in ("eval", "exec"):
                _send({"type": "result", "id": c["id"], "ok": False,
                       "value": "the program is not paused"})


def _watch_parent():
    ppid = os.getppid()

    def loop():
        while True:
            time.sleep(1.0)
            if os.getppid() != ppid:
                os._exit(1)

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return t


def _exit_status(code):
    """Exit status for SystemExit.code, printing a message like Python does."""
    if code is None:
        return 0
    if isinstance(code, int):
        return code
    try:
        sys.stderr.write("%s\n" % (code,))
        sys.stderr.flush()
    except Exception:
        pass
    return 1


def _user_tb(tb):
    """Traceback without the leading frames of this module and bdb."""
    while tb is not None:
        fn = os.path.abspath(tb.tb_frame.f_code.co_filename)
        if fn not in (_THIS, _BDB):
            break
        tb = tb.tb_next
    return tb


def _wait_for_threads():
    """Like the interpreter at exit: let non-daemon threads finish."""
    me = threading.current_thread()
    while True:
        alive = [t for t in threading.enumerate()
                 if t is not me and not t.daemon and t.is_alive()]
        if not alive:
            return
        alive[0].join()


def main():
    global _cmd_in, _evt_out, _LIBRARY_ROOTS
    _LIBRARY_ROOTS = _library_roots()
    _cmd_in = os.fdopen(int(sys.argv[1]), "r", encoding="utf-8")
    _evt_out = os.fdopen(int(sys.argv[2]), "w", encoding="utf-8")
    watcher = _watch_parent()

    init = _read_cmd()
    path = os.path.abspath(init["path"]) if init.get("path") else None
    filename = path or init.get("filename") or "<string>"
    # Mimic `python script.py`: script dir first on sys.path, own dir removed.
    sys.path[0] = os.path.dirname(path) if path else os.getcwd()
    sys.argv = [filename]

    dbg = _Debuggee()
    reader = threading.Thread(target=_command_reader, args=(dbg,), daemon=True)
    reader.start()
    dbg._internal.update((watcher.ident, reader.ident))
    # Started after our own threads, so only the script's threads are traced.
    threading.settrace(dbg.global_trace)
    threading.excepthook = dbg.thread_excepthook

    status = 0
    try:
        code = init.get("code")
        if code is None:
            with tokenize.open(path) as f:  # honours coding cookie / BOM
                code = f.read()
        compiled = compile(code, filename, "exec")
        dbg.set_breakpoints(init.get("breakpoints") or {})
        globs = {"__name__": "__main__", "__file__": filename,
                 "__builtins__": __builtins__}
        dbg.run_script(compiled, globs, bool(init.get("stop_on_entry")))
    except SystemExit as e:
        status = _exit_status(e.code)
    except BaseException as e:
        status = 1
        tb = _user_tb(e.__traceback__)
        if not dbg.pause_uncaught(type(e), e, tb):
            # Nothing of the user's to stop in (e.g. a syntax error).
            _send({"type": "exception", "exception": "%s: %s" % (type(e).__name__, e),
                   "stack": []})
        traceback.print_exception(type(e), e, tb)
    try:
        _wait_for_threads()
    except BaseException:
        pass
    _send({"type": "finished"})
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(status)


if __name__ == "__main__":
    main()

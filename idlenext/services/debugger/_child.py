"""Debuggee process: runs a script under bdb and talks JSON lines to the IDE.

Launched as ``python -u _child.py <cmd_fd> <evt_fd>`` by IdleNextDebugger.
Standard library only; deliberately does not import idlenext. The debuggee's
own stdout/stderr are ordinary pipes handled by the parent; stdin is a pipe the parent feeds (send_input).

Parent -> child (cmd_fd), one JSON object per line:
  {"cmd": "init", "path": str, "code": str|null, "filename": str, "breakpoints": BPS,
   "stop_on_entry": bool}
  {"cmd": "breakpoints", "breakpoints": BPS}
  {"cmd": "continue"|"step"|"next"|"return"}
  {"cmd": "eval"|"exec", "id": int, "expr": str}
BPS = {filepath: [{"line": int, "condition": str|null, "ignore": int}]}

Child -> parent (evt_fd):
  {"type": "line"|"exception"|"finished", ...}  (see _Debuggee)
  {"type": "result", "id": int, "ok": bool, "value": str}
"""

import bdb
import json
import os
import reprlib
import sys
import threading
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


class _Debuggee(bdb.Bdb):
    def __init__(self):
        super().__init__()
        # (abspath, line) -> {"cond": str|None, "ignore": int}
        self.bps = {}
        self._frame = None
        self.skip_entry = False  # run to the first breakpoint instead of pausing on line 1

    # -- breakpoints -------------------------------------------------
    def set_breakpoints(self, spec):
        new = {}
        for path, items in spec.items():
            ap = os.path.abspath(path)
            for it in items:
                key = (ap, int(it["line"]))
                old = self.bps.get(key)
                ignore = old["ignore"] if old else int(it.get("ignore") or 0)
                new[key] = {"cond": it.get("condition"), "ignore": ignore}
        self.bps = new
        self.clear_all_breaks()
        for (path, line) in new:
            self.set_break(path, line)  # bdb returns an error str for bad lines

    def _breakpoint_hit(self, frame):
        key = (os.path.abspath(frame.f_code.co_filename), frame.f_lineno)
        bp = self.bps.get(key)
        if bp is None:
            return False
        if bp["ignore"] > 0:
            bp["ignore"] -= 1
            return False
        if bp["cond"]:
            try:
                if not eval(bp["cond"], frame.f_globals, frame.f_locals):
                    return False
            except Exception:
                pass  # bad condition: stop so the user notices
        return True

    # -- stack -------------------------------------------------------
    def _stack(self, frame):
        frames = []
        while frame:
            fn = frame.f_code.co_filename
            if fn.startswith("<") or os.path.abspath(fn) not in (_THIS, _BDB):
                frames.append({
                    "filename": fn,
                    "lineno": frame.f_lineno,
                    "function": frame.f_code.co_name,
                    "locals": _vars(frame.f_locals, False, False),
                    "globals": _vars(frame.f_globals, True, True),
                })
            frame = frame.f_back
        frames.reverse()
        return frames

    def _stopped(self, frame, kind, **extra):
        self._frame = frame
        msg = {"type": kind, "filename": frame.f_code.co_filename,
               "lineno": frame.f_lineno, "function": frame.f_code.co_name,
               "stack": self._stack(frame)}
        msg.update(extra)
        _send(msg)
        try:
            self._command_loop(frame)
        finally:
            self._frame = None

    # -- bdb hooks ---------------------------------------------------
    def user_line(self, frame):
        if self.skip_entry:
            self.skip_entry = False
            hit = self._breakpoint_hit(frame)
            if not hit:
                self.set_continue()
                return
            self._stopped(frame, "line", breakpoint=True)
            return
        stepping = self.stop_here(frame)
        hit = (not stepping) and self._breakpoint_hit(frame)
        if stepping or hit:
            self._stopped(frame, "line", breakpoint=hit)

    def user_exception(self, frame, exc_info):
        et, ev, _ = exc_info
        self._stopped(frame, "exception", exception="%s: %s" % (et.__name__, ev))

    # -- command loop ------------------------------------------------
    def _command_loop(self, frame):
        while True:
            c = _read_cmd()
            cmd = c.get("cmd")
            if cmd == "breakpoints":
                self.set_breakpoints(c["breakpoints"])
            elif cmd == "continue":
                self.set_continue()
                return
            elif cmd == "step":
                self.set_step()
                return
            elif cmd == "next":
                self.set_next(frame)
                return
            elif cmd == "return":
                self.set_return(frame)
                return
            elif cmd in ("eval", "exec"):
                try:
                    if cmd == "eval":
                        value = _safe_repr(eval(c["expr"], frame.f_globals, frame.f_locals))
                    else:
                        exec(c["expr"], frame.f_globals, frame.f_locals)
                        value = ""
                    _send({"type": "result", "id": c["id"], "ok": True, "value": value})
                except BaseException as e:
                    _send({"type": "result", "id": c["id"], "ok": False,
                           "value": "%s: %s" % (type(e).__name__, e)})


def _watch_parent():
    ppid = os.getppid()

    def loop():
        import time
        while True:
            time.sleep(1.0)
            if os.getppid() != ppid:
                os._exit(1)

    threading.Thread(target=loop, daemon=True).start()


def main():
    global _cmd_in, _evt_out
    _cmd_in = os.fdopen(int(sys.argv[1]), "r", encoding="utf-8")
    _evt_out = os.fdopen(int(sys.argv[2]), "w", encoding="utf-8")
    _watch_parent()

    init = _read_cmd()
    path = os.path.abspath(init["path"]) if init.get("path") else None
    filename = path or init.get("filename") or "<string>"
    # Mimic `python script.py`: script dir first on sys.path, own dir removed.
    sys.path[0] = os.path.dirname(path) if path else os.getcwd()
    sys.argv = [filename]

    dbg = _Debuggee()
    try:
        code = init.get("code")
        if code is None:
            with tokenize.open(path) as f:  # honours coding cookie / BOM
                code = f.read()
        compiled = compile(code, filename, "exec")
        dbg.set_breakpoints(init.get("breakpoints") or {})
        dbg.skip_entry = not init.get("stop_on_entry")
        globs = {"__name__": "__main__", "__file__": filename,
                 "__builtins__": __builtins__}
        dbg.run(compiled, globs)
    except SystemExit:
        pass
    except BaseException as e:
        traceback.print_exc()
        _send({"type": "exception", "exception": "%s: %s" % (type(e).__name__, e),
               "stack": []})
    _send({"type": "finished"})
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)


if __name__ == "__main__":
    main()

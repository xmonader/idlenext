"""Python REPL shell widget."""

import codecs
import contextlib
import io
import json
import logging
import os
import queue
import secrets
import signal
import socket
import subprocess
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import tokenize
from tkinter import ttk
from typing import Optional, Callable, List

from idlenext.core import interpreters as ip
from idlenext.services.syntax.themes import Theme
from idlenext.ui import design
from idlenext.ui.editor import STATE_CONTROL, yields_to_app
from idlenext.ui.shell_completion import ShellCompletion, complete_command
from idlenext.ui.shell_squeeze import DEFAULT_THRESHOLD, Squeezer


class OutputRedirector:
    """Redirects stdout/stderr to a callback."""

    def __init__(self, callback: Callable[[str, str], None], stream_type: str):
        """Initialize redirector.

        Args:
            callback: Function to call with (text, stream_type)
            stream_type: 'stdout' or 'stderr'
        """
        self._callback = callback
        self._stream_type = stream_type

    def write(self, text: str) -> None:
        """Write text to the callback."""
        if text:
            self._callback(text, self._stream_type)

    def flush(self) -> None:
        """Flush (no-op for this redirector)."""
        pass




def _string_continuation_rows(lines: List[str]) -> set:
    """1-based rows that begin inside a multi-line token (a triple-quoted string).

    Tokenizing stops quietly at the first tokenizer error, so rows after it
    are treated as ordinary code.
    """
    rows = set()
    try:
        readline = io.StringIO("\n".join(lines) + "\n").readline
        for tok in tokenize.generate_tokens(readline):
            if tok.end[0] > tok.start[0]:
                rows.update(range(tok.start[0] + 1, tok.end[0] + 1))
    except (tokenize.TokenError, SyntaxError):
        pass
    return rows


def _leading_ws(line: str) -> str:
    return line[:len(line) - len(line.lstrip(" \t"))]


def _strip_margin(lines: List[str], rows: set, margin: str, first: int) -> str:
    """Remove ``margin`` from lines[first:], leaving string contents alone."""
    out = list(lines)
    for i in range(first, len(lines)):
        if (i + 1) in rows:
            continue
        line = lines[i]
        out[i] = "" if not line.strip() else (
            line[len(margin):] if line.startswith(margin) else line.lstrip(" \t"))
    return "\n".join(out)


def _common_margin(lines: List[str], rows: set, first: int) -> str:
    margins = [_leading_ws(lines[i]) for i in range(first, len(lines))
               if (i + 1) not in rows and lines[i].strip()]
    return os.path.commonprefix(margins) if margins else ""


def dedent_selection(source: str) -> str:
    """Make a selection from indented code runnable.

    Code that already compiles is returned unchanged. Otherwise the common
    indentation is removed, never touching lines inside multi-line strings.
    If the selection began part-way through its first line, that line is
    stripped and the margin comes from the remaining lines.
    """
    source = source.replace("\r\n", "\n")
    if _compiles(source):
        return source
    lines = source.split("\n")
    rows = _string_continuation_rows(lines)
    whole = _strip_margin(lines, rows, _common_margin(lines, rows, 0), 0)
    if _compiles(whole):
        return whole
    if len(lines) > 1:
        margin = _common_margin(lines, rows, 1)
        head = lines[0].lstrip(" \t")
        shifted = head + "\n" + _strip_margin(lines, rows, margin, 1).split(
            "\n", 1)[1]
        if _compiles(shifted):
            return shifted
    return whole


def _compiles(source: str) -> bool:
    try:
        compile(source, "<selection>", "exec")
        return True
    except (SyntaxError, ValueError, OverflowError, RecursionError, MemoryError):
        return False


# Marker that prefixes every protocol line the REPL worker writes to stdout.
_FRAME = "\x1eIDLENEXT\x1e"

# Maximum number of lines kept in the shell widget (older lines are trimmed).
MAX_LINES = 20000

# Output is pumped to Tk in slices of at most this many seconds so a program
# that prints without end cannot freeze the UI.
_PUMP_BUDGET = 0.02

# ... and of at most this many characters, so one slice never has to insert,
# count and squeeze an unbounded amount of text.
_PUMP_CHARS = 1 << 18

# REPL worker: runs in a separate interpreter so user code can never hang or
# crash the IDE. Commands arrive as one JSON object per line on a private
# loopback connection to the IDE (portable, and independent of stdin, which
# belongs to user code). Output leaves on stdout as framed JSON lines so
# stdout/stderr stay distinguishable.
logger = logging.getLogger(__name__)

_ENV_PORT = "IDLENEXT_CMD_PORT"
_ENV_TOKEN = "IDLENEXT_CMD_TOKEN"

_WORKER_SRC = r"""
import ast, builtins, code, codecs, io, json, os, re, signal, socket, sys, threading, types
_out = sys.stdout
_lock = threading.Lock()
_WORKER_GLOBALS = globals()
_RUNCODE = code.InteractiveConsole.runcode.__code__
_PREFIX = "\x1eIDLENEXT\x1e"

# Ctrl+C reaches user code only while a command is being run. The IDE sends the
# signal after it has seen this worker's "start" frame; a signal at any other
# time (idle, starting up) is dropped instead of killing the worker. Setting
# the handler here also covers a parent that started with SIGINT ignored.
_active = False

def _on_sigint(signum, frame):
    if _active:
        raise KeyboardInterrupt

signal.signal(signal.SIGINT, _on_sigint)

def _emit(kind, payload):
    with _lock:
        _out.write(_PREFIX + json.dumps([kind, payload]) + "\n")
        _out.flush()

class _Stream:
    encoding = "utf-8"
    errors = "replace"
    def __init__(self, kind):
        self._kind = kind
    def write(self, s):
        if s:
            _emit(self._kind, s)
        return len(s)
    def writelines(self, lines):
        for line in lines:
            self.write(line)
    def flush(self):
        pass
    def isatty(self):
        return False
    def fileno(self):
        raise io.UnsupportedOperation("fileno")

sys.stdout = _Stream("stdout")
sys.stderr = _Stream("stderr")

_EOF_PREFIX = "\x1eIDLENEXT-EOF "

class _Stdin:
    # The IDE feeds stdin whole lines. Ctrl+D sends an end-of-file marker that
    # ends one read like a terminal's end of file; the pipe stays open for the
    # next. Each read first tells the IDE its number ("reading" frame) and the
    # IDE's marker names the read it saw, so a marker that arrives after that
    # read ended is dropped instead of ending a later one.
    encoding = "utf-8"
    errors = "replace"
    name = "<stdin>"
    mode = "r"
    newlines = None
    line_buffering = False
    def __init__(self, raw):
        self._raw = raw
        self._reads = 0
        self._buf = ""
        self._bbuf = b""
        self.buffer = _StdinBuffer(self)
    @property
    def closed(self):
        return False
    def close(self):
        pass
    def _next_line(self):
        # One raw line as bytes; b"" is end of file (marker or closed pipe).
        self._reads += 1
        n = self._reads
        _emit("reading", n)
        try:
            while True:
                line = self._raw.readline()
                if line.startswith(_EOF_PREFIX.encode()) and line.endswith(b"\x1e\n"):
                    if line == ("%s%d\x1e\n" % (_EOF_PREFIX, n)).encode():
                        return b""
                    continue
                return line
        finally:
            _emit("reading", None)
    def readline(self, size=-1):
        if not self._buf:
            self._buf = self._next_line().decode("utf-8", "replace")
        if size is None or size < 0:
            size = len(self._buf)
        out, self._buf = self._buf[:size], self._buf[size:]
        return out
    def read(self, size=-1):
        parts, want = [], (None if size is None or size < 0 else size)
        while want is None or want > 0:
            piece = self.readline(-1 if want is None else want)
            if not piece:
                break
            parts.append(piece)
            if want is not None:
                want -= len(piece)
        return "".join(parts)
    def readlines(self, hint=-1):
        return list(self)
    def __iter__(self):
        return self
    def __next__(self):
        line = self.readline()
        if not line:
            raise StopIteration
        return line
    def __enter__(self):
        return self
    def __exit__(self, *exc):
        return False
    def flush(self):
        pass
    def isatty(self):
        return False
    def readable(self):
        return True
    def writable(self):
        return False
    def seekable(self):
        return False
    def fileno(self):
        return self._raw.fileno()

class _StdinBuffer:
    # The binary side (sys.stdin.buffer) reads through the same lines.
    name = "<stdin>"
    mode = "rb"
    def __init__(self, text):
        self._text = text
    @property
    def closed(self):
        return False
    def close(self):
        pass
    def readline(self, size=-1):
        t = self._text
        if not t._bbuf:
            t._bbuf = t._next_line()
        if size is None or size < 0:
            size = len(t._bbuf)
        out, t._bbuf = t._bbuf[:size], t._bbuf[size:]
        return out
    def read(self, size=-1):
        parts, want = [], (None if size is None or size < 0 else size)
        while want is None or want > 0:
            piece = self.readline(-1 if want is None else want)
            if not piece:
                break
            parts.append(piece)
            if want is not None:
                want -= len(piece)
        return b"".join(parts)
    read1 = read
    def readlines(self, hint=-1):
        return list(self)
    def __iter__(self):
        return self
    def __next__(self):
        line = self.readline()
        if not line:
            raise StopIteration
        return line
    def __enter__(self):
        return self
    def __exit__(self, *exc):
        return False
    def flush(self):
        pass
    def isatty(self):
        return False
    def readable(self):
        return True
    def writable(self):
        return False
    def seekable(self):
        return False
    def fileno(self):
        return self._text.fileno()

sys.stdin = _Stdin(sys.stdin.buffer)

def _connect():
    port = int(os.environ.pop("IDLENEXT_CMD_PORT"))
    token = os.environ.pop("IDLENEXT_CMD_TOKEN")
    conn = socket.create_connection(("127.0.0.1", port), timeout=10)
    conn.settimeout(None)
    conn.sendall((token + "\n").encode("ascii"))
    return conn.makefile("r", encoding="utf-8", newline="\n")

_commands = _connect()
sys.argv = [""]
_emit("ready", [sys.version.split()[0], sys.executable])

class _Console(code.InteractiveConsole):
    failed = False
    def showtraceback(self):
        self.failed = True
        # Drop every frame of this worker (runcode, the Ctrl+C handler, ...)
        # so a traceback shows only the user's code. Re-raising puts one more
        # worker frame in front, which the base class strips.
        _, value, tb = sys.exc_info()
        kept = []
        while tb is not None:
            frame = tb.tb_frame
            if (frame.f_globals is not _WORKER_GLOBALS
                    and frame.f_code is not _RUNCODE):
                kept.append(tb)
            tb = tb.tb_next
        chain = None
        for t in reversed(kept):
            chain = types.TracebackType(chain, t.tb_frame, t.tb_lasti, t.tb_lineno)
        try:
            raise value.with_traceback(chain)
        except BaseException:
            super().showtraceback()
    def showsyntaxerror(self, *args, **kwargs):
        self.failed = True
        super().showsyntaxerror(*args, **kwargs)

# User code runs in a real __main__ module, so pickle, dataclasses and
# multiprocessing find its classes where they expect them.
_main = types.ModuleType("__main__")
_main.__builtins__ = builtins
sys.modules["__main__"] = _main
console = _Console(_main.__dict__, filename="<shell>")

_CONTINUATION = ("else", "elif", "except", "finally")

def _starts_statement(line):
    # A new top-level statement starts at column 0 on a code line that is
    # not a clause continuing the block above it.
    if not line or line[0] in " \t#)]}\\":
        return False
    word = line.split(None, 1)[0].rstrip(":(")
    return word not in _CONTINUATION

def _parses(src):
    try:
        return ast.parse(src)
    except (SyntaxError, ValueError, OverflowError):
        return None

def _split_chunks(lines):
    # Greedy split into runnable top-level chunks. Returns (chunks, rest):
    # rest holds the lines from the first chunk that does not parse.
    starts = [i for i, l in enumerate(lines) if _starts_statement(l)]
    if not starts or starts[0] != 0:
        starts.insert(0, 0)
    chunks, begin = [], 0
    for nxt in starts[1:] + [len(lines)]:
        tree = _parses("\n".join(lines[begin:nxt]) + "\n")
        if tree is not None:
            chunks.append(tree)
            begin = nxt
    return chunks, lines[begin:]

def _run_paste(text):
    # Run several statements in order like a REPL, stopping at the first
    # error. An unfinished last block is left in the console buffer.
    lines = text.split("\n")
    chunks, rest = _split_chunks(lines)
    console.failed = False
    for tree in chunks:
        for stmt in tree.body:
            # The console's own compiler, so a `from __future__` import is
            # remembered for later input exactly as when it is typed.
            obj = console.compile.compiler(ast.Interactive(body=[stmt]), "<shell>", "single")
            console.runcode(obj)
            if console.failed:
                return False
    more = False
    for line in rest:
        more = console.push(line)
        if console.failed:
            console.resetbuffer()
            return False
    return more

def _run(cmd):
    kind = cmd.get("cmd")
    if kind == "push":
        line = cmd["line"]
        if "\n" not in line:
            return console.push(line)
        pending = list(console.buffer)
        console.resetbuffer()
        return _run_paste("\n".join(pending + [line]))
    if kind == "exec":
        name = cmd.get("filename", "<selection>")
        try:
            obj = compile(cmd["source"], name, "exec")
        except (SyntaxError, ValueError, OverflowError):
            console.showsyntaxerror(name)
            return False
        console.runcode(obj)
        return False
    if kind == "runfile":
        return _run_file(cmd["path"], cmd.get("argv") or [cmd["path"]])
    return False

def _utf8_name(name):
    # The spelling CPython uses for the two encodings it treats specially.
    short = name[:12].lower().replace("_", "-")
    if short == "utf-8" or short.startswith("utf-8-"):
        return "utf-8"
    if short in ("latin-1", "iso-8859-1", "iso-latin-1") or short.startswith(
            ("latin-1-", "iso-8859-1-", "iso-latin-1-")):
        return "iso-8859-1"
    return name

# The patterns of PEP 263 (tokenize's own are bytes or text by version).
_COOKIE = re.compile(r"^[ \t\f]*#.*?coding[:=][ \t]*([-\w.]+)", re.ASCII)
_NO_CODE = re.compile(r"^[ \t\f]*(?:[#\r\n]|$)", re.ASCII)

def _declared_encoding(lines):
    # PEP 263: a cookie on line 1, or on line 2 after a blank or comment line.
    for line in lines[:2]:
        text = line.decode("latin-1")
        found = _COOKIE.match(text)
        if found:
            return _utf8_name(found.group(1))
        if not _NO_CODE.match(text):
            break
    return None

def _read_source(path):
    # The file's text, decoded by the rules of `python path`: a PEP 263 cookie
    # or else UTF-8. Raises the SyntaxError python would print.
    with open(path, "rb") as f:
        raw = f.read()
    bom = raw.startswith(codecs.BOM_UTF8)
    if bom:
        raw = raw[len(codecs.BOM_UTF8):]
    lines = raw.splitlines(True)
    cookie = _declared_encoding(lines)
    if bom and cookie not in (None, "utf-8"):
        raise SyntaxError("encoding problem: %s with BOM" % cookie,
                          (path, 1, 0, lines[0].decode("latin-1")))
    encoding = cookie or "utf-8"
    try:
        source = raw.decode(encoding)
    except UnicodeDecodeError as e:
        begin = max(raw.rfind(b"\n", 0, e.start), raw.rfind(b"\r", 0, e.start)) + 1
        number = len(raw[:e.start + 1].splitlines())
        text = lines[number - 1].decode("utf-8", "replace")
        column = len(raw[begin:e.start].decode("utf-8", "replace")) + 1
        if cookie is None and not bom:
            message = ("Non-UTF-8 code starting with '\\x%02x' in file %s on line %d, "
                       "but no encoding declared; see https://peps.python.org/pep-0263/ "
                       "for details" % (raw[e.start], path, number))
        elif encoding == "utf-8":
            message = "(unicode error) %s" % (UnicodeDecodeError(
                e.encoding, raw[begin:], e.start - begin, e.end - begin, e.reason),)
            column = 0
        else:
            raise SyntaxError("encoding problem: %s" % cookie) from None
        # An end offset one further keeps the caret one character wide.
        raise SyntaxError(message, (path, number, column, text,
                                    number, column + 1)) from None
    except (LookupError, UnicodeError):
        raise SyntaxError("encoding problem: %s" % cookie) from None
    return source.replace("\r\n", "\n").replace("\r", "\n")

def _run_file(path, argv):
    # Like `python path` inside this process: argv, working directory and
    # sys.path as the script expects, then run it in the __main__ namespace
    # so its variables stay at the prompt. The console's runcode strips this
    # module's frames from a traceback.
    folder = os.path.dirname(path)
    try:
        source = _read_source(path)
        os.chdir(folder)
    except OSError as e:
        _emit("stderr", "Cannot run %s: %s\n" % (path, e))
        return False
    except SyntaxError:
        console.showsyntaxerror()
        return False
    try:
        obj = compile(source, path, "exec")
    except (SyntaxError, ValueError, OverflowError):
        console.showsyntaxerror(path)
        return False
    sys.argv = list(argv)
    if folder in sys.path:
        sys.path.remove(folder)
    sys.path.insert(0, folder)
    console.locals["__file__"] = path
    try:
        console.runcode(obj)
    except SystemExit as e:
        code = e.code
        if code is not None and not isinstance(code, int):
            _emit("stderr", "%s\n" % (code,))
            code = 1
        _emit("stderr", "[Script exited with code %d]\n" % (code or 0))
    return False

def _execute(cmd):
    # Runs one command; never raises, so a late Ctrl+C cannot skip "done".
    global _active
    _active = True
    try:
        try:
            _emit("start", None)
            return bool(_run(cmd))
        except SystemExit:
            console.resetbuffer()
            _emit("stderr", "SystemExit raised. Shell continues.\n")
        except KeyboardInterrupt:
            console.resetbuffer()
            _emit("stderr", "KeyboardInterrupt\n")
    except KeyboardInterrupt:
        console.resetbuffer()
    return False

# Names for the IDE's completion popup, gathered without running user code:
# no eval, no __dir__, no __getattr__, no property getters.
def _namespace_of(obj):
    kind = type(obj)
    if issubclass(kind, types.ModuleType):
        return dict(types.ModuleType.__dict__["__dict__"].__get__(obj))
    is_class = issubclass(kind, type)
    mro = type.__dict__["__mro__"].__get__(obj if is_class else kind)
    found = {}
    for cls in reversed(mro):
        found.update(type.__dict__["__dict__"].__get__(cls))
    if not is_class:
        holder = found.get("__dict__")
        if type(holder) is types.GetSetDescriptorType:
            found.update(holder.__get__(obj))
    return found

def _attribute(obj, name):
    value = _namespace_of(obj)[name]
    if issubclass(type(obj), types.ModuleType):
        return value
    kind = type(value)
    if kind in (types.MemberDescriptorType, types.GetSetDescriptorType):
        return value.__get__(obj)  # a slot or a C field: no Python code
    if kind is types.FunctionType:
        return value
    if any("__get__" in type.__dict__["__dict__"].__get__(c)
           for c in type.__dict__["__mro__"].__get__(kind)):
        raise LookupError(name)  # a property and the like would have to run
    return value

_FUNCTIONS = (types.FunctionType, types.BuiltinFunctionType, types.MethodType,
              types.MethodDescriptorType, types.WrapperDescriptorType,
              types.ClassMethodDescriptorType, staticmethod, classmethod)

def _kind_of(value):
    kind = type(value)
    if issubclass(kind, types.ModuleType):
        return "module"
    if issubclass(kind, type):
        return "class"
    if issubclass(kind, _FUNCTIONS):
        return "function"
    return "property" if issubclass(kind, property) else "instance"

def _names(base):
    # [[name, kind]] under the dotted name "base" ("" for global names), or
    # None when it cannot be looked up safely.
    try:
        if not base:
            import keyword
            found = {k: "keyword" for k in keyword.kwlist}
            for space in (builtins.__dict__, _main.__dict__):
                found.update((n, _kind_of(v)) for n, v in list(space.items())
                             if type(n) is str)
        else:
            parts = base.split(".")
            space = _main.__dict__ if parts[0] in _main.__dict__ else builtins.__dict__
            obj = space[parts[0]]
            for name in parts[1:]:
                obj = _attribute(obj, name)
            found = {n: _kind_of(v) for n, v in _namespace_of(obj).items()
                     if type(n) is str}
        return sorted(found.items(), key=lambda item: item[0].lower())
    except BaseException:
        return None

while True:
    try:
        line = _commands.readline()
        if not line:
            break
        cmd = json.loads(line)
        if not isinstance(cmd, dict):
            continue
    except (KeyboardInterrupt, ValueError):
        continue
    if cmd.get("cmd") == "resetbuffer":
        console.resetbuffer()
        continue
    if cmd.get("cmd") == "complete":
        _emit("completions", [cmd.get("id"), _names(cmd.get("base", ""))])
        continue
    more = _execute(cmd)
    while True:
        try:
            _active = False
            _emit("done", more)
            break
        except KeyboardInterrupt:
            continue
"""


_EOF_MARK = "\x1eIDLENEXT-EOF %d\x1e\n"


def _child_env(extra: Optional[dict] = None,
               interp: Optional[ip.Interpreter] = None) -> dict:
    """Environment for a child; a venv interpreter behaves as activated."""
    env = ip.child_env(interp) if interp is not None else dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env.update(extra or {})
    return env


class _Proc:
    """A child interpreter plus reader threads feeding a bounded queue.

    Queue items are ``(kind, payload)`` with kind in stdout/stderr/done/exit.
    Reader threads never touch Tk; the owner drains ``q`` from the Tk thread.
    """

    def __init__(self, argv: List[str], cwd: Optional[str],
                 command_channel: bool = False,
                 interp: Optional[ip.Interpreter] = None):
        self.q: "queue.Queue" = queue.Queue(maxsize=2000)
        self.dead = threading.Event()
        self._cmd_lock = threading.Lock()
        self._cmd_sock: Optional[socket.socket] = None
        self._cmd_pending: List[bytes] = []
        self._cmd_failed = False
        listener = None
        extra = None
        if command_channel:
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            token = secrets.token_hex(16)
            extra = {_ENV_PORT: str(listener.getsockname()[1]),
                     _ENV_TOKEN: token}
        try:
            self.popen = subprocess.Popen(
                argv, cwd=cwd, env=_child_env(extra, interp),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=(os.name == "posix"),
            )
        except OSError:
            if listener is not None:
                listener.close()
            raise
        if listener is not None:
            threading.Thread(target=self._accept_commands,
                             args=(listener, token), daemon=True).start()
        self._readers = [
            threading.Thread(target=self._read_frames, daemon=True),
            threading.Thread(target=self._read_raw,
                             args=(self.popen.stderr, "stderr"), daemon=True),
        ]
        for t in self._readers:
            t.start()
        self._watcher = threading.Thread(target=self._watch, daemon=True)
        self._watcher.start()

    def _accept_commands(self, listener: socket.socket, token: str) -> None:
        """Wait for the worker to connect and prove it knows the token.

        Commands sent before that are held and flushed once connected.
        """
        conn = None
        try:
            listener.settimeout(0.1)
            deadline = time.monotonic() + 15
            while conn is None and not self.dead.is_set():
                if self.popen.poll() is not None or time.monotonic() > deadline:
                    return
                try:
                    cand, _ = listener.accept()
                except socket.timeout:
                    continue
                cand.settimeout(5)
                try:
                    proof = cand.makefile("rb").readline(128)
                except (OSError, ValueError):
                    proof = b""
                if secrets.compare_digest(proof.strip(), token.encode("ascii")):
                    cand.settimeout(None)
                    conn = cand
                else:
                    cand.close()
        except OSError:
            return
        finally:
            listener.close()
        if conn is None:
            return
        with self._cmd_lock:
            if self.dead.is_set():
                conn.close()
                return
            self._cmd_sock = conn
            try:
                for data in self._cmd_pending:
                    conn.sendall(data)
            except OSError:
                self._cmd_failed = True
            self._cmd_pending.clear()

    def send_command(self, text: str) -> bool:
        """Send a protocol line on the private command channel.

        False if the channel is gone. Never touches the child's stdin.
        """
        data = text.encode("utf-8")
        with self._cmd_lock:
            if self._cmd_failed:
                return False
            if self._cmd_sock is None:
                self._cmd_pending.append(data)
                return True
            try:
                self._cmd_sock.sendall(data)
                return True
            except OSError:
                self._cmd_failed = True
                return False

    def _close_commands(self) -> None:
        with self._cmd_lock:
            sock, self._cmd_sock = self._cmd_sock, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def _put(self, item) -> None:
        # Bounded queue gives back-pressure; bail out once the proc is killed.
        while not self.dead.is_set():
            try:
                self.q.put(item, timeout=0.2)
                return
            except queue.Full:
                continue

    def _read_raw(self, stream, kind: str) -> None:
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        try:
            while not self.dead.is_set():
                data = stream.read1(65536)
                if not data:
                    break
                text = decoder.decode(data)
                if text:
                    self._put((kind, text))
            tail = decoder.decode(b"", final=True)
            if tail:
                self._put((kind, tail))
        except (OSError, ValueError):
            pass

    def _read_frames(self) -> None:
        try:
            for raw in iter(self.popen.stdout.readline, b""):
                if self.dead.is_set():
                    break
                line = raw.decode("utf-8", errors="replace")
                if line.startswith(_FRAME):
                    try:
                        kind, payload = json.loads(line[len(_FRAME):])
                    except (ValueError, TypeError):
                        self._put(("stdout", line))
                        continue
                    self._put((kind, payload))
                else:
                    self._put(("stdout", line))
        except (OSError, ValueError):
            pass

    def _watch(self) -> None:
        rc = self.popen.wait()
        for t in self._readers:
            t.join(timeout=2)
        for stream in (self.popen.stdin, self.popen.stdout, self.popen.stderr):
            try:
                stream.close()
            except (OSError, ValueError):
                pass
        self._close_commands()
        if not self.dead.is_set():
            self._put(("exit", rc))

    def alive(self) -> bool:
        return self.popen.poll() is None

    def send(self, text: str) -> bool:
        """Write text to the child's stdin. False if the pipe is gone."""
        try:
            self.popen.stdin.write(text.encode("utf-8"))
            self.popen.stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    def send_eof(self, read_number: int) -> bool:
        """End the worker's stdin read number ``read_number`` (Ctrl+D).

        The pipe stays open. A marker for a read that already ended is
        dropped by the worker.
        """
        return self.send(_EOF_MARK % read_number)

    def close_stdin(self) -> None:
        try:
            self.popen.stdin.close()
        except (OSError, ValueError):
            pass

    def interrupt(self) -> None:
        try:
            self.popen.send_signal(signal.SIGINT)
        except (OSError, ValueError):
            pass

    def kill(self) -> None:
        """Kill the child (and its process group) and release its threads."""
        self.dead.set()
        self._close_commands()
        try:
            if os.name == "posix":
                os.killpg(self.popen.pid, signal.SIGKILL)
            else:
                self.popen.kill()
        except (OSError, ProcessLookupError):
            pass
        try:
            self.popen.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass

    def join(self, timeout: float = 2.0) -> None:
        self._watcher.join(timeout=timeout)


class PythonShell(ttk.Frame):
    """Interactive Python shell widget.

    All user code runs in child interpreters, never inside the IDE process:
    one REPL worker (typed input, Run Selection, Run File). Run File restarts
    it first, then runs the file inside it so its variables stay available.
    """

    _GHOST = "PanelGhost.TButton"

    def __init__(self, parent, settings=None, **kwargs):
        super().__init__(parent, **kwargs)

        self._zoom_size: Optional[int] = None  # session zoom of the font
        self.settings = settings
        self._history: List[str] = []
        self._history_index = 0
        self._current_command = ""
        self._worker: Optional[_Proc] = None
        self._worker_busy = False
        # Ctrl+C is sent once the worker says it started the command; a press
        # before that waits here (see _on_interrupt).
        self._worker_started = False
        # Number of the stdin read the worker is blocked in, or None.
        self._reading: Optional[int] = None
        self._interrupt_wanted = False
        # Ctrl+D pressed before the running command reported a read: its next
        # read gets the end of file.
        self._eof_wanted = False
        # External stdin owner (the debuggee): (send(text) -> bool, close())
        self._stdin_target: Optional[tuple] = None
        self._pump_id: Optional[str] = None
        self._closed = False
        self._unlocked_depth = 0

        self._run_label = ""
        self._last_state = (False, "")
        self._on_running_changed: Optional[Callable[[bool, str], None]] = None

        # Which interpreter runs user code: a callable returning an
        # ip.Interpreter (raising ip.InterpreterMissing), set by the owner.
        # Without one the shell uses IdleNext's own interpreter.
        self.interpreter_provider: Optional[Callable[[], ip.Interpreter]] = None
        self.on_choose_interpreter: Optional[Callable[[], None]] = None
        self.on_worker_ready: Optional[Callable[[str, tuple], None]] = None
        self._shown_version: tuple = ()
        self._worker_path = ""

        self._create_widgets()
        self.completion = ShellCompletion(self)
        self._apply_theme()
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.winfo_toplevel().bind(design.APPEARANCE_EVENT, self._on_appearance,
                                   add="+")
        self._show_welcome()

    @property
    def _running_code(self) -> bool:
        return self._worker_busy

    def is_running(self) -> bool:
        """True while user code is executing."""
        return self._running_code

    def set_running_callback(self, callback: Optional[Callable[[bool, str], None]]) -> None:
        """Call ``callback(running, label)`` whenever the running state changes.

        ``label`` names what runs (the script's file name, or '' for REPL code).
        """
        self._on_running_changed = callback

    def _sync_running(self) -> None:
        """Enable Stop only while code runs and tell the owner about changes."""
        if self._closed:
            return
        running = self._running_code
        label = self._run_label if running else ""
        if not running:
            self._run_label = ""
        changed = (running, label) != self._last_state
        self._last_state = (running, label)
        self.btn_stop.configure(state="normal" if running else "disabled")
        if changed and self._on_running_changed is not None:
            self._on_running_changed(running, label)

    def _create_widgets(self) -> None:
        """Create shell widgets: header row with actions, then the text area."""
        self.configure(style="Panel.TFrame")

        header = ttk.Frame(self, style="Panel.TFrame")
        header.configure(height=design.header_height(self))
        header.pack_propagate(False)
        header.pack(fill="x", padx=(design.SP_3, design.SP_2))
        ttk.Label(header, text="Python shell", style="PanelHeading.TLabel").pack(
            side="left", pady=0)
        self.btn_stop = ttk.Button(header, text="Stop", style=self._GHOST,
                                   command=self.stop, state="disabled", width=0)
        self.btn_restart = ttk.Button(header, text="Restart", style=self._GHOST,
                                      command=self.reset, width=0)
        self.btn_clear = ttk.Button(header, text="Clear", style=self._GHOST,
                                    command=self.clear, width=0)
        for btn in (self.btn_stop, self.btn_restart, self.btn_clear):
            btn.pack(side="right", padx=(design.SP_1, 0))
            btn.configure(cursor="hand2")

        # Text widget with scrollbar
        container = ttk.Frame(self, style="Panel.TFrame")
        container.pack(fill="both", expand=True)

        self.text = tk.Text(
            container,
            wrap="word",
            padx=design.SP_3,
            pady=design.SP_2,
            borderwidth=0,
            highlightthickness=0,
            relief="flat",
            spacing1=1,
            spacing3=1,
        )

        scrollbar = ttk.Scrollbar(container, orient="vertical",
                                   command=self.text.yview)
        scrollbar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)

        def on_yscroll(lo: str, hi: str) -> None:
            """Drive the scrollbar; hide it while all output fits."""
            scrollbar.set(lo, hi)
            if float(lo) <= 0.0 and float(hi) >= 1.0:
                scrollbar.pack_forget()
            elif not scrollbar.winfo_manager():
                scrollbar.pack(side="right", fill="y", before=self.text)

        self.text.configure(yscrollcommand=on_yscroll)

        # Bind events
        self.text.bind("<Return>", self._on_return)
        self.text.bind("<Key>", self._on_key)
        self.text.bind("<Up>", self._on_up)
        self.text.bind("<Down>", self._on_down)
        self.text.bind("<Control-c>", self._on_interrupt)
        self.text.bind("<Control-d>", self._on_eof)
        self.text.bind("<<Copy>>", self._on_copy)
        self.text.bind("<Control-l>", self._on_clear)
        self.text.bind("<BackSpace>", self._on_backspace)
        self.text.bind("<<Paste>>", self._on_paste)
        self.text.bind("<Tab>", self._on_tab)
        self.text.bind("<Control-space>", self._on_ctrl_space)
        self.text.bind("<Escape>", self._on_escape)
        self.text.bind("<ButtonRelease-2>", self._on_middle_click)

        # Mark where the prompt starts (can't edit before this)
        self.text.mark_set("prompt_end", "1.0")
        self.text.mark_gravity("prompt_end", "left")
        self._install_history_guard()
        self.text.tag_bind("action", "<Button-1>", self._on_action_click)
        self.text.tag_bind("action", "<Enter>",
                           lambda e: self.text.configure(cursor="hand2"))
        self.text.tag_bind("action", "<Leave>",
                           lambda e: self.text.configure(cursor="xterm"))
        self.squeezer = Squeezer(self.text, self._write, self._unlocked, self._squeeze_threshold)

    def _squeeze_threshold(self) -> int:
        """Lines of one output burst from which it is squeezed (a preference)."""
        try:
            return max(int(self.settings.get("shell_squeeze_lines")), 1)
        except (AttributeError, TypeError, ValueError):
            return DEFAULT_THRESHOLD

    # History protection: one choke point for every edit route

    def _install_history_guard(self) -> None:
        """Route every Tk-level edit of the text widget through one guard.

        Tk's own class bindings (Ctrl+H, Ctrl+K, Ctrl+T, <<Cut>>, ...) and
        any Python caller end up in the widget's insert, delete and replace
        commands, so guarding those commands protects the history regardless
        of how the edit was started.
        """
        widget = self.text
        name = widget._w
        self._orig_cmd = name + "_idlenext_orig"
        self._guard_cmd = name + "_idlenext_guard"
        widget.tk.createcommand(self._guard_cmd, self._guard_args)
        widget.tk.call("rename", name, self._orig_cmd)
        # A Tcl proc, not a Python command: every subcommand and every Tcl
        # error reaches the widget natively (a Python callback that raises
        # would end the main loop even when Tcl catches the error). Python is
        # only asked how to rewrite insert, delete and replace.
        widget.tk.eval(
            "proc %(n)s {args} {\n"
            "  set cmd [lindex $args 0]\n"
            "  if {[string length $cmd] >= 3 && ([string first $cmd insert] == 0"
            " || [string first $cmd delete] == 0"
            " || [string first $cmd replace] == 0)} {\n"
            "    set args [%(g)s {*}$args]\n"
            "    if {[llength $args] == 0} {return {}}\n"
            "  }\n"
            "  return [uplevel 1 [linsert $args 0 %(o)s]]\n"
            "}" % {"n": name, "o": self._orig_cmd, "g": self._guard_cmd})
        widget.bind("<Destroy>", self._drop_history_guard, add="+")

    def _drop_history_guard(self, event) -> None:
        if event.widget is not self.text:
            return
        for step in (lambda: self.text.tk.call("rename", self.text._w, ""),
                     lambda: self.text.tk.deletecommand(self._guard_cmd)):
            try:
                step()
            except tk.TclError:
                pass

    @contextlib.contextmanager
    def _unlocked(self):
        """Let the shell itself edit the read-only history (trim, clear)."""
        self._unlocked_depth += 1
        try:
            yield
        finally:
            self._unlocked_depth -= 1

    def _tk(self, *args):
        return self.text.tk.call(self._orig_cmd, *args)

    def _before_prompt(self, index) -> bool:
        return self.text.tk.getboolean(
            self._tk("compare", index, "<", "prompt_end"))

    @staticmethod
    def _canonical(sub) -> str:
        """Tk accepts unique prefixes of subcommand names; expand the ones we guard."""
        sub = str(sub)
        for name, shortest in (("insert", 3), ("delete", 3), ("replace", 3)):
            if len(sub) >= shortest and name.startswith(sub):
                return name
        return sub

    def _guard_args(self, *args):
        """Return the arguments to run, or () to refuse the edit.

        Never raises. A Tcl error here (an invalid index) hands the original
        arguments back so the widget reports the error to the caller itself.
        Any other failure is logged and the edit is refused.
        """
        try:
            if self._unlocked_depth or not args:
                return args
            sub = self._canonical(args[0])
            if sub == "insert" and len(args) >= 3:
                return () if self._before_prompt(args[1]) else args
            if sub == "replace" and len(args) >= 4:
                return () if self._before_prompt(args[1]) else args
            if sub == "delete" and len(args) >= 2:
                return self._guarded_delete(args[1:])
            return args
        except tk.TclError:
            return args
        except Exception:
            logging.getLogger(__name__).exception("shell history guard failed")
            return ()

    def _guarded_delete(self, indexes) -> tuple:
        """Delete arguments limited to the parts after the prompt."""
        ranges = []
        for i in range(0, len(indexes), 2):
            first = str(self._tk("index", indexes[i]))
            if i + 1 < len(indexes):
                last = str(self._tk("index", indexes[i + 1]))
            else:
                last = str(self._tk("index", f"{indexes[i]}+1c"))
            if self._before_prompt(first):
                first = str(self._tk("index", "prompt_end"))
            if self.text.tk.getboolean(self._tk("compare", first, "<", last)):
                ranges += [first, last]
        return ("delete", *ranges) if ranges else ()

    def _on_appearance(self, _event=None) -> None:
        try:
            if self.winfo_exists():
                self._apply_theme()
        except tk.TclError:
            pass

    def set_zoom_size(self, size: Optional[int]) -> None:
        """Show ``size`` instead of the Preferences size (None) until changed again.

        Takes effect at the next set_theme.
        """
        self._zoom_size = size

    def font_size(self) -> int:
        """The point size the shell text shows."""
        return int(self._shell_font().cget("size"))

    def _shell_font(self) -> tkfont.Font:
        """The shell's own font, from the shell_font_family/size preferences and the zoom.

        Without settings the editor's code font is used.
        """
        if self.settings is None:
            return design.font(self, "code")
        family = design.resolve_mono_family(
            self._root(), self.settings.get("shell_font_family"))
        try:
            size = max(int(self.settings.get("shell_font_size")), 1)
        except (TypeError, ValueError):
            size = int(design.font(self, "code").cget("size"))
        if self._zoom_size is not None:
            size = self._zoom_size
        font = getattr(self, "_font", None)
        if font is None:
            font = self._font = tkfont.Font(root=self._root(), family=family,
                                            size=size)
        else:
            font.configure(family=family, size=size)
        return font

    def _apply_theme(self) -> None:
        """Colour the text area and its tags from the design tokens."""
        t = design.current(self)
        self.text.configure(
            background=t["panel_bg"],
            foreground=t["text"],
            insertbackground=t["text"],
            selectbackground=t["selection_bg"],
            selectforeground=t["selection_fg"],
            inactiveselectbackground=t["selection_bg"],
            font=self._shell_font(),
        )
        self.text.tag_configure("prompt", foreground=t["accent_text"])
        self.text.tag_configure("stdout", foreground=t["text"])
        self.text.tag_configure("stderr", foreground=t["error"])
        self.text.tag_configure("system", foreground=t["text_muted"])
        self.text.tag_configure("input", foreground=t["text"])
        self.text.tag_configure("action", foreground=t["accent_text"], underline=True)
        self.squeezer.restyle()

    # Process lifecycle

    def _on_destroy(self, event) -> None:
        if event.widget is self:
            self.shutdown()

    def shutdown(self) -> None:
        """Kill all child processes and join their threads. Idempotent."""
        self.completion.shutdown()
        self._closed = True
        if self._pump_id is not None:
            try:
                self.after_cancel(self._pump_id)
            except tk.TclError:
                pass
            self._pump_id = None
        procs = [self._worker] if self._worker is not None else []
        self._worker = None
        self._worker_busy = False
        self._reading = None
        for p in procs:
            p.kill()
        for p in procs:
            p.join()

    def stop(self) -> None:
        """Stop the running script or REPL code (kills the interpreter)."""
        stopped = False
        if self._worker_busy and self._worker is not None:
            self._worker.kill()
            self._worker = None
            self._worker_busy = False
            self._reading = None
            stopped = True
        if stopped:
            self._write("\n[Stopped]\n", "system")
            self._show_prompt()
        self._sync_running()

    def _resolve_interpreter(self) -> Optional[ip.Interpreter]:
        """The interpreter to run with, or None after explaining why not."""
        try:
            if self.interpreter_provider is not None:
                return self.interpreter_provider()
            return ip.resolve(ip.AUTO, None)
        except ip.InterpreterMissing as e:
            self._report_missing(e)
            return None

    def _report_missing(self, err: ip.InterpreterMissing) -> None:
        """Say the interpreter is gone and offer to choose another one."""
        self._write_output(f"\n{err}\n", "stderr")
        self._write("Choose interpreter\u2026", "action")
        self._write("\n")
        self._lock_input()

    def _on_action_click(self, _event) -> str:
        if self.on_choose_interpreter is not None:
            try:
                self.on_choose_interpreter()
            except Exception:
                logger.exception("Choosing an interpreter failed")
        return "break"

    def _ensure_worker(self) -> Optional[_Proc]:
        if self._worker is not None and self._worker.alive():
            return self._worker
        interp = self._resolve_interpreter()
        if interp is None:
            self._worker = None
            return None
        self._shown_version = interp.version or ()
        self._worker_path = interp.path
        try:
            self._worker = _Proc([interp.path, "-u", "-c", _WORKER_SRC],
                                 cwd=None, command_channel=True,
                                 interp=interp)
        except OSError as e:
            self._worker = None
            self._write(f"Could not start Python interpreter {interp.path}: {e}\n",
                        "stderr")
            return None
        self._schedule_pump()
        return self._worker

    def _schedule_pump(self, delay: int = 30) -> None:
        if self._closed or self._pump_id is not None:
            return
        try:
            self._pump_id = self.after(delay, self._pump)
        except tk.TclError:
            self._pump_id = None

    def _pump(self) -> None:
        """Drain child output into the widget (Tk thread only, time-boxed)."""
        self._pump_id = None
        if self._closed:
            return
        deadline = time.monotonic() + _PUMP_BUDGET
        taken = 0
        chunks: List[tuple] = []
        more_pending = False
        proc = self._worker
        while proc is not None:
            if time.monotonic() >= deadline or taken >= _PUMP_CHARS:
                more_pending = not proc.q.empty()
                break
            try:
                kind, payload = proc.q.get_nowait()
            except queue.Empty:
                break
            if kind in ("stdout", "stderr"):
                taken += len(payload)
                if chunks and chunks[-1][0] == kind:
                    chunks[-1][1].append(payload)
                else:
                    chunks.append((kind, [payload], proc))
            else:
                chunks.append((kind, payload, proc))

        for kind, payload, proc in chunks:
            if kind in ("stdout", "stderr"):
                self._write_output("".join(payload), kind)
            elif kind == "start":
                if proc is self._worker:
                    self._on_worker_started(proc)
            elif kind == "reading":
                if proc is self._worker:
                    self._reading = payload
                    if payload is not None and self._eof_wanted:
                        self._send_eof()
            elif kind == "done":
                if proc is self._worker:
                    self._worker_busy = False
                    self._reading = None
                    self._worker_started = self._interrupt_wanted = False
                    self._eof_wanted = False
                    self._show_prompt(continuation=bool(payload))
            elif kind == "completions":
                if proc is self._worker:
                    self.completion.worker_answered(*payload)
            elif kind == "ready":
                if proc is self._worker:
                    self._on_worker_ready(payload)
            elif kind == "exit":
                self._on_proc_exit(proc, payload)
        self._trim()
        self._sync_running()

        if more_pending:
            self._schedule_pump(1)
        elif self._worker is not None:
            self._schedule_pump()

    def _on_worker_started(self, proc: _Proc) -> None:
        """The worker began the command: Ctrl+C now reaches its code."""
        self._worker_started = True
        if self._interrupt_wanted:
            self._interrupt_wanted = False
            proc.interrupt()

    def _on_worker_ready(self, payload) -> None:
        """The worker says which Python it really is; correct the banner."""
        try:
            version, path = str(payload[0]), str(payload[1])
            actual = tuple(int(n) for n in version.split(".")[:3])
        except (TypeError, IndexError, ValueError):
            return
        if actual[:len(self._shown_version)] != self._shown_version:
            self._write_output(f"Python {version} \u00b7 {path}\n", "system")
        self._shown_version = actual
        if self.on_worker_ready is not None:
            self.on_worker_ready(self._worker_path, actual)

    def _on_proc_exit(self, proc: _Proc, rc) -> None:
        if proc is self._worker:
            self._worker = None
            self._worker_busy = False
            self._reading = None
            self._worker_started = self._interrupt_wanted = False
            self._write(f"\n[Interpreter exited with code {rc}; "
                        f"it restarts on the next command]\n", "system")
            self._show_prompt()

    def _trim(self) -> None:
        """Cap the widget at MAX_LINES lines."""
        lines = int(self.text.index("end-1c").split(".")[0])
        if lines > MAX_LINES:
            with self._unlocked():
                self.text.delete("1.0", f"{lines - MAX_LINES + 1}.0")

    def _show_welcome(self) -> None:
        """Display a one-line, muted banner."""
        try:
            interp = (self.interpreter_provider() if self.interpreter_provider
                      else ip.resolve(ip.AUTO, None))
            name, self._shown_version = interp.label(), interp.version or ()
        except ip.InterpreterMissing:
            name = "Python interpreter not found"
        self._write(f"{name} \u00b7 Ctrl+C to interrupt, Ctrl+D to end input\n", "system")
        self._show_prompt()

    def _show_prompt(self, continuation: bool = False) -> None:
        """Show the command prompt."""
        prompt = "... " if continuation else ">>> "
        self._write(prompt, "prompt")
        self._lock_input()

    def _lock_input(self) -> None:
        """Everything currently in the widget becomes read-only history."""
        self.completion.dismiss()  # output or a new prompt moved the input line
        self.text.mark_set("insert", "end-1c")
        self.text.mark_set("prompt_end", "end-1c")
        self.text.mark_gravity("prompt_end", "left")
        self.text.see("insert")

    def _write(self, text: str, tag: str = "stdout") -> None:
        """Write text to the shell.

        Args:
            text: Text to write
            tag: Tag to apply ('prompt', 'stdout', 'stderr', 'input')
        """
        self.text.insert("end-1c", text, tag)
        self.text.see("end")

    def _write_output(self, text: str, tag: str) -> None:
        """Write child output and keep the typing position after it.

        A large burst of stdout becomes a squeezed block; stderr never does.
        """
        if tag == "stdout":
            self.squeezer.write_stdout(text)
        else:
            self._write(text, tag)
        self.text.see("end")
        self._lock_input()

    def _get_current_command(self) -> str:
        """Get the current command being typed."""
        return self.text.get("prompt_end", "end-1c")

    def _on_return(self, event) -> Optional[str]:
        """Handle return key."""
        if yields_to_app(self.text, event):
            return None
        if self.completion.handle_key("Return"):
            return "break"
        command = self._get_current_command()

        # Move cursor to end
        self.text.mark_set("insert", "end-1c")
        self._write("\n")
        self._lock_input()

        # A running program owns stdin: forward the line to it.
        if self._stdin_target is not None:
            if not self._stdin_target[0](command + "\n"):
                self._write("[stdin closed]\n", "stderr")
                self._lock_input()
            return "break"
        if self._worker_busy and self._worker is not None:
            self._worker.send(command + "\n")
            return "break"

        # Add to history if non-empty
        if command.strip():
            self._history.append(command)
            self._history_index = len(self._history)

        self._send_command({"cmd": "push", "line": command})
        return "break"

    def _send_command(self, cmd: dict) -> bool:
        """Send a command to the REPL worker; shows a prompt on failure.

        Refused while code runs: the running program owns the keyboard, and a
        command must never queue up behind it.
        """
        if self._worker_busy:
            self._write("[The shell is busy running code. Stop it or wait for "
                        "it to finish, then try again.]\n", "system")
            self._lock_input()
            return False
        worker = self._ensure_worker()
        if worker is None:
            self._show_prompt()
            return False
        self._worker_busy = True
        self._worker_started = self._interrupt_wanted = False
        self._eof_wanted = False
        if not worker.send_command(json.dumps(cmd) + "\n"):
            self._worker_busy = False
            self._write("Interpreter is not responding.\n", "stderr")
            self._show_prompt()
            return False
        self._schedule_pump()
        self._sync_running()
        return True

    def ask_worker_names(self, request_id: int, base: str) -> bool:
        """Ask an idle worker for completion names. False if it cannot answer now."""
        if self._worker_busy or self._worker is None or not self._worker.alive():
            return False
        if not self._worker.send_command(complete_command(request_id, base)):
            return False
        self._schedule_pump()
        return True

    def _program_reads(self) -> bool:
        """True while typed text is input for a program, not Python code."""
        return self._stdin_target is not None or self._reading is not None

    def _on_tab(self, event) -> Optional[str]:
        """Complete the word before the cursor; a blank line gets a plain tab."""
        if yields_to_app(self.text, event) or event.state & STATE_CONTROL:
            return None
        if self.completion.handle_key("Tab"):
            return "break"
        if self._program_reads():
            return None
        self._enter_input_area()
        if not self.text.get("prompt_end", "insert").split("\n")[-1].strip():
            return None
        self.completion.request()
        return "break"

    def _on_ctrl_space(self, event) -> Optional[str]:
        if yields_to_app(self.text, event, base=STATE_CONTROL):
            return None
        if not self._program_reads():
            self._enter_input_area()
            self.completion.request()
        return "break"

    def _on_escape(self, event) -> Optional[str]:
        if yields_to_app(self.text, event):
            return None
        return "break" if self.completion.handle_key("Escape") else None

    def _on_key(self, event) -> Optional[str]:
        """Handle key press."""
        # Typing with the cursor in the history continues at the input line.
        if event.char and (event.char.isprintable() or event.char == "\t"):
            self._enter_input_area()
        return None

    def _enter_input_area(self) -> None:
        """Move the cursor into the editable input before text is inserted.

        A selection that runs from the history into the input is replaced
        only from the prompt on; the history part is left alone.
        """
        if self.text.compare("insert", ">=", "prompt_end"):
            return
        ranges = self.text.tag_ranges("sel")
        if ranges and self.text.compare(str(ranges[-1]), ">", "prompt_end"):
            self.text.delete("prompt_end", str(ranges[-1]))
            self.text.tag_remove("sel", "1.0", "end")
            self.text.mark_set("insert", "prompt_end")
        else:
            self.text.mark_set("insert", "end-1c")

    def _on_paste(self, event) -> None:
        self._enter_input_area()

    def _on_middle_click(self, event) -> str:
        """Middle-click pastes the primary selection at the input line."""
        try:
            moved = self.text.tk.getboolean(self.text.tk.eval(
                "expr {[info exists ::tk::Priv(mouseMoved)] && $::tk::Priv(mouseMoved)}"))
            data = self.text.selection_get(selection="PRIMARY")
        except tk.TclError:
            return "break"
        if not moved:
            self.text.mark_set("insert", "end-1c")
            self.text.insert("insert", data)
            self.text.see("insert")
        return "break"

    def _on_backspace(self, event) -> Optional[str]:
        """Backspace stops at the prompt; a selection is deleted by Tk, and
        the guard keeps the part above the prompt."""
        if yields_to_app(self.text, event):
            return None
        if self.text.tag_ranges("sel"):
            return None
        if self.text.compare("insert", "<=", "prompt_end"):
            return "break"
        return None

    def _on_up(self, event) -> Optional[str]:
        """Handle up arrow for history."""
        if yields_to_app(self.text, event):
            return None
        if self.completion.handle_key("Up"):
            return "break"
        if self._history and self._history_index > 0:
            # Save current command if at end of history
            if self._history_index == len(self._history):
                self._current_command = self._get_current_command()

            self._history_index -= 1
            self._set_command(self._history[self._history_index])

        return "break"

    def _on_down(self, event) -> Optional[str]:
        """Handle down arrow for history."""
        if yields_to_app(self.text, event):
            return None
        if self.completion.handle_key("Down"):
            return "break"
        if self._history_index < len(self._history):
            self._history_index += 1

            if self._history_index == len(self._history):
                self._set_command(self._current_command)
            else:
                self._set_command(self._history[self._history_index])

        return "break"

    def _set_command(self, command: str) -> None:
        """Set the current command text."""
        self.text.delete("prompt_end", "end-1c")
        self.text.insert("prompt_end", command)
        self.text.mark_set("insert", "end-1c")

    def _on_interrupt(self, event) -> Optional[str]:
        """Handle Ctrl+C: copy a selection, else interrupt running code or
        cancel the input line."""
        if yields_to_app(self.text, event, base=STATE_CONTROL):
            return None
        if self.text.tag_ranges("sel"):
            self.copy()
        elif self._worker_busy and self._worker is not None:
            self._eof_wanted = False
            if self._worker_started:
                self._worker.interrupt()
            else:
                self._interrupt_wanted = True
        else:
            if self._worker is not None:
                self._worker.send_command(json.dumps({"cmd": "resetbuffer"}) + "\n")
            self._write("\nKeyboardInterrupt\n", "stderr")
            self._show_prompt()
        return "break"

    def _on_copy(self, event) -> Optional[str]:
        """Copy the selection; a squeezed block is copied as its full text."""
        ranges = self.text.tag_ranges("sel")
        if not ranges:
            return None
        text = self.squeezer.text_between(str(ranges[0]), str(ranges[-1]))
        self.text.clipboard_clear()
        self.text.clipboard_append(text)
        return "break"

    def _on_eof(self, event) -> Optional[str]:
        """Handle Ctrl+D: end the input of the running program.

        The debuggee's stdin is closed; the shell's own worker gets one end
        of file for the read it is blocked in and keeps running. While a command
        runs but has not reported a read yet, the end of file is kept for its
        next read only; it is dropped when the command ends. Text typed but not yet sent stays in
        the input line: press Return to send it, then Ctrl+D.
        """
        if yields_to_app(self.text, event, base=STATE_CONTROL):
            return None
        if self._stdin_target is not None:
            self._stdin_target[1]()
            return "break"
        if self._worker_busy and self._worker is not None:
            if not self._get_current_command():
                if self._reading is not None:
                    self._send_eof()
                else:
                    self._eof_wanted = True
            return "break"
        return None

    def _send_eof(self) -> None:
        """End the read the worker is blocked in."""
        self._worker.send_eof(self._reading)
        self._reading = None
        self._eof_wanted = False
        if not self._get_current_command():  # keep typed text in the input line
            self._write("\n")
            self._lock_input()

    def _on_clear(self, event) -> Optional[str]:
        """Handle Ctrl+L to clear screen."""
        if yields_to_app(self.text, event, base=STATE_CONTROL):
            return None
        self.clear()
        return "break"

    # Public API

    def set_theme(self, theme: Optional[Theme] = None) -> None:
        """Re-apply colours. The shell follows the design tokens, so the
        syntax theme argument is accepted for compatibility but not used."""
        self._apply_theme()

    def copy(self) -> None:
        """Copy the selection to the clipboard."""
        self.text.event_generate("<<Copy>>")

    def cut(self) -> None:
        """Cut the selection; only text after the prompt is removed."""
        self.text.event_generate("<<Cut>>")

    def paste(self) -> None:
        """Paste the clipboard at the input position."""
        self.text.event_generate("<<Paste>>")

    def full_text(self) -> str:
        """Shell contents with every squeezed block written out in full."""
        return self.squeezer.full_text()

    def select_all(self) -> None:
        """Select the whole shell contents."""
        self.text.tag_add("sel", "1.0", "end-1c")

    def clear(self) -> None:
        """Clear the shell."""
        with self._unlocked():
            self.text.delete("1.0", "end")
        self.squeezer.reset()
        if self._running_code:
            self._lock_input()
        else:
            self._show_prompt()

    def run_code(self, code: str, show_code: bool = True) -> None:
        """Run code in the shell.

        Args:
            code: Python code to run
            show_code: Whether to display the code before running
        """
        if not code.strip():
            self._show_prompt()
            return
        if show_code:
            for line in code.split('\n'):
                self._write(line + "\n", "input")
            self._lock_input()
        self._send_command({"cmd": "exec", "source": code,
                            "filename": "<shell>"})

    def run_file(self, filepath: str, args: Optional[List[str]] = None) -> None:
        """Run a Python file in a restarted shell interpreter, like IDLE's F5.

        The interpreter restarts first (fresh state, a "RESTART" line names the
        file), then the file runs in it as ``__main__`` with ``sys.argv`` set
        to ``[path, *args]``, its folder as working directory and first on
        ``sys.path``. Afterwards the script's variables are at the prompt.

        Args:
            filepath: Path to the Python file
            args: Command-line arguments after the script name
        """
        path = os.path.abspath(filepath)
        if not os.path.isfile(path):
            self._write(f"Error: file not found: {path}\n", "stderr")
            self._show_prompt()
            return
        if self._worker is not None:
            self._worker.kill()
            self._worker = None
        self._worker_busy = False
        self._reading = None
        if self._ensure_worker() is None:
            self._show_prompt()
            return
        self._write(f"\n= RESTART: {path} =\n", "system")
        self._lock_input()
        self._run_label = os.path.basename(path)
        self._send_command({"cmd": "runfile", "path": path,
                            "argv": [path] + list(args or [])})

    def run_selection(self, source: str) -> None:
        """Run selected code in the shell."""
        if not source.strip():
            return

        source = dedent_selection(source)
        lines = source.strip().split('\n')
        self._write(f"# Running {len(lines)} line(s)\n", "system")
        self._lock_input()
        self._send_command({"cmd": "exec", "source": source,
                            "filename": "<selection>"})

    def apply_interpreter_change(self) -> None:
        """The chosen interpreter changed.

        An idle REPL worker restarts on the new interpreter at once. A worker
        that is running code is left alone and picks the change up at its
        next restart; the message says so. Run File always uses the current
        choice.
        """
        interp = self._resolve_interpreter()
        if interp is None:
            return
        self._shown_version = interp.version or ()
        label = interp.label()
        if self._worker_busy:
            self._write_output(
                f"\nInterpreter changed to {label}. The running code is not "
                "interrupted; the shell switches at its next restart.\n", "system")
            return
        restarted = self._worker is not None
        if restarted:
            self._worker.kill()
            self._worker = None
        typed = "" if self._running_code else self._get_current_command()
        self._write_output(f"\nInterpreter changed to {label}."
                           + (" The shell restarted." if restarted else "") + "\n",
                           "system")
        if not self._running_code:
            self._show_prompt()
            if typed:
                self.text.insert("end-1c", typed)
        self._sync_running()

    def reset(self) -> None:
        """Reset the interpreter state (kills the worker and any script)."""
        if self._worker is not None:
            self._worker.kill()
            self._worker = None
        self._worker_busy = False
        self._reading = None
        self.clear()
        self._write("Interpreter reset.\n", "system")
        self._show_prompt()
        self._sync_running()

    def write_output(self, text: str, is_error: bool = False) -> None:
        """Append text produced elsewhere (e.g. the debuggee) to the shell.

        Chunks need not be line-aligned. Must be called on the Tk thread.
        """
        if text:
            self._write_output(text, "stderr" if is_error else "stdout")
            self._trim()

    def write_system(self, text: str) -> None:
        """Append a muted informational line (same styling as "# Running x.py").

        Must be called on the Tk thread.
        """
        if text:
            self._write_output(text, "system")

    def set_stdin_target(self, send=None, close=None) -> None:
        """Route typed lines (and Ctrl+D) to an external process, e.g. the
        debuggee. Call with no arguments to restore normal REPL behaviour."""
        self._stdin_target = (send, close) if send is not None else None

    def show_prompt(self) -> None:
        """Show a fresh prompt unless user code currently owns the shell."""
        if not self._running_code:
            self._show_prompt()

    def get_history(self) -> List[str]:
        """Get command history."""
        return self._history.copy()

    def focus(self) -> None:
        """Focus the shell."""
        self.text.focus_set()
        self.text.mark_set("insert", "end-1c")

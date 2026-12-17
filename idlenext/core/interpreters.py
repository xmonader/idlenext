"""Which Python interpreter runs user code.

This module is the single owner of that question. It resolves a stored choice
to a concrete interpreter, builds the environment a child process gets, and
checks that a candidate really is a usable Python.

Safety rule: resolving never runs anything. Looking at a project only reads
files (``pyvenv.cfg`` for the version). An interpreter is executed only by
``validate_interpreter`` (the user picked it) and by the code paths that run,
debug or open the shell, which spawn it themselves.
"""

import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

AUTO = "auto"
MIN_VERSION = (3, 8)
VENV_DIRS = (".venv", "venv", "env")

# Variables of the IDE's own interpreter that must not reach user code.
_DROPPED_ENV = ("VIRTUAL_ENV", "VIRTUAL_ENV_PROMPT", "PYTHONHOME",
                "PYTHONEXECUTABLE", "__PYVENV_LAUNCHER__")

_PROBE_TAG = "IDLENEXT_PROBE"
_PROBE_CODE = ("import sys;print('%s %%d.%%d.%%d' %% tuple(sys.version_info[:3]))"
               % _PROBE_TAG)
_NAME_VERSION = re.compile(r"python(\d)\.(\d+)", re.IGNORECASE)

Version = Tuple[int, ...]


class InterpreterError(Exception):
    """A problem with an interpreter, worded for the user."""


class InterpreterMissing(InterpreterError):
    """The chosen interpreter is not there any more."""

    def __init__(self, message: str, path: str = ""):
        super().__init__(message)
        self.path = path


@dataclass(frozen=True)
class Interpreter:
    """A concrete interpreter. ``path`` is never resolved through symlinks."""

    path: str
    version: Optional[Version]
    env_root: Optional[str]     # virtual environment directory, if it is one
    kind: str                   # "venv", "current", "path" or "custom"
    name: str = ""

    @property
    def version_text(self) -> str:
        return ".".join(str(n) for n in self.version) if self.version else "?"

    @property
    def env_name(self) -> str:
        return os.path.basename(self.env_root) if self.env_root else ""

    def label(self) -> str:
        """Short text for the status bar: ``Python 3.11 (.venv)``."""
        text = "Python " + (".".join(str(n) for n in self.version[:3])
                            if self.version else "?")
        return f"{text} ({self.env_name})" if self.env_root else text


def _candidate_paths(root: str) -> Tuple[str, str]:
    return (os.path.join(root, "bin", "python"),
            os.path.join(root, "Scripts", "python.exe"))


def env_root_of(executable: str) -> Optional[str]:
    """The virtual environment ``executable`` lives in, judged by files only.

    Looks for ``pyvenv.cfg`` next to the executable's directory or one level
    above it, without resolving symlinks (resolving would leave the venv).
    """
    folder = os.path.dirname(os.path.abspath(executable))
    for root in (os.path.dirname(folder), folder):
        if os.path.isfile(os.path.join(root, "pyvenv.cfg")):
            return root
    return None


def read_pyvenv_version(env_root: str) -> Optional[Version]:
    """Python version recorded in ``pyvenv.cfg`` (a file read, nothing runs)."""
    try:
        with open(os.path.join(env_root, "pyvenv.cfg"), encoding="utf-8",
                  errors="strict") as f:
            lines = f.read().splitlines()
    except (OSError, ValueError):
        return None
    for line in lines:
        key, sep, value = line.partition("=")
        if sep and key.strip() in ("version", "version_info"):
            m = re.match(r"\s*(\d+)\.(\d+)(?:\.(\d+))?", value)
            if m:
                return tuple(int(g) for g in m.groups() if g is not None)
    return None


def version_from_name(path: str) -> Optional[Version]:
    """``python3.11`` gives (3, 11); anything else gives None."""
    m = _NAME_VERSION.search(os.path.basename(path))
    return (int(m.group(1)), int(m.group(2))) if m else None


def project_venv(project_root: Optional[str]) -> Optional[str]:
    """The project's own virtual environment directory, found by file checks."""
    if not project_root:
        return None
    for name in VENV_DIRS:
        folder = os.path.join(project_root, name)
        if os.path.isfile(os.path.join(folder, "pyvenv.cfg")):
            return folder
    return None


def _venv_python(env_root: str) -> Optional[str]:
    for path in _candidate_paths(env_root):
        if os.path.exists(path):    # follows symlinks: a dangling one is missing
            return path
    return None


def describe(path: str, kind: str, name: str = "") -> Interpreter:
    """Build an Interpreter for ``path`` from files and names only."""
    root = env_root_of(path)
    version = read_pyvenv_version(root) if root else None
    if version is None and path == sys.executable:
        version = tuple(sys.version_info[:3])
    if version is None:
        version = version_from_name(path)
    return Interpreter(path, version, root, kind,
                       name or (os.path.basename(root) if root else
                                os.path.basename(path)))


def resolve(choice: Optional[str], project_root: Optional[str]) -> Interpreter:
    """Turn a stored choice into an interpreter without running anything.

    ``AUTO`` means the project's venv if it has one, else IdleNext's own
    interpreter. A venv that exists but has no working python raises
    ``InterpreterMissing``; so does a chosen path that is gone. There is never
    a silent fallback to a different interpreter.
    """
    if not choice or choice == AUTO:
        venv = project_venv(project_root)
        if venv:
            python = _venv_python(venv)
            if python is None:
                raise InterpreterMissing(
                    f"The virtual environment {venv} has no working Python "
                    "interpreter (bin/python is missing or broken).",
                    _candidate_paths(venv)[0])
            return describe(python, "venv")
        if not sys.executable:
            raise InterpreterMissing("IdleNext cannot find its own Python "
                                     "interpreter.", "")
        return describe(sys.executable, "current", "IdleNext's Python")
    path = os.path.abspath(os.path.expanduser(choice))
    if not os.path.isfile(path):
        raise InterpreterMissing(f"The Python interpreter {path} no longer exists.", path)
    if not os.access(path, os.X_OK):
        raise InterpreterMissing(f"The Python interpreter {path} cannot be executed.", path)
    return describe(path, "custom")


def _bin_dir_of(env_root: str) -> str:
    for path in _candidate_paths(env_root):
        if os.path.exists(path):
            return os.path.dirname(path)
    return os.path.join(env_root, "bin")


def child_env(interp: Interpreter, base: Optional[Dict[str, str]] = None,
              extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Environment for a child that runs user code with ``interp``.

    A venv behaves as if activated (``VIRTUAL_ENV`` set, its bin directory
    first on ``PATH``). IdleNext's own ``VIRTUAL_ENV``, ``PYTHONHOME`` and
    similar variables are removed, as is the bin directory of IdleNext's own
    virtual environment on ``PATH``.
    """
    env = dict(os.environ if base is None else base)
    own = {os.path.normpath(p) for p in (env.get("VIRTUAL_ENV"),
                                         sys.prefix if sys.prefix != sys.base_prefix
                                         else None) if p}
    for name in _DROPPED_ENV:
        env.pop(name, None)
    own_bins = {os.path.normpath(_bin_dir_of(p)) for p in own}
    parts = [p for p in env.get("PATH", "").split(os.pathsep)
             if p and os.path.normpath(p) not in own_bins]
    if interp.env_root:
        env["VIRTUAL_ENV"] = interp.env_root
        parts.insert(0, os.path.dirname(interp.path))
    env["PATH"] = os.pathsep.join(parts)
    env.update(extra or {})
    return env


def validate_interpreter(path: str, timeout: float = 10.0) -> Version:
    """Run ``path`` once and return its version, or raise InterpreterError.

    Refuses anything that is not a Python interpreter or is older than 3.8.
    Only call this for an interpreter the user chose.
    """
    if not os.path.exists(path):
        raise InterpreterError(f"{path} does not exist.")
    if not os.path.isfile(path) or not os.access(path, os.X_OK):
        raise InterpreterError(f"{path} is not a Python interpreter "
                               "(it is not an executable file).")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    try:
        out = subprocess.run(
            [path, "-E", "-c", _PROBE_CODE], capture_output=True, text=True,
            timeout=timeout, cwd=tempfile.gettempdir(), env=env,
            stdin=subprocess.DEVNULL, errors="replace")
    except subprocess.TimeoutExpired:
        raise InterpreterError(f"{path} did not answer within {timeout:g} seconds.") from None
    except OSError as e:
        raise InterpreterError(f"{path} is not a Python interpreter ({e.strerror or e}).") from e
    m = re.search(rf"^{_PROBE_TAG} (\d+)\.(\d+)\.(\d+)$", out.stdout, re.MULTILINE)
    if out.returncode != 0 or not m:
        raise InterpreterError(f"{path} is not a Python interpreter "
                               "(it did not report a version).")
    version = tuple(int(g) for g in m.groups())
    if version[:2] < MIN_VERSION:
        raise InterpreterError(
            f"{path} is Python {'.'.join(map(str, version))}. "
            f"IdleNext needs Python {MIN_VERSION[0]}.{MIN_VERSION[1]} or newer.")
    return version

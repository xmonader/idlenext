"""Diagnostic analyzer using ruff or pyflakes for error detection."""

import shutil
import subprocess
import json
import logging
import re
import tempfile
import os
import warnings
from typing import List, Optional, Callable, Tuple
from dataclasses import dataclass
from enum import Enum
import sys


logger = logging.getLogger(__name__)

# pyflakes: "path:line:col: message" or "path:line: message"
_PYFLAKES_RE = re.compile(r"^(?P<path>.+?):(?P<line>\d+):(?:(?P<col>\d+):)?\s*(?P<msg>.*)$")


# Rules for code outside a project that configures ruff: syntax errors (E9)
# and pyflakes-class bugs (F). Style rules would flood a beginner's file.
BUG_CLASS_RULES = "E9,F"

PYTHON_SUFFIXES = (".py", ".pyw", ".pyi")

# Codes that Python itself would reject or that crash at run time on the
# first use: syntax errors and undefined names.
_ERROR_CODES = frozenset({"F821", "F822", "F823",
                          "F701", "F702", "F704", "F706", "F707"})

RUFF_CONFIG_FILES = ("ruff.toml", ".ruff.toml")


def is_python_path(filepath: Optional[str]) -> bool:
    """True for an untitled buffer or a path with a Python suffix."""
    return filepath is None or filepath.lower().endswith(PYTHON_SUFFIXES)


def find_tool(name: str) -> Optional[str]:
    """Locate ``name`` on PATH or next to the running interpreter.

    The second place finds tools installed in the venv that runs IdleNext
    even when that venv is not activated. Only absolute directories are
    searched: a relative or empty PATH entry would resolve against the folder
    a tool is later run in, which is the edited file's project.
    """
    entries = os.environ.get("PATH", os.defpath).split(os.pathsep)
    exe = sys.executable or ""
    if exe:
        entries.append(os.path.dirname(os.path.abspath(exe)))
    for entry in entries:
        if not entry or not os.path.isabs(entry):
            continue
        found = shutil.which(name, path=entry)
        if found and os.path.isabs(found):
            return found
    return None


def find_ruff_config(start_dir: Optional[str]) -> Optional[str]:
    """Return the ruff config file that governs ``start_dir``, or None.

    Mirrors ruff's own discovery: the nearest ``ruff.toml``, ``.ruff.toml``
    or ``pyproject.toml`` with a ``[tool.ruff`` table, walking up.
    """
    if not start_dir:
        return None
    directory = os.path.abspath(start_dir)
    while True:
        for name in RUFF_CONFIG_FILES:
            candidate = os.path.join(directory, name)
            if os.path.isfile(candidate):
                return candidate
        pyproject = os.path.join(directory, "pyproject.toml")
        try:
            with open(pyproject, encoding="utf-8", errors="replace") as f:
                if "[tool.ruff" in f.read():
                    return pyproject
        except OSError:
            pass
        parent = os.path.dirname(directory)
        if parent == directory:
            return None
        directory = parent


def severity_for_code(code: Optional[str]) -> "DiagnosticSeverity":
    """Only syntax errors and undefined names are errors; the rest warn."""
    if not code or code == "invalid-syntax" or code.startswith("E9") or code in _ERROR_CODES:
        return DiagnosticSeverity.ERROR
    return DiagnosticSeverity.WARNING


def _write_temp_source(source: str) -> str:
    """Write source to a temp .py file as UTF-8 and return its path.

    Unencodable characters (lone surrogates) are replaced rather than
    raising, so odd buffers still get analyzed. The file is removed if the
    write fails.
    """
    fd, path = tempfile.mkstemp(suffix=".py")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="replace", newline="") as f:
            f.write(source)
    except BaseException:
        os.unlink(path)
        raise
    return path


class DiagnosticSeverity(Enum):
    """Severity levels for diagnostics."""
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"
    HINT = "hint"


@dataclass
class Diagnostic:
    """Represents a diagnostic message (error, warning, etc.)."""
    line: int
    column: int
    end_line: int
    end_column: int
    message: str
    severity: DiagnosticSeverity
    code: str  # e.g., "E501", "F401"
    source: str  # e.g., "ruff", "pyflakes"


class DiagnosticAnalyzer:
    """Analyzes Python code for errors and warnings."""

    _ruff_path: Optional[str] = None
    _pyflakes_path: Optional[str] = None
    _async_worker = None

    def __init__(self):
        """Initialize the analyzer."""
        # Lookups only stat files: no subprocess runs at startup.
        self._ruff_path = find_tool("ruff")
        self._pyflakes_path = find_tool("pyflakes")
        self._ruff_available = self._ruff_path is not None
        self._pyflakes_available = self._pyflakes_path is not None

    @property
    def available(self) -> bool:
        """Check if any diagnostic tool is available."""
        return self._ruff_available or self._pyflakes_available

    def analyze(self, source: str, filepath: Optional[str] = None) -> List[Diagnostic]:
        """Analyze source code and return diagnostics.

        Args:
            source: Python source code
            filepath: Optional file path for context

        Returns:
            List of Diagnostic objects
        """
        if not is_python_path(filepath):
            return []
        if self._ruff_available:
            return self._analyze_with_ruff(source, filepath)
        elif self._pyflakes_available:
            return self._analyze_with_pyflakes(source, filepath)
        else:
            # Fallback to basic syntax check
            return self._analyze_syntax(source)

    def analyze_async(self, source: str, filepath: Optional[str],
                      callback: Callable[[List[Diagnostic]], None]) -> None:
        """Analyze code on the shared background thread.

        One analysis runs at a time; a call replaces an earlier one that has
        not started yet (the replaced call's callback never fires).

        Args:
            source: Python source code
            filepath: Optional file path
            callback: Called with results when analysis completes
        """
        # NOTE: callback runs on the worker thread; Tk callers must
        # marshal to the main thread (e.g. via widget.after).
        if self._async_worker is None:
            from idlenext.services.diagnostics.worker import DiagnosticsWorker
            self._async_worker = DiagnosticsWorker(self)
        self._async_worker.submit("async", None, source, filepath, callback)

    def _ruff_command(self, filepath: Optional[str]) -> Tuple[List[str], Optional[str]]:
        """Build the ruff command line and working directory.

        The source goes in on stdin with ``--stdin-filename`` so ruff finds the
        project's own configuration for that path. Without a project
        configuration (or for an unsaved buffer) only bug-class rules run.
        """
        cmd = [self._ruff_path or "ruff", "check", "--output-format=json", "--quiet"]
        cwd = None
        if filepath:
            absolute = os.path.abspath(filepath)
            directory = os.path.dirname(absolute)
            cwd = directory if os.path.isdir(directory) else None
            if find_ruff_config(directory) is None:
                cmd += ["--isolated", "--select", BUG_CLASS_RULES]
            cmd += ["--stdin-filename", absolute]
        else:
            cmd += ["--isolated", "--select", BUG_CLASS_RULES,
                    "--stdin-filename", "untitled.py"]
        cmd.append("-")
        return cmd, cwd

    def _analyze_with_ruff(self, source: str, filepath: Optional[str]) -> List[Diagnostic]:
        """Analyze using ruff."""
        diagnostics = []
        cmd, cwd = self._ruff_command(filepath)
        try:
            result = subprocess.run(
                cmd,
                # Lone surrogates cannot be encoded: replace them first
                input=source.encode("utf-8", errors="replace").decode("utf-8"),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                cwd=cwd,
                timeout=10,
            )
            if result.stdout.strip():
                for issue in json.loads(result.stdout):
                    code = issue.get("code") or ""
                    location = issue.get("location") or {}
                    end_location = issue.get("end_location") or location
                    row = location.get("row", 1)
                    col = location.get("column", 1)
                    diagnostics.append(Diagnostic(
                        line=row,
                        column=col,
                        end_line=end_location.get("row", row),
                        end_column=end_location.get("column", col),
                        message=issue.get("message", "Unknown error"),
                        severity=severity_for_code(code),
                        code=code,
                        source="ruff",
                    ))
            elif result.returncode not in (0, 1):
                logger.warning("ruff failed (exit %s): %s", result.returncode,
                               result.stderr[:300])
        except (subprocess.SubprocessError, json.JSONDecodeError, OSError, ValueError, TypeError):
            logger.warning("ruff analysis failed", exc_info=True)

        return diagnostics

    def _analyze_with_pyflakes(self, source: str, filepath: Optional[str]) -> List[Diagnostic]:
        """Analyze using pyflakes."""
        diagnostics = []

        try:
            temp_path = _write_temp_source(source)

            try:
                result = subprocess.run(
                    [self._pyflakes_path or "pyflakes", temp_path],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=10,
                )

                # Parse pyflakes output (format: "filename:line:col: message" or
                # "filename:line: message"). A syntax error is followed by the
                # offending source line, which does not match that format.
                lines = result.stdout.splitlines() + result.stderr.splitlines()
                for i, line in enumerate(lines):
                    m = _PYFLAKES_RE.match(line)
                    if not m or m.group("path") != temp_path:
                        continue
                    line_num = int(m.group("line"))
                    col = int(m.group("col") or 1)
                    msg = m.group("msg").strip()
                    followed_by_source = (i + 1 < len(lines)
                                          and not _PYFLAKES_RE.match(lines[i + 1]))
                    is_error = followed_by_source or msg.startswith("undefined name")
                    diagnostics.append(Diagnostic(
                        line=line_num,
                        column=col,
                        end_line=line_num,
                        end_column=col,
                        message=msg,
                        severity=(DiagnosticSeverity.ERROR if is_error
                                  else DiagnosticSeverity.WARNING),
                        code="",
                        source="pyflakes",
                    ))
                if not diagnostics and result.returncode not in (0, 1):
                    # The tool itself is broken (a stub whose module is
                    # missing, for example): fall back to the syntax check.
                    logger.warning("pyflakes failed (exit %s): %s", result.returncode,
                                   result.stderr[-300:])
                    return self._analyze_syntax(source)

            finally:
                os.unlink(temp_path)

        except (subprocess.SubprocessError, OSError, ValueError):
            logger.warning("pyflakes analysis failed", exc_info=True)

        return diagnostics

    def _analyze_syntax(self, source: str) -> List[Diagnostic]:
        """Basic syntax analysis using Python's compile."""
        diagnostics = []

        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                compile(source, "<string>", "exec")
        except (RecursionError, MemoryError):
            logger.warning("source too complex for syntax check")
        except ValueError as e:  # e.g. null bytes on older Pythons
            diagnostics.append(Diagnostic(
                line=1, column=1, end_line=1, end_column=2,
                message=str(e), severity=DiagnosticSeverity.ERROR,
                code="E999", source="python",
            ))
        except SyntaxError as e:
            diagnostics.append(Diagnostic(
                line=e.lineno or 1,
                column=e.offset or 1,
                end_line=e.lineno or 1,
                end_column=(e.offset or 1) + 1,
                message=e.msg or "Syntax error",
                severity=DiagnosticSeverity.ERROR,
                code="E999",
                source="python",
            ))

        return diagnostics

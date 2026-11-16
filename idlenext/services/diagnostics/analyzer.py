"""Diagnostic analyzer using ruff or pyflakes for error detection."""

import subprocess
import json
import logging
import re
import tempfile
import os
import warnings
from typing import List, Optional, Callable
from dataclasses import dataclass
from enum import Enum
import threading


logger = logging.getLogger(__name__)

# pyflakes: "path:line:col: message" or "path:line: message"
_PYFLAKES_RE = re.compile(r"^(?P<path>.+?):(?P<line>\d+):(?:(?P<col>\d+):)?\s*(?P<msg>.*)$")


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

    def __init__(self):
        """Initialize the analyzer."""
        self._ruff_available = self._check_tool("ruff")
        self._pyflakes_available = self._check_tool("pyflakes")

    def _check_tool(self, tool: str) -> bool:
        """Check if a tool is available."""
        try:
            subprocess.run([tool, "--version"], capture_output=True, timeout=5)
            return True
        except (subprocess.SubprocessError, OSError):
            return False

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
        if self._ruff_available:
            return self._analyze_with_ruff(source, filepath)
        elif self._pyflakes_available:
            return self._analyze_with_pyflakes(source, filepath)
        else:
            # Fallback to basic syntax check
            return self._analyze_syntax(source)

    def analyze_async(self, source: str, filepath: Optional[str],
                      callback: Callable[[List[Diagnostic]], None]) -> None:
        """Analyze code asynchronously.

        Args:
            source: Python source code
            filepath: Optional file path
            callback: Called with results when analysis completes
        """
        def worker():
            # NOTE: callback runs on this worker thread; Tk callers must
            # marshal to the main thread (e.g. via widget.after).
            try:
                results = self.analyze(source, filepath)
            except Exception:
                logger.exception("diagnostic analysis failed")
                results = []
            callback(results)

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()

    def _analyze_with_ruff(self, source: str, filepath: Optional[str]) -> List[Diagnostic]:
        """Analyze using ruff."""
        diagnostics = []

        try:
            temp_path = _write_temp_source(source)

            try:
                # Run ruff with JSON output
                result = subprocess.run(
                    ["ruff", "check", "--output-format=json", "--quiet", temp_path],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=10,
                )

                if result.stdout:
                    issues = json.loads(result.stdout)
                    for issue in issues:
                        severity = DiagnosticSeverity.ERROR
                        code = issue.get("code") or ""

                        # Determine severity from code
                        if code.startswith("W") or code.startswith("C"):
                            severity = DiagnosticSeverity.WARNING
                        elif code.startswith("I"):
                            severity = DiagnosticSeverity.INFO

                        location = issue.get("location", {})
                        end_location = issue.get("end_location", location)

                        diagnostics.append(Diagnostic(
                            line=location.get("row", 1),
                            column=location.get("column", 1),
                            end_line=end_location.get("row", location.get("row", 1)),
                            end_column=end_location.get("column", location.get("column", 1)),
                            message=issue.get("message", "Unknown error"),
                            severity=severity,
                            code=code,
                            source="ruff",
                        ))

            finally:
                os.unlink(temp_path)

        except (subprocess.SubprocessError, json.JSONDecodeError, OSError, ValueError):
            logger.warning("ruff analysis failed", exc_info=True)

        return diagnostics

    def _analyze_with_pyflakes(self, source: str, filepath: Optional[str]) -> List[Diagnostic]:
        """Analyze using pyflakes."""
        diagnostics = []

        try:
            temp_path = _write_temp_source(source)

            try:
                result = subprocess.run(
                    ["pyflakes", temp_path],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=10,
                )

                # Parse pyflakes output (format: "filename:line:col: message" or "filename:line: message")
                for line in result.stdout.splitlines() + result.stderr.splitlines():
                    m = _PYFLAKES_RE.match(line)
                    if not m or m.group("path") != temp_path:
                        continue
                    line_num = int(m.group("line"))
                    col = int(m.group("col") or 1)
                    diagnostics.append(Diagnostic(
                        line=line_num,
                        column=col,
                        end_line=line_num,
                        end_column=col,
                        message=m.group("msg").strip(),
                        severity=DiagnosticSeverity.WARNING,
                        code="",
                        source="pyflakes",
                    ))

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

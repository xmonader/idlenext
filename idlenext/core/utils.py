"""Utility functions for IdleNext."""

import codecs
import os
import re
import stat
import sys
import subprocess
import tempfile
from pathlib import Path
from typing import Optional, Tuple


def get_config_dir() -> Path:
    """Get the IdleNext configuration directory.

    Returns ~/.idlenext/ on all platforms, creating it if needed.
    """
    config_dir = Path.home() / ".idlenext"
    config_dir.mkdir(parents=True, exist_ok=True)
    return config_dir


def detect_python() -> Tuple[str, str]:
    """Detect the system Python interpreter.

    Returns:
        Tuple of (python_path, version_string)
    """
    python_path = sys.executable
    version = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    return python_path, version


def find_python_interpreters() -> list:
    """Find available Python interpreters on the system.

    Returns:
        List of (path, version) tuples for available Python installations.
    """
    interpreters = []

    # Current interpreter is always available
    interpreters.append(detect_python())

    # Common Python executable names to search
    python_names = ["python3", "python", "python3.12", "python3.11",
                    "python3.10", "python3.9", "python3.8"]

    seen_paths = {sys.executable}

    for name in python_names:
        try:
            # Use 'which' on Unix or 'where' on Windows
            if sys.platform == "win32":
                result = subprocess.run(
                    ["where", name],
                    capture_output=True,
                    text=True,
                    timeout=2
                )
            else:
                result = subprocess.run(
                    ["which", name],
                    capture_output=True,
                    text=True,
                    timeout=2
                )

            if result.returncode == 0:
                for path in result.stdout.strip().split('\n'):
                    path = path.strip()
                    if path and path not in seen_paths:
                        # Get version for this interpreter
                        version_result = subprocess.run(
                            [path, "--version"],
                            capture_output=True,
                            text=True,
                            timeout=2
                        )
                        if version_result.returncode == 0:
                            version = version_result.stdout.strip().replace("Python ", "")
                            interpreters.append((path, version))
                            seen_paths.add(path)
        except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
            continue

    return interpreters


def is_python_file(filepath: str) -> bool:
    """Check if a file is a Python file by extension."""
    return filepath.lower().endswith(('.py', '.pyw', '.pyi'))


def get_file_encoding(filepath: str) -> str:
    """Detect the encoding of a file from its BOM.

    Returns 'utf-8-sig' for a UTF-8 BOM, 'utf-16' for a UTF-16 BOM and
    'utf-8' otherwise (including unreadable files).
    """
    try:
        with open(filepath, 'rb') as f:
            head = f.read(4)
    except OSError:
        return 'utf-8'
    if head.startswith(codecs.BOM_UTF8):
        return 'utf-8-sig'
    if head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return 'utf-16'
    return 'utf-8'


def atomic_write_text(path, text: str, encoding: str = 'utf-8',
                      newline: Optional[str] = None) -> None:
    """Write text to path atomically (temp file in same dir + os.replace).

    A crash or full disk mid-write leaves the original file untouched.
    Symlinks are followed so the link itself is preserved, and the
    permissions of an existing file are kept.
    """
    target = os.path.realpath(os.fspath(path))
    directory = os.path.dirname(target) or '.'
    fd, tmp_path = tempfile.mkstemp(dir=directory, prefix='.idlenext-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding=encoding, newline=newline) as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.chmod(tmp_path, stat.S_IMODE(os.stat(target).st_mode))
        except FileNotFoundError:
            os.chmod(tmp_path, 0o666 & ~_current_umask())
        os.replace(tmp_path, target)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _current_umask() -> int:
    mask = os.umask(0)
    os.umask(mask)
    return mask


def normalize_line_endings(text: str) -> str:
    """Normalize line endings to Unix style (LF)."""
    return text.replace('\r\n', '\n').replace('\r', '\n')


def get_indent_string(use_tabs: bool = False, tab_width: int = 4) -> str:
    """Get the indentation string based on settings."""
    if use_tabs:
        return '\t'
    return ' ' * tab_width


def count_leading_whitespace(line: str) -> int:
    """Count the number of leading whitespace characters in a line."""
    return len(line) - len(line.lstrip())


def get_line_indent(line: str, tab_width: int = 4) -> int:
    """Get the visual indentation level of a line.

    Tabs are counted as tab_width spaces.
    """
    indent = 0
    for char in line:
        if char == ' ':
            indent += 1
        elif char == '\t':
            indent += tab_width
        else:
            break
    return indent


def _scan_code(line: str) -> Tuple[str, int]:
    """Return the line's code with string contents and comment removed.

    The second value is the bracket depth left open at the end of the line.
    Strings are tracked per line only (triple quotes closed on the same line
    are handled; a string continued onto the next line is cut at the line end).
    """
    out = []
    depth = 0
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == '#':
            break
        if ch in '"\'':
            quote = line[i:i + 3] if line[i:i + 3] == ch * 3 else ch
            i += len(quote)
            while i < n and not line.startswith(quote, i):
                i += 2 if line[i] == '\\' else 1
            i += len(quote)
            out.append('""')
            continue
        if ch in '([{':
            depth += 1
        elif ch in ')]}':
            depth = max(depth - 1, 0)
        out.append(ch)
        i += 1
    return ''.join(out), depth


def should_increase_indent(line: str) -> bool:
    """Check if the next line should have increased indentation.

    True when the code part of the line (strings and comment ignored) ends with
    a colon outside any open bracket, so `d = {1:` and `x = "a:"` do not count.
    """
    code, depth = _scan_code(line)
    return depth == 0 and code.rstrip().endswith(':')


def should_decrease_indent(line: str) -> bool:
    """Check if the line ends its block: return, break, continue, pass, raise.

    Only a whole keyword counts (`returns = []` and `pass_on()` do not), and a
    statement continued in an open bracket does not end the block yet.
    """
    code, depth = _scan_code(line)
    if depth:
        return False
    match = re.match(r'\s*(return|break|continue|pass|raise)(?![A-Za-z0-9_])', code)
    return match is not None


def next_line_indent(line: str, use_tabs: bool = False, tab_width: int = 4) -> str:
    """Indentation for the line after `line` (the text before the cursor)."""
    indent = line[:len(line) - len(line.lstrip(' \t'))]
    if should_increase_indent(line):
        return indent + get_indent_string(use_tabs, tab_width)
    if should_decrease_indent(line):
        if indent.endswith('\t'):
            return indent[:-1]
        spaces = len(indent) - len(indent.rstrip(' '))
        return indent[:len(indent) - min(spaces, spaces % tab_width or tab_width)]
    return indent

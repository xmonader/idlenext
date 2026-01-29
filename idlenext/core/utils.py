"""Utility functions for IdleNext."""

import os
import sys
import subprocess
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
    """Detect the encoding of a file.

    Currently returns 'utf-8' as default. Could be extended to detect
    encoding from file content or BOM.
    """
    # TODO: Implement proper encoding detection
    return 'utf-8'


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


def should_increase_indent(line: str) -> bool:
    """Check if the next line should have increased indentation.

    Returns True if line ends with a colon (after stripping comments).
    """
    # Remove comments
    if '#' in line:
        line = line[:line.index('#')]
    line = line.rstrip()
    return line.endswith(':')


def should_decrease_indent(line: str) -> bool:
    """Check if the current line should have decreased indentation.

    Returns True for keywords like 'return', 'break', 'continue', 'pass', 'raise'.
    """
    stripped = line.strip()
    decrease_keywords = ('return', 'break', 'continue', 'pass', 'raise')
    for keyword in decrease_keywords:
        if stripped.startswith(keyword):
            # Make sure it's the whole word
            rest = stripped[len(keyword):]
            if not rest or not rest[0].isalnum():
                return True
    return False

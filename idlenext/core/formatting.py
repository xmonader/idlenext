"""Pure text transforms behind the Format menu. No Tk here: each takes lines and returns lines."""

import re

_LEADING_WHITESPACE = re.compile(r"[ \t]*")


def strip_trailing_whitespace(lines: list[str]) -> list[str]:
    """Remove spaces and tabs at the end of every line, keeping the line ending."""
    result = []
    for line in lines:
        body = line.rstrip("\r\n")
        ending = line[len(body):]
        result.append(body.rstrip(" \t") + ending)
    return result


def tabify_lines(lines: list[str], tab_width: int) -> list[str]:
    """Convert each line's leading indentation to tabs plus leftover spaces."""
    result = []
    for line in lines:
        indent = _LEADING_WHITESPACE.match(line).group()
        width = len(indent.expandtabs(tab_width))
        tabs, spaces = divmod(width, tab_width)
        result.append("\t" * tabs + " " * spaces + line[len(indent):])
    return result


def untabify_lines(lines: list[str], tab_width: int) -> list[str]:
    """Expand every tab in each line to spaces up to the next tab stop."""
    return [line.expandtabs(tab_width) for line in lines]

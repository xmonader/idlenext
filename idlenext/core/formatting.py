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


FORMAT_WIDTH = 72  # IDLE's default maxformatwidth; IdleNext has no line-length setting


_INDENT = re.compile(r"[ \t]*")
_COMMENT_MARKER = re.compile(r"[ \t]*#*")


def _is_blank(line: str) -> bool:
    return not line.strip()


def _comment_header(line: str) -> str:
    """Leading whitespace and '#' characters: the marker that groups comment lines."""
    return _COMMENT_MARKER.match(line).group()


def _in_paragraph(line: str, header: str) -> bool:
    return _comment_header(line) == header and not _is_blank(line[len(header):])


def paragraph_span(lines: list[str], index: int) -> tuple[int, int] | None:
    """Return the half-open (start, end) of the paragraph at or after index.

    Blank lines before the paragraph are skipped. A paragraph is a run of
    lines with the same comment header (or the same indent) and no blank
    line between them. Returns None when only blank lines follow index.
    """
    count = len(lines)
    i = index
    while i < count and _is_blank(lines[i]):
        i += 1
    if i >= count:
        return None
    header = _comment_header(lines[i])
    end = i
    while end < count and _in_paragraph(lines[end], header):
        end += 1
    start = i
    while start > 0 and _in_paragraph(lines[start - 1], header):
        start -= 1
    return start, end


def _reflow_text(data: str, limit: int) -> str:
    """Greedy word wrap that keeps each paragraph's indent (port of IDLE's reformat_paragraph)."""
    lines = data.split("\n")
    i = 0
    n = len(lines)
    while i < n and _is_blank(lines[i]):
        i += 1
    if i >= n:
        return data
    indent1 = _INDENT.match(lines[i]).group()
    if i + 1 < n and not _is_blank(lines[i + 1]):
        indent2 = _INDENT.match(lines[i + 1]).group()
    else:
        indent2 = indent1
    new = lines[:i]
    partial = indent1
    while i < n and not _is_blank(lines[i]):
        words = re.split(r"(\s+)", lines[i])
        for j in range(0, len(words), 2):
            word = words[j]
            if not word:
                continue
            if len((partial + word).expandtabs()) > limit and partial != indent1:
                new.append(partial.rstrip())
                partial = indent2
            partial = partial + word + " "
            if j + 1 < len(words) and words[j + 1] != " ":
                partial = partial + " "
        i += 1
    new.append(partial.rstrip())
    new.extend(lines[i:])
    return "\n".join(new)


def format_block(lines: list[str], limit: int) -> list[str]:
    """Reflow the first paragraph of lines to limit columns; keep everything else as is.

    Leading blank lines are kept. The paragraph is the run of lines that share
    the first non-blank line's comment header. A header with a '#' makes the
    block a comment: the marker is removed, the text reflowed to the width left
    after it (at least 20 columns), and the marker put back on each line.
    """
    count = len(lines)
    i = 0
    while i < count and _is_blank(lines[i]):
        i += 1
    if i >= count:
        return list(lines)
    header = _comment_header(lines[i])
    end = i
    while end < count and _in_paragraph(lines[end], header):
        end += 1
    if "#" in header:
        width = max(limit - len(header), 20)
        body = "\n".join(line[len(header):] for line in lines[i:end])
        reflowed = [header + line for line in _reflow_text(body, width).split("\n")]
    else:
        reflowed = _reflow_text("\n".join(lines[i:end]), limit).split("\n")
    return list(lines[:i]) + reflowed + list(lines[end:])


def comment_lines(lines: list[str]) -> list[str]:
    """Put '# ' at the block's left column on every non-blank line."""
    code = [line for line in lines if not _is_blank(line)]
    if not code:
        return list(lines)
    column = min(len(_INDENT.match(line).group()) for line in code)
    return [line if _is_blank(line) else line[:column] + "# " + line[column:]
            for line in lines]


def uncomment_lines(lines: list[str]) -> list[str]:
    """Remove one '# ' or '#' that starts each line's code column."""
    result = []
    for line in lines:
        indent = len(_INDENT.match(line).group())
        rest = line[indent:]
        if rest.startswith("# "):
            result.append(line[:indent] + rest[2:])
        elif rest.startswith("#"):
            result.append(line[:indent] + rest[1:])
        else:
            result.append(line)
    return result

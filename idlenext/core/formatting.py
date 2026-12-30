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


# Separators are normalised to one space, or two where the source had anything
# else (two spaces after a sentence, a tab), as IDLE's reformat_paragraph does.
_WIDE_GAP = re.compile(r"(?: (?=\s)|[^\S ])\s*")


def _gap_after(line: str) -> str:
    return " " if line[len(line.rstrip()):] in ("", " ") else "  "


def _join_words(lines: list[str]) -> str:
    """The lines' words as one string, each gap one or two spaces."""
    text = " ".join(map(str.lstrip, lines))
    if " ".join(text.split()) == text:  # the usual text needs no rewriting
        return text
    text = "".join([line.strip() + _gap_after(line) for line in lines])
    return _WIDE_GAP.sub("  ", text)


def _line_pattern(width: int) -> re.Pattern:
    """Match the next output line: as many whole words as fit in width, at least one."""
    if width < 3:
        return re.compile(r"\S+")
    return re.compile(r"\S(?:.{0,%d}\S)?(?!\S)|\S+" % (width - 2))


def _reflow(lines: list[str], limit: int) -> list[str]:
    """Greedy word wrap of one paragraph that keeps its indents (as IDLE does).

    The wrapping is done by regular expressions over the whole paragraph, not
    word by word in Python, so a 200,000 line selection stays quick.
    """
    indent1 = _INDENT.match(lines[0]).group()
    indent2 = _INDENT.match(lines[1]).group() if len(lines) > 1 else indent1
    text = _join_words(lines)
    first = _line_pattern(limit - len(indent1.expandtabs())).match(text)
    rest = _line_pattern(limit - len(indent2.expandtabs())).findall(text, first.end())
    return [indent1 + first.group()] + [indent2 + line for line in rest]


def _paragraph_end(lines: list[str], start: int, header: str) -> int:
    """One past the last line of the paragraph with this header that begins at start."""
    # The header is greedy, so what follows it may not extend it.
    guard = "(?!#)" if header.endswith("#") else "(?![ \t#])"
    outsider = re.compile(
        rf"^(?!{re.escape(header)}{guard}[^\S\n]*\S)", re.MULTILINE)
    text = "\n".join(lines[start:]) + "\n"
    found = outsider.search(text)
    return start + text.count("\n", 0, found.start())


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
    end = _paragraph_end(lines, i, header)
    if end == i:  # a bare '#' line: there is nothing to reflow
        return list(lines)
    if "#" in header:
        width = max(limit - len(header), 20)
        body = [line[len(header):] for line in lines[i:end]]
        reflowed = [header + line for line in _reflow(body, width)]
    else:
        reflowed = _reflow(lines[i:end], limit)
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
    """Remove one '##' (IDLE's marker), '# ' or '#' at each line's code column."""
    result = []
    for line in lines:
        indent = len(_INDENT.match(line).group())
        rest = line[indent:]
        if rest.startswith(("##", "# ")):
            result.append(line[:indent] + rest[2:])
        elif rest.startswith("#"):
            result.append(line[:indent] + rest[1:])
        else:
            result.append(line)
    return result

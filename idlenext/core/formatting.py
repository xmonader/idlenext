"""Pure text transforms behind the Format menu. No Tk here: each takes lines and returns lines."""


def strip_trailing_whitespace(lines: list[str]) -> list[str]:
    """Remove spaces and tabs at the end of every line, keeping the line ending."""
    result = []
    for line in lines:
        body = line.rstrip("\r\n")
        ending = line[len(body):]
        result.append(body.rstrip(" \t") + ending)
    return result

"""When a buffer is too big for the full editor features.

Syntax highlighting of the whole text, the symbol outline, the minimap, live
diagnostics and completion all cost time or memory in proportion to the size
of the file (measured: about 90 s CPU and 2.4 GB for a 12 MB, 200,000 line
file). Above these limits the editor switches them off and says so.
"""

from typing import Optional

# Characters in the buffer.
MAX_FEATURE_CHARS = 1_500_000
# Lines in the buffer.
MAX_FEATURE_LINES = 30_000
# Characters in the longest line (minified or generated data).
MAX_FEATURE_LINE_CHARS = 20_000


def plain_mode_reason(text: str) -> Optional[str]:
    """Why ``text`` is too big for the full features, or None when it is not.

    The message is meant for the status bar and the outline panel.
    """
    size = len(text)
    lines = text.count("\n") + 1
    if size > MAX_FEATURE_CHARS:
        return _message(f"{size / 1_000_000:.1f} MB", lines)
    if lines > MAX_FEATURE_LINES:
        return _message(f"{lines:,} lines", lines)
    # Only files under MAX_FEATURE_CHARS get here, so this scan stays cheap.
    if max(map(len, text.split("\n"))) > MAX_FEATURE_LINE_CHARS:
        return _message("a very long line", lines)
    return None


def _message(what: str, lines: int) -> str:
    return (f"Large file ({what}, {lines:,} lines): highlighting covers only the lines "
            "on screen; outline, minimap, live diagnostics and completion are off")

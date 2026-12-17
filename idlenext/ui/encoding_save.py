"""Writing an editor's text to disk in the right encoding."""

import logging
import os
from tkinter import messagebox

from idlenext.core import textio
from idlenext.core.utils import atomic_write_text

logger = logging.getLogger(__name__)


def _rewrite_cookie_line(editor, encoding: str) -> None:
    """Make the buffer's coding cookie name ``encoding`` (one line replaced)."""
    text = editor.get_text()
    line = textio.cookie_line_number(text)
    if line is None:
        return
    new_line = textio.set_cookie(text, encoding).split('\n')[line - 1]
    editor.text.delete(f"{line}.0", f"{line}.end")
    editor.text.insert(f"{line}.0", new_line)


def write_editor_text(editor, filepath: str, interactive: bool = True) -> bool:
    """Write the buffer to ``filepath``; False when the user or an error stopped it.

    Raises OSError and friends for real I/O failures. When the text cannot be
    encoded, offers to save as UTF-8 and rewrites the coding cookie to match.
    """
    newline = getattr(editor, 'file_newline', '\n')
    file_encoding = getattr(editor, 'file_encoding', 'utf-8')
    cookie = getattr(editor, 'coding_cookie', None)
    text = textio.text_for_save(editor.get_text(), newline)
    encoding = textio.encoding_for_save(text, file_encoding, cookie)
    try:
        atomic_write_text(filepath, text, encoding=encoding, newline=newline)
    except UnicodeEncodeError as e:
        if not interactive:
            logger.warning("not auto-saving %s: cannot encode as %s: %s", filepath, encoding, e)
            return False
        name = os.path.basename(filepath)
        if not messagebox.askyesno(
                "Encoding",
                f"{name} contains characters that cannot be saved as {encoding} "
                f"({e.reason} at position {e.start}).\n\n"
                "Save it as UTF-8 instead? A coding cookie in the file is updated to match."):
            return False
        encoding = 'utf-8'
        _rewrite_cookie_line(editor, encoding)
        text = textio.text_for_save(editor.get_text(), newline)
        atomic_write_text(filepath, text, encoding=encoding, newline=newline)
    editor.file_encoding = encoding
    editor.coding_cookie = textio.find_cookie(text)
    return True

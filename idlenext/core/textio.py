"""Reading text files: encoding detection, newline style and disk identity."""

import os
from dataclasses import dataclass
from typing import Optional

from idlenext.core.filestamp import FileStamp, stamp_for
from idlenext.core.utils import get_file_encoding


@dataclass
class LoadedText:
    text: str  # always LF newlines
    encoding: str
    newline: str
    stamp: FileStamp
    warning: Optional[str] = None


def read_text_file(filepath: str) -> LoadedText:
    """Read a file; return its text with LF newlines plus how to write it back.

    Detects a BOM, falls back to Latin-1 (lossless) for non-UTF-8 bytes.
    Raises OSError when the file cannot be read.
    """
    st = os.stat(filepath)
    with open(filepath, 'rb') as f:
        raw = f.read()
    encoding = get_file_encoding(filepath)
    warning = None
    try:
        text = raw.decode(encoding)
    except UnicodeDecodeError:
        encoding = 'latin-1'
        text = raw.decode(encoding)
        warning = (f"{os.path.basename(filepath)} is not valid UTF-8.\n"
                   "It was opened as Latin-1 and will be saved back as Latin-1.")
    if '\r\n' in text:
        newline = '\r\n'
    elif '\n' not in text and '\r' in text:
        newline = '\r'
    else:
        newline = '\n'
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    return LoadedText(text, encoding, newline, stamp_for(st, raw), warning)

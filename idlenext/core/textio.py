"""Reading and encoding text files: BOM, PEP 263 cookie, newline style, disk identity."""

import codecs
import os
import re
from dataclasses import dataclass
from typing import Optional

from idlenext.core.filestamp import FileStamp, stamp_for
from idlenext.core.utils import get_file_encoding

_COOKIE_RE = re.compile(r'^[ \t\f]*#.*?coding[:=][ \t]*([-\w.]+)', re.ASCII)
_COOKIE_NAME_RE = re.compile(r'(coding[:=][ \t]*)([-\w.]+)', re.ASCII)
_BLANK_OR_COMMENT_RE = re.compile(r'^[ \t\f]*(?:[#\r\n]|$)', re.ASCII)


@dataclass
class LoadedText:
    text: str  # always LF newlines
    encoding: str
    newline: str
    stamp: FileStamp
    warning: Optional[str] = None
    cookie: Optional[str] = None  # coding cookie found in the file, as written
    mixed_newlines: bool = False  # the file used both CRLF and LF endings


_CRLF_RE = re.compile(r'\r+\n')


def split_newlines(raw_text: str):
    """(buffer text, newline style, mixed) for text as read from a file.

    A line ending is ``\\r\\n``, ``\\n``, or ``\\r`` when the whole file has
    no other ending. Any other ``\\r`` is content and stays in the buffer so a
    save writes it back. Extra ``\\r`` characters in front of ``\\r\\n`` are
    folded into the ending: the buffer cannot hold ``\\r\\n`` without it
    being read as an ending again.
    """
    crlf = len(_CRLF_RE.findall(raw_text))
    lf = raw_text.count('\n') - crlf
    if crlf == 0 and lf == 0 and '\r' in raw_text:
        return raw_text.replace('\r', '\n'), '\r', False
    newline = '\r\n' if crlf > lf else '\n'
    return _CRLF_RE.sub('\n', raw_text), newline, crlf > 0 and lf > 0


def text_for_save(text: str, newline: str) -> str:
    """The buffer text with any ``\\r\\n`` removed, ready for newline translation.

    The editor never lets ``\\r\\n`` into the buffer, but a stray one would be
    written as ``\\r\\r\\n`` in a CRLF file. In a CR file every ``\\r`` left is an
    ending.
    """
    text = _CRLF_RE.sub('\n', text)
    return text.replace('\r', '\n') if newline == '\r' else text


def _cookie_line_index(first_lines: list) -> Optional[int]:
    """Index (0 or 1) of the line holding the PEP 263 cookie, or None."""
    for i, line in enumerate(first_lines[:2]):
        if _COOKIE_RE.match(line):
            return i
        if i == 0 and not _BLANK_OR_COMMENT_RE.match(line):
            return None  # the second line only counts after a comment or blank line
    return None


def find_cookie(text: str) -> Optional[str]:
    """The coding name declared in the first two lines of ``text``, as written."""
    lines = text.split('\n', 2)[:2]
    i = _cookie_line_index(lines)
    return _COOKIE_RE.match(lines[i]).group(1) if i is not None else None


def normalize_encoding(name: str) -> Optional[str]:
    """Canonical codec name, or None when ``name`` is not a usable text encoding."""
    try:
        info = codecs.lookup(name)
        ''.encode(name)  # raises LookupError for codecs that are not text encodings
    except LookupError:
        return None
    return info.name


def set_cookie(text: str, encoding: str) -> str:
    """Return ``text`` with its coding cookie (if any) naming ``encoding``."""
    lines = text.split('\n')
    i = _cookie_line_index(lines)
    if i is None:
        return text
    lines[i] = _COOKIE_NAME_RE.sub(lambda m: m.group(1) + encoding, lines[i], count=1)
    return '\n'.join(lines)


def cookie_line_number(text: str) -> Optional[int]:
    """1-based line of the coding cookie in ``text``, or None."""
    i = _cookie_line_index(text.split('\n', 2)[:2])
    return None if i is None else i + 1


def encoding_for_save(text: str, file_encoding: str, loaded_cookie: Optional[str]) -> str:
    """Encoding to write ``text`` with.

    The encoding the file was read with stays in force unless the user
    edited the cookie in the buffer to name a different valid encoding.
    A BOM-detected encoding (UTF-8 with BOM, UTF-16) always wins over a
    cookie that names the same family.
    """
    now = find_cookie(text)
    if now is None or now == loaded_cookie:
        return file_encoding
    wanted = normalize_encoding(now)
    if wanted is None:
        return file_encoding  # unusable cookie: keep what we have
    if file_encoding == 'utf-8-sig' and wanted == 'utf-8':
        return file_encoding
    if file_encoding == 'utf-16' and wanted.startswith('utf-16'):
        return file_encoding
    return wanted


def _decode(raw: bytes, name: str, display: str):
    """(text, encoding, warning) for a file that declares ``name`` as its cookie."""
    encoding = normalize_encoding(name)
    if encoding is None:
        problem = f"declares an unknown encoding '{name}'"
    else:
        try:
            return raw.decode(encoding), encoding, None
        except (UnicodeDecodeError, LookupError):
            problem = f"declares {name} but is not valid {name}"
    try:
        return raw.decode('utf-8'), 'utf-8', f"{display} {problem}.\nIt was opened as UTF-8."
    except UnicodeDecodeError:
        return (raw.decode('latin-1'), 'latin-1',
                f"{display} {problem}.\nIt was opened as Latin-1 and will be saved back as Latin-1.")


def read_text_file(filepath: str) -> LoadedText:
    """Read a file; return its text with LF newlines plus how to write it back.

    A BOM decides first, then a PEP 263 coding cookie, then UTF-8, then
    Latin-1 (lossless). A wrong or unknown cookie falls back with a warning.
    Raises OSError when the file cannot be read.
    """
    st = os.stat(filepath)
    with open(filepath, 'rb') as f:
        raw = f.read()
    display = os.path.basename(filepath)
    bom = get_file_encoding(filepath)
    warning = None
    if bom != 'utf-8':
        try:
            text, encoding = raw.decode(bom), bom
        except UnicodeDecodeError:
            text, encoding = raw.decode('latin-1'), 'latin-1'
            warning = (f"{display} has a byte order mark but is not valid {bom}.\n"
                       "It was opened as Latin-1 and will be saved back as Latin-1.")
    elif (declared := find_cookie(raw[:400].decode('latin-1'))) is not None:
        text, encoding, warning = _decode(raw, declared, display)
    else:
        try:
            text, encoding = raw.decode('utf-8'), 'utf-8'
        except UnicodeDecodeError:
            text, encoding = raw.decode('latin-1'), 'latin-1'
            warning = (f"{display} is not valid UTF-8.\n"
                       "It was opened as Latin-1 and will be saved back as Latin-1.")
    text, newline, mixed = split_newlines(text)
    return LoadedText(text, encoding, newline, stamp_for(st, raw), warning, find_cookie(text), mixed)

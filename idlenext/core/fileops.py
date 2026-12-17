"""Safe creation and renaming of files and folders for the Explorer.

Nothing here replaces or deletes an existing file. Callers validate a name
first (``validate_name``) and then call ``create_file``, ``create_folder`` or
``rename_path``, which re-check the target atomically where the platform allows.
"""

import ctypes
import errno
import os
import sys
from dataclasses import dataclass
from typing import Optional

MAX_NAME_BYTES = 255


class FileOpError(Exception):
    """An operation was refused or failed; ``str(e)`` is fit to show the user."""


@dataclass(frozen=True)
class NameCheck:
    """Result of checking a proposed name. ``error`` blocks, ``warning`` asks."""

    error: Optional[str] = None
    warning: Optional[str] = None


def validate_name(name: str, directory: str, current: Optional[str] = None) -> NameCheck:
    """Check ``name`` as a new entry of ``directory``.

    ``current`` is the full path of the entry being renamed. Its own name (and
    a case-only change of it on a case-insensitive file system) is not a clash.
    """
    if not name or not name.strip():
        return NameCheck(error="The name cannot be empty.")
    if name in (".", ".."):
        return NameCheck(error=f'"{name}" is not a valid name.')
    if "\0" in name:
        return NameCheck(error="The name cannot contain a NUL character.")
    if "/" in name or os.sep in name or (os.altsep and os.altsep in name):
        return NameCheck(error="The name cannot contain a path separator.")
    try:
        too_long = len(os.fsencode(name)) > MAX_NAME_BYTES
    except UnicodeEncodeError:
        return NameCheck(error="The name cannot be encoded for this file system.")
    if too_long:
        return NameCheck(error=f"The name is longer than {MAX_NAME_BYTES} bytes.")
    target = os.path.join(directory, name)
    if os.path.lexists(target) and not _is_same_entry(current, target):
        return NameCheck(error=f'"{name}" already exists in this folder.')
    if name != name.rstrip(" ."):
        return NameCheck(warning="Names ending in a space or a dot are not allowed "
                                 "on some systems and are easy to mistype.")
    return NameCheck()


def _is_same_entry(current: Optional[str], target: str) -> bool:
    """True when ``target`` is ``current`` itself (a case-only spelling change)."""
    if current is None:
        return False
    if os.path.dirname(current) != os.path.dirname(target):
        return False
    if os.path.basename(current).casefold() != os.path.basename(target).casefold():
        return False
    try:
        return os.path.samestat(os.lstat(current), os.lstat(target))
    except OSError:
        return False


def _explain(error: OSError, what: str) -> FileOpError:
    if isinstance(error, PermissionError):
        return FileOpError(f"Permission denied: {what}.")
    if error.errno == errno.ENOSPC:
        return FileOpError(f"The disk is full: {what}.")
    if error.errno == errno.EROFS:
        return FileOpError(f"The file system is read-only: {what}.")
    if error.errno == errno.EDQUOT:
        return FileOpError(f"The disk quota is exceeded: {what}.")
    return FileOpError(f"{what}: {error.strerror or error}.")


def create_file(directory: str, name: str) -> str:
    """Create an empty file; fail if the name is taken. Returns its path."""
    path = os.path.join(directory, name)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
    except FileExistsError:
        raise FileOpError(f'"{name}" already exists in this folder.') from None
    except OSError as e:
        raise _explain(e, f'Could not create "{name}"') from e
    os.close(fd)
    return path


def create_folder(directory: str, name: str) -> str:
    """Create a folder; fail if the name is taken. Returns its path."""
    path = os.path.join(directory, name)
    try:
        os.mkdir(path)
    except FileExistsError:
        raise FileOpError(f'"{name}" already exists in this folder.') from None
    except OSError as e:
        raise _explain(e, f'Could not create "{name}"') from e
    return path


_RENAME_NOREPLACE = 1
_renameat2 = None
if sys.platform.startswith("linux"):
    try:
        _libc = ctypes.CDLL(None, use_errno=True)
        _renameat2 = _libc.renameat2
        _renameat2.argtypes = [ctypes.c_int, ctypes.c_char_p,
                               ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        _renameat2.restype = ctypes.c_int
    except (OSError, AttributeError):
        _renameat2 = None

_AT_FDCWD = -100


def _rename_no_replace(old: str, new: str) -> bool:
    """Rename without replacing. False when the kernel or file system cannot."""
    if _renameat2 is None:
        return False
    rc = _renameat2(_AT_FDCWD, os.fsencode(old), _AT_FDCWD, os.fsencode(new),
                    _RENAME_NOREPLACE)
    if rc == 0:
        return True
    err = ctypes.get_errno()
    if err in (errno.EINVAL, errno.ENOSYS, errno.ENOTSUP):
        return False
    raise OSError(err, os.strerror(err), new)


def rename_path(old: str, new_name: str) -> str:
    """Rename ``old`` within its folder to ``new_name``; never replace anything.

    Returns the new path. A case-only change is allowed on case-insensitive
    file systems, where the target "exists" because it is the source itself.
    """
    new = os.path.join(os.path.dirname(old), new_name)
    if new == old:
        return old
    if not os.path.lexists(old):
        raise FileOpError(f'"{os.path.basename(old)}" no longer exists.')
    name = os.path.basename(old)
    try:
        if os.path.lexists(new):
            if not _is_same_entry(old, new):
                raise FileOpError(f'"{new_name}" already exists in this folder.')
            os.rename(old, new)  # same entry: nothing can be replaced
            return new
        if not _rename_no_replace(old, new):
            # No atomic no-replace rename here: the check above is the guard
            os.rename(old, new)
    except FileExistsError:
        raise FileOpError(f'"{new_name}" already exists in this folder.') from None
    except OSError as e:
        raise _explain(e, f'Could not rename "{name}"') from e
    return new

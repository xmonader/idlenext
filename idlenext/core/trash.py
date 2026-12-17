"""Move files to the trash following the freedesktop.org Trash specification.

Only the standard library is used. A file on the same file system as the home
trash goes to ``$XDG_DATA_HOME/Trash``. A file on another file system goes to
the per-mount trash (``$topdir/.Trash/$uid`` or ``$topdir/.Trash-$uid``). When
neither is possible, or the platform has no such trash, ``TrashError`` is
raised: this module never deletes anything permanently and never copies a file
across file systems.
"""

import errno
import os
import stat
import sys
import time
from dataclasses import dataclass
from typing import Optional
from urllib.parse import quote


class TrashError(Exception):
    """The item could not be trashed; ``str(e)`` is fit to show the user."""


@dataclass(frozen=True)
class Trashed:
    """Where a trashed item went."""

    trash_dir: str
    stored_path: str
    info_path: str


def supported() -> bool:
    """The freedesktop trash is the trash on Linux and the BSDs only."""
    return sys.platform.startswith(("linux", "freebsd", "openbsd", "netbsd", "dragonfly"))


def home_trash_dir() -> str:
    data_home = os.environ.get("XDG_DATA_HOME", "")
    if not data_home or not os.path.isabs(data_home):
        data_home = os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(data_home, "Trash")


def _make_private_dir(path: str) -> None:
    """Create ``path`` (and missing parents) with mode 0700 for the last level."""
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    try:
        os.mkdir(path, 0o700)
    except FileExistsError:
        pass
    st = os.lstat(path)
    if not stat.S_ISDIR(st.st_mode):
        raise TrashError(f"{path} is not a folder, so it cannot be used as a trash.")


def _ensure_trash_dir(trash: str) -> None:
    _make_private_dir(trash)
    for sub in ("files", "info"):
        _make_private_dir(os.path.join(trash, sub))


def find_topdir(path: str) -> str:
    """The mount point containing ``path`` (its parent folder is resolved, not the item)."""
    current = os.path.realpath(os.path.dirname(path))
    dev = os.lstat(current).st_dev
    while not os.path.ismount(current):
        parent = os.path.dirname(current)
        if parent == current or os.lstat(parent).st_dev != dev:
            break
        current = parent
    return current


def _mount_trash_dir(topdir: str, uid: int) -> str:
    """The trash folder for a mount: shared ``.Trash/$uid`` if valid, else ``.Trash-$uid``."""
    shared = os.path.join(topdir, ".Trash")
    try:
        st = os.lstat(shared)
    except OSError:
        st = None
    if st is not None and stat.S_ISDIR(st.st_mode) and st.st_mode & stat.S_ISVTX:
        candidate = os.path.join(shared, str(uid))
        try:
            _ensure_trash_dir(candidate)
            if os.lstat(candidate).st_uid == uid:
                return candidate
        except (OSError, TrashError):
            pass  # fall through to the per-user folder
    own = os.path.join(topdir, f".Trash-{uid}")
    try:
        _ensure_trash_dir(own)
        st = os.lstat(own)
    except OSError as e:
        raise TrashError(
            f"Cannot create a trash folder on this file system ({topdir}): "
            f"{e.strerror or e}.") from e
    if st.st_uid != uid or not stat.S_ISDIR(st.st_mode):
        raise TrashError(f"{own} exists but belongs to another user.")
    return own


def _home_device(trash: str) -> int:
    return os.lstat(trash).st_dev


def _encode_path(path: str) -> str:
    return quote(os.fsencode(path), safe="/")


def _write_info(info_dir: str, base: str, recorded_path: str):
    """Create ``info/<name>.trashinfo`` exclusively, trying numbered names on a clash.

    Returns (name used in files/, path of the info file).
    """
    content = ("[Trash Info]\n"
               f"Path={_encode_path(recorded_path)}\n"
               f"DeletionDate={time.strftime('%Y-%m-%dT%H:%M:%S')}\n")
    files_dir = os.path.join(os.path.dirname(info_dir), "files")
    for attempt in range(1, 10000):
        name = base if attempt == 1 else f"{base}.{attempt}"
        info_path = os.path.join(info_dir, name + ".trashinfo")
        if os.path.lexists(os.path.join(files_dir, name)):
            continue
        try:
            fd = os.open(info_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue
        try:
            with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as f:
                f.write(content)
        except OSError:
            _unlink_quietly(info_path)
            raise
        return name, info_path
    raise TrashError("Could not find a free name in the trash.")


def _unlink_quietly(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


def trash(path: str) -> Trashed:
    """Move ``path`` (a file, folder or symlink; a symlink moves as the link) to the trash."""
    if not supported():
        raise TrashError("Moving to the trash is not supported on this system. "
                         "Nothing was deleted.")
    path = os.path.abspath(path)
    try:
        item = os.lstat(path)
    except FileNotFoundError:
        raise TrashError(f'"{os.path.basename(path)}" no longer exists.') from None
    except OSError as e:
        raise TrashError(f'Cannot read "{os.path.basename(path)}": {e.strerror or e}.') from e
    real_parent = os.path.realpath(os.path.dirname(path))
    real_path = os.path.join(real_parent, os.path.basename(path))

    uid = os.getuid()
    home = home_trash_dir()
    try:
        _ensure_trash_dir(home)
        home_ok = True
    except (OSError, TrashError):
        home_ok = False
    if home_ok and _home_device(home) == item.st_dev:
        trash_dir, recorded = home, real_path
    else:
        topdir = find_topdir(path)
        trash_dir = _mount_trash_dir(topdir, uid)
        recorded = os.path.relpath(real_path, topdir)
    return _move_into(trash_dir, path, recorded)


def _move_into(trash_dir: str, path: str, recorded: str) -> Trashed:
    base = os.path.basename(path)
    info_dir = os.path.join(trash_dir, "info")
    try:
        name, info_path = _write_info(info_dir, base, recorded)
    except OSError as e:
        raise TrashError(f'Could not write the trash record for "{base}": '
                         f"{e.strerror or e}.") from e
    stored = os.path.join(trash_dir, "files", name)
    try:
        os.rename(path, stored)
    except OSError as e:
        _unlink_quietly(info_path)
        if e.errno == errno.EXDEV:
            raise TrashError(f'"{base}" is on a different file system than the trash. '
                             "Nothing was deleted.") from e
        if isinstance(e, PermissionError):
            raise TrashError(f'Permission denied: cannot move "{base}" to the trash.') from e
        raise TrashError(f'Could not move "{base}" to the trash: {e.strerror or e}.') from e
    return Trashed(trash_dir, stored, info_path)


def count_items(path: str, limit: int = 100000) -> Optional[int]:
    """Number of files and folders under ``path`` (symlinks not followed); None past ``limit``."""
    total = 0
    stack = [path]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    total += 1
                    if total > limit:
                        return None
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(entry.path)
        except OSError:
            continue
    return total

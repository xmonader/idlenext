"""Identity of a file on disk, used to notice changes made by other programs."""

import hashlib
import logging
import os
from dataclasses import dataclass
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

SAME = "same"
CHANGED = "changed"
DELETED = "deleted"
UNKNOWN = "unknown"


@dataclass(frozen=True)
class FileStamp:
    """Modification time, size and content digest of a file at one moment.

    mtime and size are the cheap check. The digest decides when they differ,
    so a program that only touches a file does not count as a change.
    """

    mtime_ns: int
    size: int
    digest: str


def digest_of(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def stamp_for(stat_result: os.stat_result, raw: bytes) -> FileStamp:
    """Build a stamp from a stat taken before reading and the bytes read."""
    return FileStamp(stat_result.st_mtime_ns, stat_result.st_size, digest_of(raw))


def stamp_path(path) -> Optional[FileStamp]:
    """Stamp the file at ``path`` as it is now; None if it cannot be read."""
    try:
        st = os.stat(path)
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        logger.debug("cannot stamp %s: %s", path, e)
        return None
    return stamp_for(st, raw)


def compare(path, stamp: Optional[FileStamp]) -> Tuple[str, Optional[FileStamp]]:
    """Compare the file at ``path`` with ``stamp``.

    Returns (status, current). ``current`` is the stamp of the file as it is
    now (None when deleted or unreadable). When only the mtime moved and the
    content is the same, the status is SAME and ``current`` carries the new
    mtime so the caller can adopt it.
    """
    if stamp is None:
        return UNKNOWN, None
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return DELETED, None
    except OSError as e:
        logger.warning("cannot stat %s: %s", path, e)
        return UNKNOWN, None
    if st.st_mtime_ns == stamp.mtime_ns and st.st_size == stamp.size:
        return SAME, stamp
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return DELETED, None
    except OSError as e:
        logger.warning("cannot read %s: %s", path, e)
        return UNKNOWN, None
    current = stamp_for(st, raw)
    if current.digest == stamp.digest:
        return SAME, current
    return CHANGED, current

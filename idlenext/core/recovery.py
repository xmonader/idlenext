"""Crash-recovery copies of unsaved buffers.

Each running IdleNext instance owns the files named ``<instance>.<key>.json``
in the recovery directory and holds an exclusive flock on ``<instance>.lock``
for as long as it lives. The kernel drops the lock when the process dies, so
a lock that can be taken means the instance is gone and its copies are
leftovers. A live instance's files are never listed, claimed or deleted.
"""

import fcntl
import json
import logging
import os
import re
import secrets
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from idlenext.core.utils import get_config_dir

logger = logging.getLogger(__name__)

_STALE_TMP_SECONDS = 3600
_KEY_RE = re.compile(r'^[\w-]+$')


def _lock_path(directory: Path, instance: str) -> Path:
    return directory / f"{instance}.lock"


def _try_lock(path: Path) -> Optional[int]:
    """Open ``path`` and take an exclusive lock; None if another process holds it."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


@dataclass
class Orphan:
    """Recovery copies left behind by an instance that is no longer running."""

    instance: str
    directory: Path
    files: List[Tuple[Path, dict]] = field(default_factory=list)
    _fd: Optional[int] = None

    def discard(self) -> None:
        """Delete the copies and the dead instance's lock file."""
        for path, _ in self.files:
            _unlink(path)
        _unlink(_lock_path(self.directory, self.instance))
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError as e:
        logger.warning("could not remove recovery file %s: %s", path, e)


class RecoveryStore:
    """Private on-disk store of recovery copies for one running instance."""

    def __init__(self, directory: Optional[Path] = None) -> None:
        self.directory = Path(directory) if directory else get_config_dir() / "recovery"
        self.instance = f"{os.getpid()}-{secrets.token_hex(4)}"
        self._lock_fd: Optional[int] = None
        self._keys: Dict[str, Path] = {}

    def _prepare(self) -> None:
        """Create the private directory and take this instance's lock."""
        self.directory.mkdir(parents=True, exist_ok=True)
        os.chmod(self.directory, 0o700)
        if self._lock_fd is None:
            fd = _try_lock(_lock_path(self.directory, self.instance))
            if fd is None:
                raise OSError("recovery lock for this instance is already held")
            self._lock_fd = fd

    def _file_for(self, key: str) -> Path:
        if not _KEY_RE.match(key):
            raise ValueError(f"invalid recovery key {key!r}")
        return self.directory / f"{self.instance}.{key}.json"

    def has(self, key: str) -> bool:
        return key in self._keys

    def write(self, key: str, record: dict) -> None:
        """Atomically write the copy for ``key``. Raises OSError (e.g. disk full)."""
        target = self._file_for(key)
        self._prepare()
        payload = json.dumps({"version": 1, "saved_at": time.time(), **record})
        fd, tmp = tempfile.mkstemp(dir=self.directory, prefix=".rec-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:  # mkstemp makes it 0600
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, target)
        except BaseException:
            _unlink(Path(tmp))
            raise
        self._keys[key] = target

    def remove(self, key: str) -> None:
        path = self._keys.pop(key, None)
        if path is not None:
            _unlink(path)

    def close(self) -> None:
        """Clean exit: delete this instance's copies and release its lock."""
        for key in list(self._keys):
            self.remove(key)
        self.release()
        _unlink(_lock_path(self.directory, self.instance))

    def release(self) -> None:
        """Drop the lock but keep the copies, as a crash would."""
        if self._lock_fd is not None:
            os.close(self._lock_fd)
            self._lock_fd = None

    def claim_orphans(self) -> List[Orphan]:
        """Claim copies of instances that are gone; live instances are skipped.

        The caller owns the returned orphans until ``discard()``: no other
        starting instance can claim them meanwhile.
        """
        if not self.directory.is_dir():
            return []
        by_instance: Dict[str, List[Path]] = {}
        for entry in self.directory.iterdir():
            name = entry.name
            if name.startswith(".rec-") and name.endswith(".tmp"):
                try:
                    if time.time() - entry.stat().st_mtime > _STALE_TMP_SECONDS:
                        _unlink(entry)
                except OSError:
                    pass
            elif name.endswith(".json") and "." in name[:-5]:
                by_instance.setdefault(name.split(".", 1)[0], []).append(entry)
            elif name.endswith(".lock"):
                by_instance.setdefault(name[:-5], [])
        orphans = []
        for instance, paths in sorted(by_instance.items()):
            if instance == self.instance:
                continue
            fd = _try_lock(_lock_path(self.directory, instance))
            if fd is None:
                continue  # a live instance owns these
            orphan = Orphan(instance, self.directory, _fd=fd)
            for path in sorted(paths):
                record = self._read(path)
                if record is not None:
                    orphan.files.append((path, record))
            if orphan.files:
                orphans.append(orphan)
            else:
                orphan.discard()
        return orphans

    @staticmethod
    def _read(path: Path) -> Optional[dict]:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(record, dict) or not isinstance(record.get("text"), str):
                raise ValueError("not a recovery record")
            return record
        except (OSError, ValueError) as e:
            logger.warning("unreadable recovery file %s: %s", path, e)
            try:
                path.rename(path.with_suffix(".corrupt"))
            except OSError:
                pass
            return None

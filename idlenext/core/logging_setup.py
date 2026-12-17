"""Rotating log file in the config directory, plus logging of uncaught exceptions."""

import logging
import logging.handlers
import os
import sys
import threading
from pathlib import Path
from typing import Optional

from idlenext.core.utils import get_config_dir

LOG_FILE_NAME = "idlenext.log"
_FORMAT = "%(asctime)s %(levelname)s %(threadName)s %(name)s: %(message)s"

class _PrivateRotatingHandler(logging.handlers.RotatingFileHandler):
    """Rotating handler whose files, including rotated ones, are owner-only."""

    def _open(self):
        stream = super()._open()
        try:
            os.chmod(self.baseFilename, 0o600)
        except OSError:
            pass
        return stream


_handler: Optional[logging.Handler] = None
_log_path: Optional[Path] = None


def log_path() -> Optional[Path]:
    """Path of the active log file, or None when logging to a file is unavailable."""
    return _log_path


def setup_logging(directory: Optional[Path] = None, max_bytes: int = 1_000_000,
                  backups: int = 3) -> Optional[Path]:
    """Log to ``<config dir>/idlenext.log`` and return its path.

    Safe to call more than once. Returns None (after a note on stderr) when
    the file cannot be opened, so the application still starts.
    """
    global _handler, _log_path
    if _handler is None:
        try:
            path = (Path(directory) if directory else get_config_dir()) / LOG_FILE_NAME
            path.parent.mkdir(parents=True, exist_ok=True)
            handler = _PrivateRotatingHandler(
                path, maxBytes=max_bytes, backupCount=backups, encoding="utf-8")
        except (OSError, RuntimeError) as e:
            print(f"idlenext: cannot open the log file, continuing without it: {e}",
                  file=sys.stderr)
            return None
        handler.setFormatter(logging.Formatter(_FORMAT))
        root = logging.getLogger()
        root.addHandler(handler)
        if root.level == logging.NOTSET or root.level > logging.INFO:
            root.setLevel(logging.INFO)
        _handler, _log_path = handler, path
    _install_excepthooks()
    return _log_path


def _install_excepthooks() -> None:
    """Log uncaught exceptions in the main thread and in worker threads."""
    if not getattr(sys.excepthook, "_idlenext", False):
        previous = sys.excepthook

        def main_hook(exc_type, exc, tb):
            if not issubclass(exc_type, KeyboardInterrupt):
                logging.getLogger("idlenext").critical(
                    "Uncaught exception", exc_info=(exc_type, exc, tb))
            previous(exc_type, exc, tb)

        main_hook._idlenext = True
        main_hook._previous = previous
        sys.excepthook = main_hook

    if not getattr(threading.excepthook, "_idlenext", False):
        previous_thread = threading.excepthook

        def thread_hook(args):
            if args.exc_type is not SystemExit:
                name = args.thread.name if args.thread else "unknown"
                logging.getLogger("idlenext").critical(
                    "Uncaught exception in thread %s", name,
                    exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
            previous_thread(args)

        thread_hook._idlenext = True
        thread_hook._previous = previous_thread
        threading.excepthook = thread_hook


def shutdown_logging() -> None:
    """Detach the log file and restore the exception hooks (used on exit and in tests)."""
    global _handler, _log_path
    if _handler is not None:
        logging.getLogger().removeHandler(_handler)
        _handler.close()
    _handler, _log_path = None, None
    if getattr(sys.excepthook, "_idlenext", False):
        sys.excepthook = sys.excepthook._previous
    if getattr(threading.excepthook, "_idlenext", False):
        threading.excepthook = threading.excepthook._previous

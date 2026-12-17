"""File logging: rotating log in the config dir, thread exceptions, graceful failure."""

import logging
import logging.handlers
import stat
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

import pytest


@pytest.fixture
def clean_logging():
    """Undo any handler or excepthook a test installs."""
    from idlenext.core import logging_setup
    logging_setup.shutdown_logging()
    root = logging.getLogger()
    handlers, level = list(root.handlers), root.level
    hooks = (sys.excepthook, threading.excepthook)
    yield
    logging_setup.shutdown_logging()
    for h in list(root.handlers):
        if h not in handlers:
            root.removeHandler(h)
            h.close()
    root.setLevel(level)
    sys.excepthook, threading.excepthook = hooks


def log_file() -> Path:
    return Path.home() / ".idlenext" / "idlenext.log"


def test_app_start_logs_tk_callback_errors_to_the_config_dir(clean_logging, monkeypatch):
    from idlenext.app import IdleNextApp
    try:
        app = IdleNextApp()
    except tk.TclError:
        pytest.skip("no display")
    shown = []
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **k: shown.append(a[1]))
    try:
        app.root.withdraw()
        try:
            raise ValueError("boom from a callback")
        except ValueError:
            app.root.report_callback_exception(*sys.exc_info())
        text = log_file().read_text(encoding="utf-8")
        assert "boom from a callback" in text and "Traceback" in text
        assert str(log_file()) in shown[0]
    finally:
        app.main_window.shell.shutdown()
        app.root.destroy()


def test_setup_writes_private_rotating_log(clean_logging, tmp_path):
    from idlenext.core import logging_setup
    path = logging_setup.setup_logging(tmp_path / "logs", max_bytes=400, backups=2)
    assert path == tmp_path / "logs" / "idlenext.log"
    log = logging.getLogger("idlenext.test")
    for i in range(30):
        log.error("line %d %s", i, "x" * 40)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert (tmp_path / "logs" / "idlenext.log.1").exists()
    assert not (tmp_path / "logs" / "idlenext.log.3").exists()
    assert any(isinstance(h, logging.handlers.RotatingFileHandler)
               for h in logging.getLogger().handlers)


def test_setup_is_idempotent(clean_logging, tmp_path):
    from idlenext.core import logging_setup
    before = len(logging.getLogger().handlers)
    logging_setup.setup_logging(tmp_path)
    logging_setup.setup_logging(tmp_path)
    assert len(logging.getLogger().handlers) == before + 1


def test_uncaught_thread_exception_is_logged(clean_logging, tmp_path):
    from idlenext.core import logging_setup
    path = logging_setup.setup_logging(tmp_path)
    previous = []
    # keep the chained default hook quiet in test output
    threading.excepthook = lambda args: previous.append(args)
    logging_setup.setup_logging(tmp_path)

    def work():
        raise RuntimeError("worker exploded")
    t = threading.Thread(target=work, name="bg-worker")
    t.start()
    t.join()

    text = path.read_text(encoding="utf-8")
    assert "worker exploded" in text and "bg-worker" in text
    assert previous  # the earlier hook still runs


def test_unwritable_log_dir_does_not_stop_startup(clean_logging, tmp_path, capsys):
    from idlenext.core import logging_setup
    blocker = tmp_path / "file"
    blocker.write_text("x")
    assert logging_setup.setup_logging(blocker / "logs") is None
    assert logging_setup.log_path() is None
    assert "log" in capsys.readouterr().err.lower()


def test_error_dialog_says_when_there_is_no_log(clean_logging, tmp_path, monkeypatch):
    from idlenext.core import logging_setup
    from idlenext.core.settings import Settings
    from idlenext.ui.main_window import MainWindow
    (tmp_path / "file").write_text("not a directory")
    assert logging_setup.setup_logging(tmp_path / "file" / "logs") is None
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    shown = []
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **k: shown.append(a[1]))
    win = MainWindow(root, Settings(tmp_path / "s.json"), start_empty=True)
    try:
        win._report_callback_exception(ValueError, ValueError("x"), None)
        assert "written to the log" not in shown[0]
        assert "no log" in shown[0].lower()
    finally:
        win.shell.shutdown()
        root.destroy()

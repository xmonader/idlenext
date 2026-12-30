"""Shared Tk root fixture for widget tests (skips when no display)."""
import gc
import os
import tkinter as tk
from pathlib import Path

import pytest

from tests.xdisplay import start_private_display, stop_display

_display = None


def pytest_configure(config):
    """Give each parallel worker its own X server."""
    global _display
    if os.environ.get("PYTEST_XDIST_WORKER"):
        _display = start_private_display()


def pytest_unconfigure(config):
    if _display is not None:
        stop_display(_display)


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path_factory, monkeypatch):
    """Point HOME at a temp dir so no test touches the real ~/.idlenext.

    The jedi/XDG cache keeps resolving to the real location so completion
    tests do not start from a cold cache each time.
    """
    cache = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    monkeypatch.setenv("XDG_CACHE_HOME", cache)
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    # The trash and other XDG data must land in the temp HOME as well
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".local" / "share"))


@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available")
    r.withdraw()
    yield r
    r.destroy()


@pytest.fixture(scope="module", autouse=True)
def _collect_tk_garbage_on_main_thread():
    """Free destroyed Tk roots on the main thread, never on a worker thread.

    Destroyed roots linger in reference cycles; if the cyclic GC runs on a
    reader thread it finalizes the Tcl interpreter there and Tcl aborts the
    process ("Tcl_AsyncDelete: async handler deleted by the wrong thread").
    Automatic GC is disabled for the module so no worker thread can trigger a
    collection, and one explicit collection runs here per module (a full
    collection per test costs ~0.3s with jedi's caches loaded).
    """
    gc.disable()
    try:
        yield
    finally:
        gc.collect()
        gc.enable()

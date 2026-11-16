"""Shared Tk root fixture for widget tests (skips when no display)."""
import gc
import tkinter as tk

import pytest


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

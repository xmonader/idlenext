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


@pytest.fixture(autouse=True)
def _collect_tk_garbage_on_main_thread():
    """Free destroyed Tk roots here, never on a worker thread.

    Destroyed roots linger in reference cycles; if the cyclic GC runs on a
    reader thread it finalizes the Tcl interpreter there and Tcl aborts the
    process ("Tcl_AsyncDelete: async handler deleted by the wrong thread").
    """
    yield
    gc.collect()

"""Shared Tk root fixture for widget tests (skips when no display)."""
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

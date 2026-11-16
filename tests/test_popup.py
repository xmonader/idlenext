"""Tests for the completion popup (requires a display)."""

import tkinter as tk

import pytest

from idlenext.services.completion.completer import Completion
from idlenext.services.completion.popup import CompletionPopup


@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    r.withdraw()
    yield r
    r.destroy()


def test_show_clamps_to_screen_and_sizes_with_docstring(root):
    popup = CompletionPopup(root)
    comps = [Completion(name="print", type="function", docstring="doc " * 30)]
    sh = popup.winfo_screenheight()
    popup.show(comps, 10, sh - 5)  # near bottom: must flip above the cursor
    popup.update_idletasks()
    # Docstring label must be packed before measuring so the flip accounts for it
    assert popup.docstring_label.winfo_manager() == "pack"
    assert popup.winfo_y() >= 0
    assert popup.winfo_y() + popup.winfo_reqheight() <= sh


def test_show_never_negative_when_taller_than_space(root):
    popup = CompletionPopup(root)
    popup.winfo_screenheight = lambda: 100  # popup is taller than half the screen
    comps = [Completion(name=f"n{i}", type="variable") for i in range(30)]
    popup.show(comps, 0, 50)
    popup.update_idletasks()
    assert popup.winfo_y() >= 0


def test_select_current_invokes_callback_and_hides(root):
    seen = []
    popup = CompletionPopup(root, on_select=seen.append)
    comps = [Completion(name="a", type="variable"), Completion(name="b", type="variable")]
    popup.show(comps, 10, 10)
    popup.move_selection(1)
    assert popup.select_current().name == "b"
    assert [c.name for c in seen] == ["b"]
    assert popup.select_current() is None

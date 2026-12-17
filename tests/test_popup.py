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


def test_popup_rows_selection_kind_chip_and_theme(root):
    from idlenext.ui import design
    design.apply_appearance(root, "light")
    popup = CompletionPopup(root)
    comps = [Completion(name="print", type="function", signature="(*args)", docstring="d"),
             Completion(name="Path", type="class")]
    popup.show(comps, 10, 10)
    lb = popup.listbox
    assert lb.get("1.0", "1.end").strip() == "f  print(*args)"
    assert lb.tag_ranges("selected")[0].string == "1.0"
    popup.move_selection(1)
    assert lb.tag_ranges("selected")[0].string == "2.0"
    assert lb.tag_cget("kind_function", "foreground") == design.LIGHT["accent_text"]
    assert lb.tag_cget("selected", "background") == design.LIGHT["accent_subtle"]
    design.apply_appearance(root, "dark")
    root.update()
    assert lb.cget("background") == design.DARK["elevated_bg"]
    assert lb.tag_cget("selected", "background") == design.DARK["accent_subtle"]
    popup.hide()


def test_popup_caps_rows_and_shows_scrollbar_only_when_needed(root):
    popup = CompletionPopup(root)
    popup.show([Completion(name=f"n{i}", type="variable") for i in range(30)], 0, 0)
    assert popup._list_frame.winfo_reqheight() == 10 * popup._row_h
    assert popup._scroll.winfo_manager() == "pack"
    popup.show([Completion(name="a", type="variable")], 0, 0)
    assert popup._scroll.winfo_manager() == ""


def test_calltip_bolds_current_parameter(root):
    from idlenext.services.completion.completer import CallSignature
    from idlenext.services.completion.popup import CalltipPopup
    tip = CalltipPopup(root)
    tip.show([CallSignature("open", ["file", "mode", "buffering"], 1)], 5, 5)
    r = tip.text.tag_ranges("param")
    assert tip.text.get(r[0], r[1]) == "mode"
    assert tip.text.get("1.0", "end-1c") == "open(file, mode, buffering)"
    tip.hide()


def test_calltip_keeps_star_parameters_intact(root):
    from idlenext.services.completion.completer import CallSignature
    from idlenext.services.completion.popup import CalltipPopup
    tip = CalltipPopup(root)
    tip.show([CallSignature("f", ["a", "*args", "**kw"], 2)], 5, 5)
    r = tip.text.tag_ranges("param")
    assert tip.text.get(r[0], r[1]) == "**kw"
    assert tip.text.get("1.0", "end-1c") == "f(a, *args, **kw)"
    tip.hide()

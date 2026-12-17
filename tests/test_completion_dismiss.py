"""The completion popup closes on click/focus loss, and Ctrl+Space works with auto-complete off."""

import time
from tkinter import ttk

import pytest

from idlenext.core.settings import Settings
from idlenext.services.completion.completer import Completer, Completion
from idlenext.ui.editor import CodeEditor


class FakeCompleter(Completer):
    def get_completions(self, source, line, column, filepath=None):
        return [Completion(name="print", type="function"),
                Completion(name="property", type="class")]


@pytest.fixture
def env(root, tmp_path):
    root.geometry("600x400")
    settings = Settings(tmp_path / "s.json")
    ed = CodeEditor(root, settings=settings)
    ed._completer.shutdown()
    ed._completer = FakeCompleter()
    other = ttk.Entry(root)
    other.pack(side="top")
    ed.pack(side="top", fill="both", expand=True)
    root.deiconify()
    root.update()
    ed.text.focus_force()
    root.update()
    yield root, ed, settings, other
    if ed.winfo_exists():
        ed.destroy()


def open_popup(root, ed):
    ed.set_text("pr")
    ed.text.mark_set("insert", "end-1c")
    root.update()
    bbox = ed.text.bbox("insert")
    ed._completion_popup.show(
        [Completion(name="print", type="function"), Completion(name="property", type="class")],
        ed.text.winfo_rootx() + bbox[0], ed.text.winfo_rooty() + bbox[1] + bbox[3])
    root.update()
    assert ed._completion_popup.is_visible()


def pump(root, cond, timeout=5.0):
    end = time.time() + timeout
    while not cond() and time.time() < end:
        root.update()
        time.sleep(0.005)


def test_click_elsewhere_in_editor_closes_popup(env):
    root, ed, _, _ = env
    open_popup(root, ed)
    ed.text.event_generate("<Button-1>", x=5, y=5)
    root.update()
    assert not ed._completion_popup.is_visible()


def test_moving_focus_away_closes_popup(env):
    root, ed, _, other = env
    open_popup(root, ed)
    other.focus_force()
    root.update()
    pump(root, lambda: not ed._completion_popup.is_visible(), 1.0)
    assert not ed._completion_popup.is_visible()


def test_clicking_in_the_popup_keeps_it_and_double_click_selects(env):
    root, ed, _, _ = env
    open_popup(root, ed)
    box = ed._completion_popup.listbox
    box.event_generate("<Button-1>", x=10, y=box.winfo_height() // 4)
    root.update()
    pump(root, lambda: False, 0.2)
    assert ed._completion_popup.is_visible()
    for _ in range(2):  # Tk reports two quick presses at one spot as a double click
        box.event_generate("<ButtonPress-1>", x=10, y=box.winfo_height() // 4)
        box.event_generate("<ButtonRelease-1>", x=10, y=box.winfo_height() // 4)
    root.update()
    assert ed.get_text() == "print"
    assert not ed._completion_popup.is_visible()


def test_ctrl_space_completes_when_auto_complete_is_off(env):
    root, ed, settings, _ = env
    settings.set("auto_complete", False, save=False)
    ed.set_text("pr")
    ed.text.mark_set("insert", "end-1c")
    ed.text.event_generate("<Control-space>")
    pump(root, ed._completion_popup.is_visible)
    assert ed._completion_popup.is_visible()


def test_typing_a_period_does_not_complete_when_auto_complete_is_off(env):
    root, ed, settings, _ = env
    settings.set("auto_complete", False, save=False)
    ed.set_text("os")
    ed.text.mark_set("insert", "end-1c")
    ed.text.insert("insert", ".")
    ed.text.event_generate("<KeyRelease-period>")
    pump(root, ed._completion_popup.is_visible, 0.5)
    assert not ed._completion_popup.is_visible()

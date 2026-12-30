"""Automatic completion survives typing that outruns the lookup, driven by key events."""

import threading

import pytest

from idlenext.core.settings import Settings
from idlenext.services.completion.completer import Completer, Completion
from idlenext.ui.editor import CodeEditor
from tests.test_completion_dismiss import pump

NAMES = ["pardir", "path", "PathLike", "sep"]


class SlowCompleter(Completer):
    """Holds every answer back until ``release`` is set."""

    def __init__(self):
        super().__init__()
        self.release = threading.Event()

    def get_completions(self, source, line, column, filepath=None):
        self.release.wait(10)
        return [Completion(name=n, type="module") for n in NAMES]


@pytest.fixture
def env(root, tmp_path):
    root.geometry("600x400")
    ed = CodeEditor(root, settings=Settings(tmp_path / "s.json"))
    ed._completer.shutdown()
    ed._completer = SlowCompleter()
    ed.pack(fill="both", expand=True)
    root.deiconify()
    root.update()
    ed.text.focus_force()
    root.update()
    ed.set_text("os")
    ed.text.mark_set("insert", "end-1c")
    yield root, ed, ed._completer
    ed._completer.release.set()
    if ed.winfo_exists():
        ed.destroy()


def press(root, ed, *keysyms):
    for keysym in keysyms:
        ed.text.event_generate("<KeyPress>", keysym=keysym, when="now")
        ed.text.event_generate("<KeyRelease>", keysym=keysym, when="now")
        root.update()


def shown(ed):
    return [c.name for c in ed._completion_popup._completions]


def answer(root, ed, completer):
    completer.release.set()
    pump(root, lambda: ed._completion_ctx is None)
    root.update()


def test_popup_appears_when_typing_continued_after_the_period(env):
    root, ed, completer = env
    press(root, ed, "period", "p", "a")
    assert ed.get_text() == "os.pa"
    answer(root, ed, completer)
    assert ed._completion_popup.is_visible()
    assert shown(ed) == ["pardir", "path", "PathLike"]
    press(root, ed, "Down", "Return")
    assert ed.get_text() == "os.path"


@pytest.mark.parametrize("keys", [("period", "x"), ("period", "space"),
                                  ("period", "Escape"), ("period", "BackSpace")])
def test_no_popup_when_the_late_answer_no_longer_fits(env, keys):
    root, ed, completer = env
    press(root, ed, *keys)
    answer(root, ed, completer)
    assert not ed._completion_popup.is_visible()


def test_typing_before_the_answer_after_ctrl_space_also_narrows_it(env):
    root, ed, completer = env
    ed.set_text("os.p")
    ed.text.mark_set("insert", "end-1c")
    ed.text.event_generate("<Control-space>")
    press(root, ed, "a", "t")
    answer(root, ed, completer)
    assert shown(ed) == ["path", "PathLike"]

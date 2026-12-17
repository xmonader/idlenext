"""Call tips: shown after ( and ,, follow the cursor, hide on ) Escape click and focus loss."""

import threading
import time
from tkinter import ttk

import pytest

from idlenext.core.settings import Settings
from idlenext.services.completion.completer import (
    CallSignature, Completer, Completion, JEDI_AVAILABLE)
from idlenext.ui.editor import CodeEditor

needs_jedi = pytest.mark.skipif(not JEDI_AVAILABLE, reason="jedi not installed")

SOURCE = "def greet(name, greeting, punct):\n    pass\n\n\n"


def pump(root, cond, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        root.update()
        if cond():
            return True
        time.sleep(0.005)
    root.update()
    return bool(cond())


@pytest.fixture
def env(root, tmp_path):
    root.geometry("700x400")
    ed = CodeEditor(root, settings=Settings(tmp_path / "s.json"))
    other = ttk.Entry(root)
    other.pack(side="top")
    ed.pack(side="top", fill="both", expand=True)
    root.deiconify()
    root.update()
    ed.text.focus_force()
    root.update()
    ed.set_text(SOURCE + "greet")
    ed.text.mark_set("insert", "end-1c")
    root.update()
    yield root, ed, other
    if ed.winfo_exists():
        ed.destroy()


def type_char(ed, char, keysym):
    ed.text.insert("insert", char)
    ed.text.event_generate(f"<KeyRelease-{keysym}>")


def bold(ed):
    r = ed._calltip_popup.text.tag_ranges("param")
    return ed._calltip_popup.text.get(r[0], r[1]) if r else None


def tip_text(ed):
    return ed._calltip_popup.text.get("1.0", "end-1c")


@needs_jedi
def test_tip_appears_after_open_paren_and_follows_the_argument(env):
    root, ed, _ = env
    type_char(ed, "(", "parenleft")
    assert pump(root, ed._calltip_popup.is_visible)
    assert tip_text(ed) == "greet(name, greeting, punct)" and bold(ed) == "name"
    ed.text.insert("insert", "1")
    type_char(ed, ",", "comma")
    assert pump(root, lambda: bold(ed) == "greeting")
    ed.text.insert("insert", "2")
    type_char(ed, ",", "comma")
    assert pump(root, lambda: bold(ed) == "punct")


@needs_jedi
def test_tip_follows_cursor_moves(env):
    root, ed, _ = env
    type_char(ed, "(", "parenleft")
    ed.text.insert("insert", "1, 2, 3")
    type_char(ed, ",", "comma")
    assert pump(root, ed._calltip_popup.is_visible)
    ed.text.mark_set("insert", "end-1c linestart +6c")  # right after "greet("
    assert pump(root, lambda: bold(ed) == "name")
    ed.text.mark_set("insert", "end-1c linestart +9c")  # after "greet(1, "
    assert pump(root, lambda: bold(ed) == "greeting")


@needs_jedi
def test_closing_paren_hides_the_tip(env):
    root, ed, _ = env
    type_char(ed, "(", "parenleft")
    assert pump(root, ed._calltip_popup.is_visible)
    type_char(ed, ")", "parenright")
    root.update()
    assert not ed._calltip_popup.is_visible()


@needs_jedi
def test_escape_click_and_focus_loss_hide_the_tip(env):
    root, ed, other = env

    def show():
        ed.text.focus_force()
        root.update()
        ed.text.delete("1.0", "end")
        ed.text.insert("1.0", SOURCE + "greet")
        ed.text.mark_set("insert", "end-1c")
        type_char(ed, "(", "parenleft")
        assert pump(root, ed._calltip_popup.is_visible)

    show()
    ed.text.event_generate("<Escape>")
    root.update()
    assert not ed._calltip_popup.is_visible()

    show()
    ed.text.event_generate("<Button-1>", x=5, y=5)
    root.update()
    assert not ed._calltip_popup.is_visible()

    show()
    other.focus_force()
    assert pump(root, lambda: not ed._calltip_popup.is_visible(), 2.0)


@needs_jedi
def test_tip_does_not_take_focus_and_is_computed_off_the_tk_thread(env):
    root, ed, _ = env
    threads = []
    real = ed._completer.get_signatures

    def spy(*a, **k):
        threads.append(threading.current_thread().name)
        return real(*a, **k)

    ed._completer.get_signatures = spy
    type_char(ed, "(", "parenleft")
    assert pump(root, ed._calltip_popup.is_visible)
    assert root.focus_get() is ed.text
    assert threads == ["idlenext-completion"]
    ed.text.insert("insert", "x")
    assert ed.get_text().endswith("greet(x")  # typing still goes to the editor


@needs_jedi
def test_real_key_events_insert_and_trigger(env):
    root, ed, _ = env
    ed.text.event_generate("<KeyPress-parenleft>")
    ed.text.event_generate("<KeyRelease-parenleft>")
    assert ed.get_text().endswith("greet(")
    assert pump(root, ed._calltip_popup.is_visible)


def test_answer_after_dismiss_is_not_shown(env):
    root, ed, _ = env
    gate = threading.Event()

    class Slow(Completer):
        def get_signatures(self, *a, **k):
            gate.wait(10)
            return [CallSignature("greet", ["a", "b"], 0, None)]

    ed._completer.shutdown()
    ed._completer = Slow()
    type_char(ed, "(", "parenleft")
    ed.text.event_generate("<Escape>")
    gate.set()
    pump(root, lambda: False, 0.4)
    assert not ed._calltip_popup.is_visible()
    ed._completer.shutdown()


def test_answer_for_a_moved_cursor_is_not_shown(env):
    root, ed, _ = env
    gate = threading.Event()
    calls = []

    class Slow(Completer):
        def get_signatures(self, source, line, column, filepath=None):
            calls.append(column)
            if len(calls) == 1:
                gate.wait(10)
            return [CallSignature("greet", ["a", "b"], 0, None)]

    ed._completer.shutdown()
    ed._completer = Slow()
    ed._completer._jedi_available = True
    type_char(ed, "(", "parenleft")
    assert pump(root, lambda: len(calls) == 1)
    ed.text.insert("insert", "z")  # cursor moves while the first answer is pending
    gate.set()
    assert pump(root, lambda: len(calls) >= 1)
    pump(root, lambda: False, 0.3)
    assert not ed._calltip_popup.is_visible()  # a visible tip is only started by ( and ,
    ed._completer.shutdown()


def test_completion_request_runs_before_a_waiting_signature_request():
    order = []
    gate = threading.Event()

    class C(Completer):
        def get_completions(self, source, line, column, filepath=None):
            if source == "block":
                gate.wait(10)
            order.append(("completion", source))
            return [Completion(name="x", type="variable")]

        def get_signatures(self, source, line, column, filepath=None):
            order.append(("signature", source))
            return []

    c = C()
    c._jedi_available = True
    c.submit(1, "block", 1, 1)
    time.sleep(0.1)
    c.submit_signatures(2, "sig", 1, 1)
    c.submit(3, "comp", 1, 1)
    gate.set()
    end = time.monotonic() + 5
    while len(order) < 3 and time.monotonic() < end:
        time.sleep(0.01)
    assert order == [("completion", "block"), ("completion", "comp"), ("signature", "sig")]
    assert [r[0] for r in c.poll_signature_results()] == [2]
    c.shutdown()


@needs_jedi
def test_signatures_are_structured_not_asterisk_markup():
    c = Completer()
    src = "def f(a, *args, **kw):\n    pass\nf(1, 2, 3,"
    sigs = c.get_signatures(src, 3, 9)
    assert sigs and sigs[0].name == "f"
    assert sigs[0].params == ["a", "*args", "**kw"]
    assert sigs[0].index == 1 and sigs[0].bracket == (3, 1)


@needs_jedi
def test_tip_shows_inside_a_real_mainloop(env):
    root, ed, _ = env
    seen = {}

    def step():
        if ed._calltip_popup.is_visible():
            seen["visible"] = tip_text(ed)
            root.quit()
        else:
            root.after(20, step)

    type_char(ed, "(", "parenleft")
    root.after(20, step)
    root.after(8000, root.quit)  # safety net, not a wait
    root.mainloop()
    assert seen["visible"] == "greet(name, greeting, punct)"

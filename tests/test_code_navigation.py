"""Go to definition and find references: off the Tk thread, stale answers dropped."""

import threading
import time
import tkinter as tk

import pytest

from idlenext.core.settings import Settings
from idlenext.services.completion.completer import JEDI_AVAILABLE
from idlenext.ui.main_window import MainWindow

needs_jedi = pytest.mark.skipif(not JEDI_AVAILABLE, reason="jedi not installed")


def pump(root, cond, timeout=15.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        root.update()
        if cond():
            return True
        time.sleep(0.005)
    root.update()
    return bool(cond())


@pytest.fixture
def win(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.geometry("1100x700")
    w = MainWindow(root, Settings(tmp_path / "s.json"))
    root.update()
    yield root, w, tmp_path
    try:
        w.shell.shutdown()
        w.editor_help.shutdown()
        w.navigation.shutdown()
        root.destroy()
    except tk.TclError:
        pass


def open_py(w, path, text):
    path.write_text(text)
    w._open_file(str(path))
    return w._get_current_editor()


class SlowCompleter:
    """Stands in for a Completer whose Jedi calls take a second."""

    has_jedi = True

    def __init__(self, definition=None, references=(), delay=1.0, gate=None):
        self.definition = definition
        self.references = list(references)
        self.delay = delay
        self.gate = gate
        self.threads = []

    def _wait(self):
        self.threads.append(threading.current_thread().name)
        if self.gate is not None:
            self.gate.wait(10)
        else:
            time.sleep(self.delay)

    def get_definition(self, source, line, column, filepath=None):
        self._wait()
        return self.definition

    def get_references(self, source, line, column, filepath=None):
        self._wait()
        return self.references

    def shutdown(self):
        pass


def use(editor, completer):
    editor._completer.shutdown()
    editor._completer = completer


def test_goto_definition_returns_at_once_and_jumps_when_the_lookup_finishes(win):
    root, w, tmp = win
    ed = open_py(w, tmp / "a.py", "x = 1\n\n\ndef target():\n    pass\n\ntarget()\n")
    c = SlowCompleter(definition=(str(tmp / "a.py"), 4, 4), delay=0.8)
    use(ed, c)
    ed.set_cursor_position(7, 3)
    t0 = time.monotonic()
    w._goto_definition()
    assert time.monotonic() - t0 < 0.4  # the Tk thread is not held by the lookup
    assert w.status_bar.message_var.get().startswith("Finding definition")
    assert pump(root, lambda: ed.get_cursor_position() == (4, 5))
    assert c.threads == ["idlenext-navigation"]
    assert w.status_bar.message_var.get() == ""


def test_goto_definition_in_another_file_opens_it_at_line_and_column(win):
    root, w, tmp = win
    other = tmp / "lib.py"
    other.write_text("a = 1\nclass Thing:\n    def method(self):\n        pass\n")
    ed = open_py(w, tmp / "main.py", "import lib\nlib.Thing()\n")
    use(ed, SlowCompleter(definition=(str(other), 3, 8), delay=0.05))
    w._goto_definition()
    assert pump(root, lambda: w._get_current_editor() is not ed)
    new = w._get_current_editor()
    assert new.filepath == str(other) and new.get_cursor_position() == (3, 9)


def test_answer_is_dropped_when_the_user_switched_file(win):
    root, w, tmp = win
    gate = threading.Event()
    ed = open_py(w, tmp / "a.py", "x = 1\ny = 2\n")
    use(ed, SlowCompleter(definition=(str(tmp / "a.py"), 2, 0), gate=gate))
    ed.set_cursor_position(1, 1)
    w._goto_definition()
    other = open_py(w, tmp / "b.py", "z = 3\n")
    assert w._get_current_editor() is other
    gate.set()
    pump(root, lambda: False, 0.5)
    assert w._get_current_editor() is other and other.get_cursor_position() == (1, 1)
    assert ed.get_cursor_position() == (1, 1)
    assert w.status_bar.message_var.get() == ""


def test_answer_is_dropped_when_the_buffer_was_edited(win):
    root, w, tmp = win
    gate = threading.Event()
    ed = open_py(w, tmp / "a.py", "x = 1\ny = 2\n")
    use(ed, SlowCompleter(definition=(str(tmp / "a.py"), 2, 0), gate=gate))
    ed.set_cursor_position(1, 1)
    w._goto_definition()
    ed.text.insert("1.0", "# edited\n")
    ed.set_cursor_position(1, 3)
    gate.set()
    pump(root, lambda: False, 0.5)
    assert ed.get_cursor_position() == (1, 3)


def test_newest_request_wins(win):
    root, w, tmp = win
    ed = open_py(w, tmp / "a.py", "x = 1\ny = 2\nz = 3\n")
    c = SlowCompleter(definition=(str(tmp / "a.py"), 3, 2), delay=0.3)
    use(ed, c)
    ed.set_cursor_position(1, 1)
    for _ in range(5):
        w._goto_definition()
    assert pump(root, lambda: ed.get_cursor_position() == (3, 3))
    assert len(c.threads) <= 2  # queued repeats were dropped, never one thread per call


def test_missing_jedi_says_how_to_install_it(win):
    root, w, tmp = win
    ed = open_py(w, tmp / "a.py", "x = 1\n")
    ed._completer._jedi_available = False
    w._goto_definition()
    msg = w.status_bar.message_var.get()
    assert "Jedi" in msg and "pip install jedi" in msg and "not found" not in msg
    w.status_bar.set_message("")
    w._find_references()
    assert "pip install jedi" in w.status_bar.message_var.get()


def test_no_definition_found_message(win):
    root, w, tmp = win
    ed = open_py(w, tmp / "a.py", "x = 1\n")
    use(ed, SlowCompleter(definition=None, delay=0.05))
    w._goto_definition()
    assert pump(root, lambda: w.status_bar.message_var.get() == "Definition not found")


def references_window(w):
    return w.navigation._window_list


def test_references_open_in_a_non_modal_list_that_stays_open(win):
    root, w, tmp = win
    lib = tmp / "lib.py"
    lib.write_text("def helper():\n    return 1\n\nvalue = helper()\n")
    w._project_path = str(tmp)
    ed = open_py(w, tmp / "main.py", "from lib import helper\nhelper()\n")
    refs = [(str(tmp / "main.py"), 1, 16), (str(tmp / "main.py"), 2, 0), (str(lib), 1, 4)]
    use(ed, SlowCompleter(references=refs, delay=0.05))
    ed.set_cursor_position(2, 2)
    w._find_references()
    assert pump(root, lambda: references_window(w) is not None)
    win_ = references_window(w)
    assert win_.grab_current() is None  # non-modal
    rows = [win_.tree.item(i, "values") for i in win_.tree.get_children()]
    assert rows == [
        ("lib.py:1", "def helper():"),
        ("main.py:1", "from lib import helper"),
        ("main.py:2", "helper()"),
    ]
    assert "helper" in win_.title()

    # Enter opens the selected hit; the list stays open
    win_.tree.selection_set("2")
    win_.tree.focus_force()
    root.update()
    win_.tree.event_generate("<Return>")
    root.update()
    assert w._get_current_editor().filepath == str(tmp / "main.py")
    assert w._get_current_editor().get_cursor_position() == (2, 1)
    assert win_.winfo_exists()

    win_.tree.selection_set("0")
    win_._open_selected()
    assert pump(root, lambda: w._get_current_editor().filepath == str(lib))
    assert w._get_current_editor().get_cursor_position() == (1, 5)
    assert win_.winfo_exists()

    # a second search reuses the window
    w._find_references()
    assert pump(root, lambda: w.status_bar.message_var.get() == "")
    assert references_window(w) is win_


def test_double_click_opens_a_reference(win):
    root, w, tmp = win
    ed = open_py(w, tmp / "main.py", "a = 1\nb = a\nc = a\n")
    refs = [(str(tmp / "main.py"), 2, 4), (str(tmp / "main.py"), 3, 4)]
    use(ed, SlowCompleter(references=refs, delay=0.05))
    ed.set_cursor_position(1, 1)
    w._find_references()
    assert pump(root, lambda: references_window(w) is not None)
    win_ = references_window(w)
    win_.update()
    win_.deiconify()
    root.update()
    win_.tree.update_idletasks()
    row = win_.tree.bbox("1")
    assert row
    for _ in range(2):
        win_.tree.event_generate("<ButtonPress-1>", x=row[0] + 5, y=row[1] + 3)
        win_.tree.event_generate("<ButtonRelease-1>", x=row[0] + 5, y=row[1] + 3)
    root.update()
    assert ed.get_cursor_position() == (3, 5)
    assert win_.winfo_exists()


def test_no_references_message(win):
    root, w, tmp = win
    ed = open_py(w, tmp / "a.py", "x = 1\n")
    use(ed, SlowCompleter(references=[], delay=0.05))
    w._find_references()
    assert pump(root, lambda: w.status_bar.message_var.get() == "No references found")


@needs_jedi
def test_real_jedi_definition_and_references(win):
    root, w, tmp = win
    (tmp / "pyproject.toml").write_text("[project]\nname='t'\n")
    w._project_path = str(tmp)
    (tmp / "lib.py").write_text("def helper(x):\n    return x\n")
    ed = open_py(w, tmp / "main.py", "from lib import helper\n\nresult = helper(1)\nagain = helper(2)\n")
    ed.set_cursor_position(3, 12)
    w._find_references()
    assert pump(root, lambda: references_window(w) is not None, 30)
    win_ = references_window(w)
    locations = [win_.tree.item(i, "values")[0] for i in win_.tree.get_children()]
    assert "lib.py:1" in locations and "main.py:3" in locations and "main.py:4" in locations
    win_.destroy()

    ed.set_cursor_position(3, 12)
    w._goto_definition()
    assert pump(root, lambda: w._get_current_editor().filepath.endswith("lib.py"), 30)
    assert w._get_current_editor().get_cursor_position() == (1, 5)  # column of "helper" in "def helper"


def test_references_window_runs_inside_a_real_mainloop(win):
    root, w, tmp = win
    ed = open_py(w, tmp / "main.py", "a = 1\nb = a\n")
    use(ed, SlowCompleter(references=[(str(tmp / "main.py"), 2, 4)], delay=0.05))
    ed.set_cursor_position(1, 1)
    w._find_references()
    state = {}

    def step():
        win_ = references_window(w)
        if win_ is not None and win_.tree.get_children():
            win_.tree.selection_set("0")
            win_._open_selected()
            state["pos"] = ed.get_cursor_position()
            root.quit()
        else:
            root.after(20, step)

    root.after(20, step)
    root.after(10000, root.quit)
    root.mainloop()
    assert state["pos"] == (2, 5)

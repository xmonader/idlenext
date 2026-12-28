"""Every key the Keys page accepts must run its command in the editor and the shell."""

import itertools
import json
import tkinter as tk

import pytest

from idlenext.core.keymap import tk_sequences
from idlenext.core.settings import Settings
from idlenext.ui.main_window import MainWindow

MODS = ["Ctrl", "Alt", "Ctrl+Shift", "Ctrl+Alt", "Alt+Shift", "Ctrl+Alt+Shift"]
# Keys the editor or the shell handles itself (Tk matches their handlers on extra modifiers).
BASE_KEYS = ["Return", "Tab", "Up", "Down", "BackSpace", "Space", "Left", "Home",
             "C", "D", "L", "K", "/"]


@pytest.fixture
def window(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.geometry("1000x700")
    path = tmp_path / "s.json"
    path.write_text(json.dumps({}))
    win = MainWindow(root, Settings(path))
    root.update()
    win._new_file()
    root.update()
    yield root, win
    try:
        win.shell.shutdown()
        root.destroy()
    except tk.TclError:
        pass


def test_every_accepted_key_fires_its_command_in_the_editor_and_the_shell(window):
    root, win = window
    calls = []
    win._zoom_in = lambda: calls.append(1)
    editor = win._get_current_editor()
    failures, tried = [], 0
    for widget_name, text in (("editor", editor.text), ("shell", win.shell.text)):
        for mods, key in itertools.product(MODS, BASE_KEYS):
            combo = f"{mods}+{key}"
            if win.keymap.problem("zoom_in", combo):
                continue
            try:
                win.keymap.assign("zoom_in", combo, swap=True)
            except ValueError:
                continue  # a built-in editing key owns it exactly
            root.update()
            text.focus_force()
            root.update()
            before = text.get("1.0", "end")
            calls.clear()
            text.event_generate(tk_sequences(win.keymap.display("zoom_in"))[0])
            root.update()
            tried += 1
            if len(calls) != 1 or text.get("1.0", "end") != before:
                failures.append((widget_name, combo, len(calls)))
            win.keymap.reset_all()
            root.update()
    assert tried > 100
    assert not failures, failures

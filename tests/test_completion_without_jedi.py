"""Jedi is a dependency; if it cannot be imported, the user is told once."""

import re
from pathlib import Path

import pytest

from idlenext.core.settings import Settings
from idlenext.services.completion import completer as completer_module
from idlenext.ui.main_window import MainWindow
from tests.test_completion_dismiss import pump


def test_jedi_is_installed_with_the_package():
    text = (Path(__file__).parent.parent / "pyproject.toml").read_text()
    dependencies = re.search(r"^dependencies = \[(.*?)\]", text, re.M | re.S)
    assert dependencies and '"jedi>=' in dependencies.group(1)


@pytest.fixture
def window(root, tmp_path, monkeypatch):
    monkeypatch.setattr(completer_module, "JEDI_AVAILABLE", False)
    win = MainWindow(root, Settings(tmp_path / "s.json"), start_empty=True)
    root.deiconify()
    root.update()
    messages = []
    real = win.status_bar.set_message
    monkeypatch.setattr(win.status_bar, "set_message",
                        lambda text, *a, **k: (messages.append(text), real(text, *a, **k)))
    yield root, win, messages
    win.shell.shutdown()
    win.destroy()


def told(messages):
    return [m for m in messages if "Jedi" in m]


def test_opening_the_app_says_nothing(window):
    root, win, messages = window
    win._new_file()
    root.update()
    assert not told(messages)


@pytest.mark.parametrize("first", ["editor", "shell"])
def test_the_first_completion_request_says_jedi_is_missing_once(window, first):
    root, win, messages = window
    win._new_file()
    editor = win._get_current_editor()
    order = [editor, win.shell]
    if first == "shell":
        order.reverse()
    for target in order + order:
        target.text.focus_force()
        root.update()
        if target is editor:
            editor.set_text("pri")
            editor.text.mark_set("insert", "end-1c")
        else:
            win.shell._set_command("zz.")
            win.shell.ask_worker_names = lambda *a: False
        target.text.event_generate("<Control-space>", when="now")
        pump(root, lambda: False, 0.2)
        assert len(told(messages)) == 1, told(messages)

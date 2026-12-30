"""F5 and F11 are two commands each; a shared key picks one by whether a debug session is active."""

import json
import tkinter as tk

import pytest

from idlenext.core.settings import Settings
from idlenext.ui.dialogs.keys_page import KeysPage
from idlenext.ui.main_window import MainWindow

SPLIT = ("run", "debug_continue", "zen_mode", "step_into")


@pytest.fixture
def keymap(tmp_path):
    return Settings(tmp_path / "s.json").keymap


@pytest.fixture
def env(tmp_path, monkeypatch):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.geometry("1000x700")
    win = MainWindow(root, Settings(tmp_path / "settings.json"))
    root.update()
    win._new_file()
    root.update()
    calls = []
    for name in ("_run_file", "_debug_continue", "_toggle_zen_mode", "_debug_step",
                 "_start_debug"):
        monkeypatch.setattr(win, name, lambda name=name, **kw: calls.append(name))
    state = {"debugging": False}
    monkeypatch.setattr(type(win.debugger), "is_running",
                        property(lambda self: state["debugging"]))

    def press(sequence, debugging):
        state["debugging"] = debugging
        calls.clear()
        text = win._get_current_editor().text
        text.focus_force()
        root.update()
        text.event_generate(sequence, when="tail")
        root.update()
        return list(calls)

    yield root, win, press
    state["debugging"] = False
    win.shell.shutdown()
    root.destroy()


def test_default_keys_follow_the_debug_session(env):
    _, _, press = env
    assert press("<F5>", False) == ["_run_file"]
    assert press("<F5>", True) == ["_debug_continue"]
    assert press("<F11>", False) == ["_toggle_zen_mode"]
    assert press("<F11>", True) == ["_debug_step"]


def test_f5_starts_debugging_when_the_debug_panel_is_shown(env):
    _, win, press = env
    win._debug_var.set(True)
    assert press("<F5>", False) == ["_start_debug"]


def test_each_command_rebinds_on_its_own(env):
    root, win, press = env
    win.keymap.assign("step_into", "F7")
    win.keymap.assign("debug_continue", "F8")
    root.update()
    assert press("<F7>", True) == ["_debug_step"]
    assert press("<F8>", True) == ["_debug_continue"]
    # the old keys keep the other command, in either state
    assert press("<F11>", True) == ["_toggle_zen_mode"]
    assert press("<F5>", True) == ["_run_file"]


def test_the_conflict_checker_sees_all_four(keymap):
    assert [keymap.display(c) for c in SPLIT] == ["F5", "F5", "F11", "F11"]
    assert keymap.conflicts("find", "F5") == ["run", "debug_continue"]
    assert keymap.conflicts("find", "F11") == ["zen_mode", "step_into"]
    assert keymap.conflicts("run", "F5") == []  # continue never competes with run
    assert keymap.conflicts("zen_mode", "F5") == ["run"]


def test_a_swap_moves_both_owners_of_a_shared_key(keymap):
    keymap.assign("find", "F5", swap=True)
    assert [keymap.display(c) for c in ("find", "run", "debug_continue")] == [
        "F5", "Ctrl+F", "Ctrl+F"]


def test_a_swap_that_would_leave_two_commands_on_one_key_is_refused(keymap):
    # zen_mode would give F11 to find, but step_into stays on F11 and find works there too
    with pytest.raises(ValueError, match="Step into"):
        keymap.assign("zen_mode", "Ctrl+F", swap=True)
    assert keymap.overrides == {}


def test_keys_page_reports_a_refused_swap(root, keymap, monkeypatch):
    page = KeysPage(root, keymap)
    monkeypatch.setattr(page, "_ask_swap", lambda *a: pytest.fail("must not ask"))
    assert page.assign_key("zen_mode", "Ctrl+F") is False
    assert "Step into" in page.message_var.get()


def test_saved_keys_of_the_old_joint_commands_move_to_both(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"key_bindings": {"run_or_debug": "F7",
                                                 "zen_or_step_into": "F8"}}))
    km = Settings(path).keymap
    assert [km.display(c) for c in SPLIT] == ["F7", "F7", "F8", "F8"]

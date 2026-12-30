"""The completion popup closes when the cursor leaves the word being completed."""

import pytest

from tests import test_completion_while_typing as typing_tests
from tests.test_completion_while_typing import pause, press, shown

env = typing_tests.env


def open_popup(root, ed, before=""):
    ed.set_text(before)
    ed.text.mark_set("insert", "end-1c")
    press(root, ed, "r", "e", "s")
    pause(root)
    assert shown(ed) == ["result"]


@pytest.mark.parametrize("key, text", [
    ("Left", "re    s"), ("Home", "    res"), ("parenright", "res)    "),
    ("equal", "res=    "), ("comma", "res,    "), ("braceright", "res}    "),
    ("space", "res     "), ("colon", "res:    "),
])
def test_leaving_the_word_closes_the_popup_and_tab_indents(env, key, text):
    root, ed, _ = env
    open_popup(root, ed)
    press(root, ed, key)
    assert shown(ed) == []
    press(root, ed, "Tab")
    assert ed.get_text() == text


def test_tab_pressed_before_the_key_was_released_does_not_complete(env):
    root, ed, _ = env
    open_popup(root, ed)
    ed.text.event_generate("<KeyPress>", keysym="parenright", when="now")
    press(root, ed, "Tab")
    assert ed.get_text() == "res)    "


def test_typing_on_and_backspace_inside_the_word_keep_the_popup(env):
    root, ed, _ = env
    open_popup(root, ed, "x = ")
    press(root, ed, "u")
    pause(root, 0.2)
    assert shown(ed) == ["result"]
    press(root, ed, "BackSpace")
    pause(root, 0.2)
    assert shown(ed) == ["result"]
    press(root, ed, "Down", "Up", "Shift_L")
    assert shown(ed)
    press(root, ed, "Tab")
    assert ed.get_text() == "x = result"

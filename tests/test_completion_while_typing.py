"""The popup opens after three identifier characters and a short pause."""

import gc

import pytest

from idlenext.core.settings import Settings
from idlenext.services.completion.completer import Completer, Completion
from idlenext.ui.dialogs.preferences import PreferencesDialog
from idlenext.ui.editor import CodeEditor
from tests.test_completion_dismiss import pump

NAMES = ["result", "return", "defaultdict", "define"]


class Names(Completer):
    def get_completions(self, source, line, column, filepath=None):
        word = source.split("\n")[line - 1][:column].split()[-1].lower()
        return [Completion(name=n, type="variable") for n in NAMES if n.startswith(word)]


@pytest.fixture
def env(root, tmp_path):
    root.geometry("600x400")
    settings = Settings(tmp_path / "s.json")
    ed = CodeEditor(root, settings=settings)
    ed._completer.shutdown()
    ed._completer = Names()
    ed.pack(fill="both", expand=True)
    root.deiconify()
    root.update()
    ed.text.focus_force()
    root.update()
    yield root, ed, settings
    if ed.winfo_exists():
        ed.destroy()
    gc.collect()


def press(root, ed, *keysyms):
    for keysym in keysyms:
        ed.text.event_generate("<KeyPress>", keysym=keysym, when="now")
        ed.text.event_generate("<KeyRelease>", keysym=keysym, when="now")
        root.update()


def pause(root, seconds=0.6):
    pump(root, lambda: False, seconds)


def shown(ed):
    popup = ed._completion_popup
    return [c.name for c in popup._completions] if popup.is_visible() else []


def test_three_characters_and_a_pause_open_the_popup(env):
    root, ed, _ = env
    press(root, ed, "r", "e")
    pause(root)
    assert shown(ed) == []
    press(root, ed, "s")
    pause(root, 0.1)
    assert shown(ed) == []  # not before the pause is over
    pause(root)
    assert shown(ed) == ["result"]
    press(root, ed, "Tab")
    assert ed.get_text() == "result"


@pytest.mark.parametrize("setting", ["complete_while_typing", "auto_complete"])
def test_it_can_be_turned_off(env, setting):
    root, ed, settings = env
    settings.set(setting, False, save=False)
    press(root, ed, "r", "e", "s")
    pause(root)
    assert shown(ed) == []


@pytest.mark.parametrize("keys", [("r", "e", "s", "space"), ("r", "e", "s", "Return"),
                                  ("numbersign", "space", "r", "e", "s"),
                                  ("quotedbl", "r", "e", "s"), ("1", "2", "3")])
def test_no_popup_when_the_word_is_gone_or_is_not_code(env, keys):
    root, ed, _ = env
    press(root, ed, *keys)
    pause(root)
    assert shown(ed) == []


def test_a_word_that_is_already_complete_is_not_offered(env):
    root, ed, _ = env
    press(root, ed, *"define")
    pause(root)
    assert shown(ed) == []


def test_return_on_an_unasked_popup_starts_a_new_line(env):
    root, ed, _ = env
    press(root, ed, "r", "e", "s")
    pause(root)
    assert shown(ed)
    press(root, ed, "Return")
    assert ed.get_text() == "res\n"
    assert shown(ed) == []


def test_return_accepts_once_a_row_was_chosen(env):
    root, ed, _ = env
    press(root, ed, "r", "e")
    press(root, ed, "t")
    pause(root)
    ed._completion_popup.hide()
    ed.set_text("")
    press(root, ed, "d", "e", "f")
    pause(root)
    assert shown(ed) == ["defaultdict", "define"]
    press(root, ed, "Down", "Return")
    assert ed.get_text() == "define"


def test_tab_still_expands_a_snippet_under_an_unasked_popup(env):
    root, ed, _ = env
    press(root, ed, "d", "e", "f")
    pause(root)
    assert shown(ed)
    press(root, ed, "Tab")
    assert ed.get_text().startswith("def ") and "(" in ed.get_text()
    assert shown(ed) == []


def test_preferences_store_the_setting(root, tmp_path):
    settings = Settings(tmp_path / "s.json")
    assert settings.get("complete_while_typing") is True
    dialog = PreferencesDialog(root, settings)
    try:
        dialog.typing_var.set(False)
        assert dialog._apply()
        assert Settings(tmp_path / "s.json").get("complete_while_typing") is False
    finally:
        dialog.destroy()


def key(root, ed, kind, keysym, state=0):
    ed.text.event_generate(f"<{kind}>", keysym=keysym, state=state, when="now")
    root.update()


@pytest.mark.parametrize("letter, state", [("c", 0x4), ("z", 0x4), ("s", 0x4), ("f", 0x8)])
@pytest.mark.parametrize("modifier_released_first", [False, True])
def test_a_control_or_alt_chord_does_not_open_the_popup(env, letter, state,
                                                        modifier_released_first):
    root, ed, _ = env
    ed.set_text("res")
    ed.text.mark_set("insert", "end-1c")
    modifier = "Control_L" if state == 0x4 else "Alt_L"
    key(root, ed, "KeyPress", modifier)
    key(root, ed, "KeyPress", letter, state)
    if modifier_released_first:
        key(root, ed, "KeyRelease", modifier, state)
        key(root, ed, "KeyRelease", letter)
    else:
        key(root, ed, "KeyRelease", letter, state)
        key(root, ed, "KeyRelease", modifier, state)
    pause(root)
    assert shown(ed) == []


def test_a_modifier_pressed_during_the_pause_stops_the_popup(env):
    root, ed, _ = env
    press(root, ed, "r", "e", "s", "Control_L")
    pause(root)
    assert shown(ed) == []


def test_shift_during_the_pause_and_retyping_after_a_chord_still_open_it(env):
    root, ed, _ = env
    press(root, ed, "r", "e", "s", "Shift_L")
    pause(root)
    assert shown(ed) == ["result"]
    ed._dismiss_popups()
    ed.set_text("")
    key(root, ed, "KeyPress", "s", 0x4)
    key(root, ed, "KeyRelease", "s", 0x4)
    press(root, ed, "r", "e", "s")
    pause(root)
    assert shown(ed) == ["result"]

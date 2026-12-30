"""The key table: parsing, Tk sequences and agreement with the main window's handlers."""

import tkinter as tk

import pytest

from idlenext.core import keymap
from idlenext.core.keymap import COMMANDS, KeyMap, normalize_key, parse_key, tk_sequences, can_share
from idlenext.core.settings import Settings
from idlenext.ui.main_window import MainWindow


def test_ids_are_unique_and_defaults_parse():
    ids = [c.id for c in COMMANDS]
    assert len(ids) == len(set(ids))
    for c in COMMANDS:
        for key in (c.default, *c.extra):
            if key:
                assert normalize_key(key) == key, (c.id, key)


def test_default_keys_do_not_collide_except_the_shared_ones():
    seen = {}
    for c in COMMANDS:
        for seq in KeyMap().sequences(c.id):
            for other in seen.setdefault(seq, []):
                assert can_share(other, c), f"{seq} used by {other.id} and {c.id}"
            seen[seq].append(c)
    assert {s: [c.id for c in cs] for s, cs in seen.items() if len(cs) > 1} == {
        "<F5>": ["run", "debug_continue"], "<F11>": ["zen_mode", "step_into"],
        "<Control-c>": ["copy", "shell_interrupt"]}  # both built in


@pytest.mark.parametrize("text,seqs", [
    ("Ctrl+N", ["<Control-n>"]),
    ("Ctrl+Shift+S", ["<Control-Shift-S>"]),
    ("Ctrl+/", ["<Control-slash>"]),
    ("Ctrl+=", ["<Control-equal>", "<Control-plus>"]),
    ("Ctrl+-", ["<Control-minus>"]),
    ("Ctrl+0", ["<Control-0>"]),
    ("F5", ["<F5>"]),
    ("Shift+F12", ["<Shift-F12>"]),
    ("Ctrl+Shift+Tab", ["<Control-Shift-Tab>", "<Control-ISO_Left_Tab>"]),
    ("alt+ctrl+k", ["<Control-Alt-k>"]),
    ("Ctrl++", ["<Control-plus>"]),
    ("Ctrl+Space", ["<Control-space>"]),
    ("Ctrl+PageUp", ["<Control-Prior>"]),
])
def test_tk_sequences(text, seqs):
    assert tk_sequences(text) == seqs


@pytest.mark.parametrize("text,canonical", [
    ("ctrl+shift+k", "Ctrl+Shift+K"),
    ("Shift+Ctrl+K", "Ctrl+Shift+K"),
    ("control+f5", "Ctrl+F5"),
    ("Ctrl+space", "Ctrl+Space"),
    ("Ctrl++", "Ctrl++"),
])
def test_normalize_key(text, canonical):
    assert normalize_key(text) == canonical


@pytest.mark.parametrize("text", ["", "   ", "Ctrl+", "Hyper+K", "Ctrl+Shift+ K K"])
def test_parse_key_rejects_malformed(text):
    with pytest.raises(ValueError):
        parse_key(text)


def test_defaults_report_display_and_extras():
    km = KeyMap()
    assert km.display("toggle_comment") == "Ctrl+/"
    assert km.keys("redo") == ["Ctrl+Y", "Ctrl+Shift+Z"]
    assert km.sequences("redo") == ["<Control-y>", "<Control-Shift-Z>"]


def test_every_bindable_command_has_a_handler_and_no_handler_is_orphaned(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    win = MainWindow(root, Settings(tmp_path / "s.json"))
    try:
        handlers = set(win._key_handlers())
        bindable = {c.id for c in keymap.COMMANDS if not c.fixed}
        assert handlers == bindable
    finally:
        win.shell.shutdown()
        root.destroy()


@pytest.mark.parametrize("text", [
    "Ctrl+Key", "Ctrl+KeyPress", "Ctrl+Button", "Ctrl+Enter", "Ctrl+Motion",
    "Ctrl+Destroy", "Ctrl+Any", "Alt+Double", "Ctrl+Shift", "Ctrl+Escapes",
    "Ctrl+F25", "Ctrl+\u20ac", "Ctrl+Key-a"])
def test_parse_key_refuses_tk_event_words_and_unknown_keysyms(text):
    with pytest.raises(ValueError):
        parse_key(text)


@pytest.mark.parametrize("text, shown", [
    ("ctrl+kp_add", "Ctrl+KP_Add"), ("Ctrl+prior", "Ctrl+PageUp"),
    ("Ctrl+f12", "Ctrl+F12"), ("Alt+Print", "Alt+Print"), ("Ctrl+;", "Ctrl+;"),
    ("Ctrl+7", "Ctrl+7"), ("Ctrl+Space", "Ctrl+Space"), ("Ctrl++", "Ctrl++")])
def test_parse_key_accepts_real_keysyms(text, shown):
    assert normalize_key(text) == shown


@pytest.mark.parametrize("text", ["Ctrl+Shift+/", "Alt+Shift+1", "Ctrl+Shift+;", "Ctrl+Alt+Shift+["])
def test_shifted_punctuation_is_refused_because_the_keysym_changes(text):
    assert "Shift changes" in KeyMap(overrides={}).problem("find", text)


def test_shifted_letters_and_function_keys_are_still_accepted():
    km = KeyMap(overrides={})
    assert km.problem("find", "Ctrl+Shift+K") is None
    assert km.problem("find", "Shift+F7") is None
    assert km.problem("find", "Ctrl+?") is None

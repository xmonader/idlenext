"""Ctrl+Plus and Ctrl+Minus are read as Ctrl++ and Ctrl+-, the forms kept and shown."""

import json

import pytest

from idlenext.core.keymap import normalize_key
from idlenext.core.settings import Settings


@pytest.mark.parametrize("text,canonical", [
    ("Ctrl+Plus", "Ctrl++"), ("Ctrl++", "Ctrl++"), ("ctrl+plus", "Ctrl++"),
    ("Ctrl+Minus", "Ctrl+-"), ("Ctrl+-", "Ctrl+-"), ("Alt+Ctrl+MINUS", "Ctrl+Alt+-"),
])
def test_both_spellings_give_one_form(text, canonical):
    assert normalize_key(text) == canonical


@pytest.mark.parametrize("saved,kept", [("Alt+Plus", "Alt++"), ("Alt+Minus", "Alt+-")])
def test_a_saved_word_spelling_is_loaded_and_saved_back_normalized(tmp_path, saved, kept):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"key_bindings": {"find": saved}}))
    settings = Settings(path)
    assert settings.keymap.display("find") == kept
    settings.save()
    assert json.loads(path.read_text())["key_bindings"] == {"find": kept}


def test_the_word_spelling_of_a_default_is_not_an_override(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"key_bindings": {"zoom_out": "Ctrl+Minus"}}))
    km = Settings(path).keymap
    assert km.overrides == {}


def test_zoom_in_saved_as_ctrl_plus_is_kept(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"key_bindings": {"zoom_in": "Ctrl+Plus"}}))
    km = Settings(path).keymap
    assert km.overrides == {"zoom_in": "Ctrl++"}
    assert km.sequences("zoom_in") == ["<Control-plus>"]

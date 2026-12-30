"""Font zoom: Ctrl+=, Ctrl+-, Ctrl+0 change the shown editor font for this session only.

The Preferences font size is the base. Zoom never writes settings.json. Applying a
new font size in Preferences makes it the base and drops the zoom.
"""

import tkinter as tk
import tkinter.font as tkfont

import pytest

from idlenext.core.settings import Settings
from idlenext.ui import main_window as main_window_module
from idlenext.ui.main_window import MainWindow


@pytest.fixture
def env(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.geometry("1200x800")
    settings_file = tmp_path / "settings.json"
    settings = Settings(settings_file)
    settings.save()
    win = MainWindow(root, settings)
    root.update()
    win._new_file()
    root.update()
    yield root, win, settings_file
    try:
        win.shell.shutdown()
        root.destroy()
    except tk.TclError:
        pass


def current_editor(win):
    return win._editors[win.tab_manager.get_current_tab_id()]


def press(root, widget, sequence):
    """Send a key press to ``widget`` the way the keyboard does, then let Tk run it."""
    widget.focus_force()
    root.update()
    widget.event_generate(sequence, when="tail")
    root.update()


def font_size(font_name_or_obj):
    return tkfont.Font(font=font_name_or_obj).cget("size")


def shown_size(win):
    """The editor font size the user sees (zoom included)."""
    return font_size(current_editor(win).text.cget("font"))


def set_preferences_font_size(win, monkeypatch, size):
    """Apply a font size through the real Preferences path (_show_preferences, on_apply)."""
    class FakePreferences:
        def __init__(self, parent, settings, on_apply=None):
            settings.set("font_size", size, save=False)
            on_apply()

    monkeypatch.setattr(main_window_module, "PreferencesDialog", FakePreferences)
    win._show_preferences()


def test_zoom_in_and_out_change_the_shown_size_only(env):
    root, win, _ = env

    press(root, current_editor(win).text, "<Control-equal>")
    assert shown_size(win) == 12

    press(root, current_editor(win).text, "<Control-minus>")
    press(root, current_editor(win).text, "<Control-minus>")
    assert shown_size(win) == 10
    assert win.settings.font_size == 11


def test_ctrl_zero_returns_to_the_preferences_size(env, monkeypatch):
    root, win, _ = env
    set_preferences_font_size(win, monkeypatch, 20)

    press(root, current_editor(win).text, "<Control-equal>")
    press(root, current_editor(win).text, "<Control-equal>")
    assert shown_size(win) == 22

    press(root, current_editor(win).text, "<Control-0>")

    assert shown_size(win) == 20
    assert win.settings.font_size == 20


def test_zoom_clamps_at_8_and_72(env, monkeypatch):
    root, win, _ = env
    set_preferences_font_size(win, monkeypatch, 71)
    press(root, current_editor(win).text, "<Control-equal>")
    assert shown_size(win) == 72
    press(root, current_editor(win).text, "<Control-equal>")
    assert shown_size(win) == 72

    set_preferences_font_size(win, monkeypatch, 9)
    press(root, current_editor(win).text, "<Control-minus>")
    assert shown_size(win) == 8
    press(root, current_editor(win).text, "<Control-minus>")
    assert shown_size(win) == 8


def test_zoom_changes_editor_and_line_number_fonts(env):
    root, win, _ = env
    editor = current_editor(win)

    press(root, editor.text, "<Control-equal>")
    press(root, editor.text, "<Control-equal>")

    assert font_size(editor.text.cget("font")) == 13
    assert font_size(editor.line_numbers._font) == 11


def test_ctrl_minus_in_editor_does_not_insert_text(env):
    root, win, _ = env
    editor = current_editor(win)
    editor.set_text("abc")
    editor.text.mark_set("insert", "end-1c")

    press(root, editor.text, "<Control-minus>")
    assert shown_size(win) == 10
    press(root, editor.text, "<Control-equal>")
    press(root, editor.text, "<Control-0>")

    assert shown_size(win) == 11
    assert editor.text.get("1.0", "end-1c") == "abc"


def test_zoom_is_not_saved_to_settings_file(env):
    root, win, settings_file = env
    for _ in range(3):
        press(root, current_editor(win).text, "<Control-equal>")
    assert shown_size(win) == 14

    assert Settings(settings_file).font_size == 11


def test_zoom_does_not_call_save(env, monkeypatch):
    root, win, _ = env

    saves = []
    monkeypatch.setattr(win.settings, "save", lambda: saves.append(1))
    press(root, current_editor(win).text, "<Control-equal>")
    press(root, current_editor(win).text, "<Control-0>")

    assert shown_size(win) == 11
    assert saves == []


def test_preferences_font_size_becomes_the_base_and_drops_zoom(env, monkeypatch):
    root, win, _ = env
    press(root, current_editor(win).text, "<Control-equal>")
    press(root, current_editor(win).text, "<Control-equal>")
    assert shown_size(win) == 13

    set_preferences_font_size(win, monkeypatch, 15)
    assert shown_size(win) == 15

    press(root, current_editor(win).text, "<Control-equal>")
    assert shown_size(win) == 16
    press(root, current_editor(win).text, "<Control-0>")
    assert shown_size(win) == 15


def test_preferences_without_a_font_change_keeps_zoom(env, monkeypatch):
    root, win, _ = env
    press(root, current_editor(win).text, "<Control-equal>")
    press(root, current_editor(win).text, "<Control-equal>")

    set_preferences_font_size(win, monkeypatch, 11)

    assert shown_size(win) == 13


def test_zoom_menu_and_palette_entries_exist(env):
    _, win, _ = env
    view_menu = win.nametowidget(win.menubar.entrycget(win.menubar.index("View"), "menu"))
    menu_labels = {view_menu.entrycget(i, "label") for i in range(view_menu.index("end") + 1)
                   if view_menu.type(i) == "command"}
    assert {"Zoom in", "Zoom out", "Reset zoom"} <= menu_labels
    palette_names = {c.name for c in win._get_all_commands()}
    assert {"Zoom in", "Zoom out", "Reset zoom"} <= palette_names


# The keypad 0 key (keycode 90) with Ctrl: Num Lock is modifier bit 0x10.
@pytest.mark.parametrize("state", [0x14, 0x04], ids=["numlock-on", "numlock-off"])
def test_ctrl_keypad_keys_zoom_in_out_and_reset(env, state):
    root, win, _ = env
    editor = current_editor(win)
    editor.set_text("abc")

    press(root, editor.text, "<Control-KP_Add>")
    press(root, editor.text, "<Control-KP_Add>")
    assert shown_size(win) == 13
    press(root, editor.text, "<Control-KP_Subtract>")
    assert shown_size(win) == 12
    editor.text.event_generate("<KeyPress>", keycode=90, state=state, when="tail")
    root.update()
    assert shown_size(win) == 11
    assert editor.text.get("1.0", "end-1c") == "abc"


def shell_size(win):
    return font_size(win.shell.text.cget("font"))


def test_zoom_keys_in_the_shell_zoom_the_shell_and_the_editors(env):
    root, win, settings_file = env
    base = shell_size(win)
    assert base == win.settings.get("shell_font_size")

    press(root, win.shell.text, "<Control-equal>")
    press(root, win.shell.text, "<Control-equal>")
    assert shell_size(win) == base + 2
    assert shown_size(win) == 13
    press(root, win.shell.text, "<Control-minus>")
    assert shell_size(win) == base + 1
    press(root, win.shell.text, "<Control-0>")
    assert shell_size(win) == base
    assert shown_size(win) == 11
    assert Settings(settings_file).get("shell_font_size") == base


def test_shell_zoom_survives_a_theme_change_and_new_preferences_size_drops_it(env, monkeypatch):
    root, win, _ = env
    win.settings.set("shell_font_size", 20, save=False)
    win._apply_theme()
    press(root, current_editor(win).text, "<Control-equal>")
    win._set_theme("dark")
    assert shell_size(win) == 21

    class FakePreferences:
        def __init__(self, parent, settings, on_apply=None):
            settings.set("shell_font_size", 14, save=False)
            on_apply()

    monkeypatch.setattr(main_window_module, "PreferencesDialog", FakePreferences)
    win._show_preferences()
    assert shell_size(win) == 14
    assert shown_size(win) == 12  # the editor size did not change, so its zoom stays
    press(root, win.shell.text, "<Control-0>")
    assert (shell_size(win), shown_size(win)) == (14, 11)


def test_each_view_clamps_on_its_own(env, monkeypatch):
    root, win, _ = env
    set_preferences_font_size(win, monkeypatch, 72)
    base = shell_size(win)
    press(root, win.shell.text, "<Control-equal>")
    assert (shown_size(win), shell_size(win)) == (72, base + 1)
    press(root, win.shell.text, "<Control-minus>")
    assert (shown_size(win), shell_size(win)) == (71, base)


@pytest.mark.parametrize("override", [None, "Ctrl++"], ids=["default", "Ctrl++"])
def test_typing_plus_needs_shift_and_still_zooms_in(env, override):
    root, win, _ = env
    if override:
        win.keymap.assign("zoom_in", override)
    # what a US keyboard sends for Ctrl and the "+" key: Shift is held too
    press(root, current_editor(win).text, "<Control-Shift-plus>")
    assert shown_size(win) == 12
    press(root, win.shell.text, "<Control-Shift-plus>")
    assert shown_size(win) == 13

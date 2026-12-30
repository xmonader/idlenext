"""Preferences Keys page and the key capture dialog."""

import json
import tkinter as tk

import pytest

from idlenext.core.keymap import COMMANDS, KeyMap
from idlenext.core.settings import Settings
from idlenext.ui.dialogs.key_capture import KeyCaptureDialog, event_to_key
from idlenext.ui.dialogs.keys_page import KeysPage
from idlenext.ui.dialogs.preferences import PreferencesDialog
from idlenext.ui.main_window import MainWindow

CONTROL, SHIFT, ALT = 0x4, 0x1, 0x8


# -- turning a key press into a key ----------------------------------------------

@pytest.mark.parametrize("keysym,state,expected", [
    ("K", CONTROL | SHIFT, "Ctrl+Shift+K"),
    ("k", CONTROL, "Ctrl+K"),
    ("slash", CONTROL, "Ctrl+/"),
    ("exclam", CONTROL | SHIFT, "Ctrl+!"),
    ("F5", 0, "F5"),
    ("F5", SHIFT, "Shift+F5"),
    ("Tab", CONTROL, "Ctrl+Tab"),
    ("ISO_Left_Tab", CONTROL | SHIFT, "Ctrl+Shift+Tab"),
    ("ISO_Left_Tab", SHIFT, "Shift+Tab"),
    ("Prior", CONTROL, "Ctrl+PageUp"),
    ("space", CONTROL, "Ctrl+Space"),
    ("Return", ALT, "Alt+Return"),
    ("a", 0, "A"),
    ("1", CONTROL, "Ctrl+1"),
])
def test_event_to_key(keysym, state, expected):
    assert event_to_key(keysym, state) == expected


@pytest.mark.parametrize("keysym", ["Control_L", "Shift_R", "Alt_L", "Caps_Lock", "Super_L"])
def test_modifier_presses_alone_record_nothing(keysym):
    assert event_to_key(keysym, CONTROL) is None


# -- fixtures --------------------------------------------------------------------

@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    r.geometry("900x600")
    yield r
    try:
        r.destroy()
    except tk.TclError:
        pass


@pytest.fixture
def page(root, tmp_path):
    staged = KeyMap(overrides={})
    p = KeysPage(root, staged)
    p.pack(fill="both", expand=True)
    root.update()
    return p


def swap_answers(page, monkeypatch, answer):
    asked = []
    monkeypatch.setattr(page, "_ask_swap", lambda *a: asked.append(a) or answer)
    return asked


# -- the page --------------------------------------------------------------------

def test_every_command_is_listed_with_its_key(page):
    assert page.visible_ids() == [c.id for c in COMMANDS]
    assert page.row_text("toggle_comment") == ("Toggle comment", "Edit", "Ctrl+/")
    assert page.row_text("copy")[1] == "Built in"


def test_filter_matches_label_menu_and_key(page):
    page.filter_var.set("comment")
    assert page.visible_ids() == ["toggle_comment"]
    page.filter_var.set("ctrl+shift+f")
    assert page.visible_ids() == ["find_in_files"]
    page.filter_var.set("debug step")
    assert page.visible_ids() == ["step_into", "step_over", "step_out"]
    page.filter_var.set("zzz")
    assert page.visible_ids() == []
    page.filter_var.set("")
    assert len(page.visible_ids()) == len(COMMANDS)


def test_assign_key_updates_the_row_and_marks_it_changed(page):
    assert page.assign_key("toggle_comment", "Ctrl+Shift+K") is True
    assert page.row_text("toggle_comment")[2] == "Ctrl+Shift+K"
    assert "changed" in page.tree.item("toggle_comment", "tags")
    assert page.selected_id() == "toggle_comment"
    assert page.message_var.get() == ""


@pytest.mark.parametrize("key", ["K", "Return", "BackSpace", "Up", "Shift+K"])
def test_plain_text_keys_are_refused_with_a_message(page, key):
    assert page.assign_key("toggle_comment", key) is False
    assert "Ctrl or Alt" in page.message_var.get()
    assert page.row_text("toggle_comment")[2] == "Ctrl+/"


def test_a_key_tk_cannot_bind_is_refused(page):
    assert page.assign_key("toggle_comment", "Ctrl+Bogus") is False
    assert "not a key" in page.message_var.get()
    assert page.row_text("toggle_comment")[2] == "Ctrl+/"


def test_conflict_asks_and_cancel_changes_nothing(page, monkeypatch):
    asked = swap_answers(page, monkeypatch, False)
    assert page.assign_key("toggle_comment", "Ctrl+F") is False
    assert asked == [("Toggle comment", "Ctrl+F", "Find")]
    assert page.row_text("toggle_comment")[2] == "Ctrl+/"
    assert page.row_text("find")[2] == "Ctrl+F"
    assert page.message_var.get() == "No change."


def test_conflict_swap_exchanges_the_keys(page, monkeypatch):
    swap_answers(page, monkeypatch, True)
    assert page.assign_key("toggle_comment", "Ctrl+F") is True
    assert page.row_text("toggle_comment")[2] == "Ctrl+F"
    assert page.row_text("find")[2] == "Ctrl+/"


def test_a_built_in_key_is_never_offered_for_swap(page, monkeypatch):
    asked = swap_answers(page, monkeypatch, True)
    assert page.assign_key("find", "Ctrl+C") is False
    assert asked == []
    assert "built-in" in page.message_var.get()


def test_built_in_commands_cannot_be_changed(page, monkeypatch):
    opened = []
    monkeypatch.setattr("idlenext.ui.dialogs.keys_page.KeyCaptureDialog",
                        lambda *a, **k: opened.append(a))
    page.select("copy")
    page.change_selected()
    assert opened == []
    assert "built-in" in page.message_var.get()


def test_reset_selected_restores_one_command(page):
    page.assign_key("toggle_comment", "Ctrl+Shift+K")
    page.assign_key("find", "Ctrl+Shift+J")
    page.select("toggle_comment")
    page.reset_selected()
    assert page.row_text("toggle_comment")[2] == "Ctrl+/"
    assert page.row_text("find")[2] == "Ctrl+Shift+J"


def test_reset_button_is_off_for_an_unchanged_command(page):
    page.select("find")
    assert "disabled" in page.reset_button.state()
    page.assign_key("find", "Ctrl+Shift+J")
    page.select("find")
    assert "disabled" not in page.reset_button.state()


def test_reset_all_restores_every_command(page):
    page.assign_key("toggle_comment", "Ctrl+Shift+K")
    page.assign_key("find", "Ctrl+Shift+J")
    page.reset_all()
    assert page.keymap.overrides == {}
    assert page.row_text("find")[2] == "Ctrl+F"
    assert "disabled" in page.reset_all_button.state()


def test_reset_after_a_swap_puts_both_back(page, monkeypatch):
    swap_answers(page, monkeypatch, True)
    page.assign_key("toggle_comment", "Ctrl+F")
    page.select("toggle_comment")
    page.reset_selected()
    assert page.keymap.overrides == {}


def test_reset_asks_when_the_default_key_went_elsewhere(page, monkeypatch):
    swap_answers(page, monkeypatch, True)
    page.assign_key("find", "Ctrl+Shift+J")          # find leaves Ctrl+F
    page.assign_key("replace", "Ctrl+F")             # replace takes it (no clash: Ctrl+F is free)
    asked = swap_answers(page, monkeypatch, False)
    page.select("find")
    page.reset_selected()
    assert asked and page.row_text("find")[2] == "Ctrl+Shift+J"


# -- the capture dialog ----------------------------------------------------------

def press_in(root, dialog, seq):
    dialog.focus_force()
    root.update()
    dialog.event_generate(seq)
    root.update()


def test_capture_dialog_records_the_next_key_with_modifiers(root):
    got = []
    dlg = KeyCaptureDialog(root, "Toggle comment", got.append)
    root.update()
    press_in(root, dlg, "<Control-Shift-K>")
    assert got == ["Ctrl+Shift+K"]
    assert not dlg.winfo_exists()


def test_capture_dialog_records_function_and_return_keys(root):
    got = []
    dlg = KeyCaptureDialog(root, "x", got.append)
    root.update()
    press_in(root, dlg, "<F8>")
    dlg = KeyCaptureDialog(root, "x", got.append)
    root.update()
    press_in(root, dlg, "<Control-Return>")
    assert got == ["F8", "Ctrl+Return"]


def test_escape_cancels_the_capture(root):
    got = []
    dlg = KeyCaptureDialog(root, "x", got.append)
    root.update()
    press_in(root, dlg, "<Escape>")
    assert got == []
    assert not dlg.winfo_exists()


def test_a_bare_modifier_does_not_finish_the_capture(root):
    got = []
    dlg = KeyCaptureDialog(root, "x", got.append)
    root.update()
    press_in(root, dlg, "<KeyPress-Control_L>")
    assert got == [] and dlg.winfo_exists()
    dlg.destroy()


def test_change_button_opens_capture_and_assigns(root, page):
    page.select("toggle_comment")
    page.change_selected()
    root.update()
    dlg = [w for w in root.winfo_children() if isinstance(w, KeyCaptureDialog)][0]
    press_in(root, dlg, "<Control-Shift-K>")
    assert page.row_text("toggle_comment")[2] == "Ctrl+Shift+K"


def test_plain_letter_captured_is_refused_in_the_page(root, page):
    page.select("toggle_comment")
    page.change_selected()
    root.update()
    dlg = [w for w in root.winfo_children() if isinstance(w, KeyCaptureDialog)][0]
    press_in(root, dlg, "<KeyPress-q>")
    assert page.row_text("toggle_comment")[2] == "Ctrl+/"
    assert "Ctrl or Alt" in page.message_var.get()


# -- Preferences -----------------------------------------------------------------

def test_preferences_has_a_keys_tab(root, tmp_path):
    d = PreferencesDialog(root, Settings(tmp_path / "s.json"))
    d.update()
    tabs = [d.notebook.tab(t, "text") for t in d.notebook.tabs()]
    assert tabs == ["General", "Keys"]
    d.destroy()


def test_ok_saves_the_changed_key_and_a_fresh_load_sees_it(root, tmp_path):
    path = tmp_path / "s.json"
    st = Settings(path)
    d = PreferencesDialog(root, st)
    d.update()
    d.keys_page.assign_key("toggle_comment", "Ctrl+Shift+K")
    assert st.keymap.display("toggle_comment") == "Ctrl+/"  # staged until Apply or OK
    d._ok()
    assert json.loads(path.read_text())["key_bindings"] == {"toggle_comment": "Ctrl+Shift+K"}
    assert Settings(path).keymap.display("toggle_comment") == "Ctrl+Shift+K"


def test_cancel_discards_the_staged_keys(root, tmp_path):
    st = Settings(tmp_path / "s.json")
    d = PreferencesDialog(root, st)
    d.update()
    d.keys_page.assign_key("toggle_comment", "Ctrl+Shift+K")
    d._cancel_dialog()
    assert st.keymap.overrides == {}


def test_a_bad_general_field_blocks_the_keys_too(root, tmp_path):
    st = Settings(tmp_path / "s.json")
    d = PreferencesDialog(root, st)
    d.update()
    d.keys_page.assign_key("toggle_comment", "Ctrl+Shift+K")
    d.fontsize_var.set("abc")
    d._ok()
    assert st.keymap.overrides == {}
    assert d.notebook.select() == str(d._page)
    d.destroy()


def test_reset_to_defaults_resets_the_keys_page(root, tmp_path):
    st = Settings(tmp_path / "s.json")
    st.keymap.assign("find", "Ctrl+Shift+K")
    d = PreferencesDialog(root, st)
    d.update()
    assert d.keys_page.row_text("find")[2] == "Ctrl+Shift+K"
    d._reset()
    assert d.keys_page.row_text("find")[2] == "Ctrl+F"
    d.destroy()


# -- the whole path: Preferences -> window -----------------------------------------

@pytest.fixture
def app(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.geometry("1000x700")
    win = MainWindow(root, Settings(tmp_path / "settings.json"))
    root.update()
    yield root, win
    try:
        win.shell.shutdown()
        root.destroy()
    except tk.TclError:
        pass


def test_changing_toggle_comment_in_preferences_applies_to_the_open_editor(app):
    root, win = app
    ed = win._get_current_editor()
    ed.set_text("x = 1\n")
    win._show_preferences()
    root.update()
    prefs = [w for w in root.winfo_children() if isinstance(w, PreferencesDialog)][0]
    page = prefs.keys_page
    page.select("toggle_comment")
    page.change_selected()
    root.update()
    cap = [w for w in prefs.winfo_children() if isinstance(w, KeyCaptureDialog)][0]
    press_in(root, cap, "<Control-Shift-K>")
    prefs._ok()
    root.update()

    ed.text.focus_force()
    root.update()
    ed.text.event_generate("<Control-slash>")
    root.update()
    assert ed.get_text() == "x = 1\n"
    ed.text.event_generate("<Control-Shift-K>")
    root.update()
    assert ed.get_text() == "# x = 1\n"
    edit = win.nametowidget(win.menubar.entrycget(win.menubar.index("Edit"), "menu"))
    assert edit.entrycget(edit.index("Toggle comment"), "accelerator") == "Ctrl+Shift+K"

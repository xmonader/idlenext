"""Changed keys: stored in settings, applied to bindings, menus, palette and the F1 window."""

import json
import itertools
import logging
import tkinter as tk

import pytest

from idlenext.core.keymap import KeyMap
from idlenext.core.keymap import can_share
from idlenext.core.settings import Settings
from idlenext.ui.dialogs.shortcuts import shortcut_rows
from idlenext.ui.main_window import MainWindow


# -- the key map on its own ----------------------------------------------------

def test_assign_changes_the_key_and_reset_restores_it(tmp_path):
    km = Settings(tmp_path / "s.json").keymap
    km.assign("toggle_comment", "ctrl+shift+k")
    assert km.display("toggle_comment") == "Ctrl+Shift+K"
    assert km.sequences("toggle_comment") == ["<Control-Shift-K>"]
    assert not km.is_default("toggle_comment")
    km.reset("toggle_comment")
    assert km.display("toggle_comment") == "Ctrl+/"
    assert km.is_default("toggle_comment")


def test_only_overrides_are_stored_and_survive_a_fresh_load(tmp_path):
    path = tmp_path / "s.json"
    st = Settings(path)
    st.keymap.assign("toggle_comment", "Ctrl+Shift+K")
    st.save()
    assert json.loads(path.read_text())["key_bindings"] == {"toggle_comment": "Ctrl+Shift+K"}
    fresh = Settings(path)
    assert fresh.keymap.display("toggle_comment") == "Ctrl+Shift+K"
    assert fresh.keymap.display("find") == "Ctrl+F"


def test_assigning_the_default_key_stores_nothing(tmp_path):
    st = Settings(tmp_path / "s.json")
    st.keymap.assign("find", "Ctrl+Shift+K")
    st.keymap.assign("find", "Ctrl+F")
    assert st.get("key_bindings") == {}


def test_conflict_is_reported_and_assign_refuses_without_swap(tmp_path):
    km = Settings(tmp_path / "s.json").keymap
    assert km.conflict("toggle_comment", "Ctrl+F") == "find"
    assert km.conflict("toggle_comment", "Ctrl+Shift+K") is None
    with pytest.raises(ValueError, match="already used by Find"):
        km.assign("toggle_comment", "Ctrl+F")
    assert km.display("toggle_comment") == "Ctrl+/"


def test_conflict_sees_aliases_and_extra_keys(tmp_path):
    km = Settings(tmp_path / "s.json").keymap
    assert km.conflict("find", "Ctrl++") == "zoom_in"          # zoom in also binds plus
    assert km.conflict("find", "Ctrl+Shift+Z") == "redo"       # redo's second default
    assert km.conflict("zoom_in", "Ctrl+Shift+Tab") == "previous_tab"


def test_swap_exchanges_the_two_keys(tmp_path):
    km = Settings(tmp_path / "s.json").keymap
    km.assign("toggle_comment", "Ctrl+F", swap=True)
    assert km.display("toggle_comment") == "Ctrl+F"
    assert km.display("find") == "Ctrl+/"


def test_swap_with_a_built_in_key_is_refused(tmp_path):
    km = Settings(tmp_path / "s.json").keymap
    with pytest.raises(ValueError, match="built-in"):
        km.assign("find", "Ctrl+C", swap=True)
    assert km.display("find") == "Ctrl+F"


@pytest.mark.parametrize("key", ["K", "Return", "BackSpace", "Up", "Space", "Shift+K", "Tab",
                                 "Escape", "Delete", "Home"])
def test_plain_text_keys_are_refused(tmp_path, key):
    km = Settings(tmp_path / "s.json").keymap
    with pytest.raises(ValueError, match="Ctrl or Alt"):
        km.assign("find", key)
    assert km.display("find") == "Ctrl+F"


@pytest.mark.parametrize("key", ["F8", "Shift+F8", "Ctrl+K", "Alt+K", "Ctrl+Return", "Ctrl+Up"])
def test_modified_and_function_keys_are_allowed(tmp_path, key):
    km = Settings(tmp_path / "s.json").keymap
    km.assign("find", key)
    assert km.display("find") != "Ctrl+F"


def test_built_in_commands_cannot_be_changed(tmp_path):
    km = Settings(tmp_path / "s.json").keymap
    with pytest.raises(ValueError, match="built-in"):
        km.assign("copy", "Ctrl+Shift+K")


def test_reset_all_drops_every_override(tmp_path):
    km = Settings(tmp_path / "s.json").keymap
    km.assign("find", "Ctrl+Shift+K")
    km.assign("replace", "Ctrl+Shift+J")
    km.reset_all()
    assert km.overrides == {}


def test_settings_reset_reloads_the_keymap(tmp_path):
    st = Settings(tmp_path / "s.json")
    st.keymap.assign("find", "Ctrl+Shift+K")
    seen = []
    st.keymap.subscribe(lambda: seen.append(st.keymap.display("find")))
    st.reset()
    assert seen == ["Ctrl+F"]


def test_listeners_hear_changes_until_they_unsubscribe(tmp_path):
    km = Settings(tmp_path / "s.json").keymap
    calls = []
    off = km.subscribe(lambda: calls.append(1))
    km.assign("find", "Ctrl+Shift+K")
    km.assign("find", "Ctrl+Shift+K")  # no change, no call
    off()
    km.reset("find")
    assert calls == [1]


@pytest.mark.parametrize("saved,why", [
    ({"no_such_command": "Ctrl+K"}, "unknown command"),
    ({"find": 5}, "not text"),
    ({"find": "Hyper+K"}, "Unknown modifier"),
    ({"find": "K"}, "Ctrl or Alt"),
    ({"find": ""}, "empty"),
    ({"copy": "Ctrl+K"}, "built-in"),
    ({"find": "Ctrl+H"}, "another command uses it"),
])
def test_bad_saved_keys_are_ignored_with_a_warning(tmp_path, caplog, saved, why):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"key_bindings": saved, "font_size": 14}))
    with caplog.at_level(logging.WARNING):
        st = Settings(path)
        km = st.keymap
    assert km.overrides == {}
    assert km.display("find") == "Ctrl+F"
    assert why in caplog.text
    assert st.get("font_size") == 14  # the rest of the file still loads
    assert st.get("key_bindings") == {}


def test_key_bindings_of_the_wrong_type_fall_back_to_defaults(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"key_bindings": ["Ctrl+K"]}))
    assert Settings(path).keymap.overrides == {}


def test_one_bad_entry_does_not_drop_the_good_ones(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"key_bindings": {"find": "Ctrl+Shift+K", "bogus": "Ctrl+J"}}))
    assert Settings(path).keymap.overrides == {"find": "Ctrl+Shift+K"}


def test_two_saved_commands_on_one_key_both_fall_back(tmp_path, caplog):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"key_bindings": {"find": "Ctrl+J", "replace": "Ctrl+J"}}))
    with caplog.at_level(logging.WARNING):
        km = Settings(path).keymap
    assert km.overrides == {}
    assert "another command uses it" in caplog.text


def test_a_saved_swap_is_valid(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"key_bindings": {"find": "Ctrl+H", "replace": "Ctrl+F"}}))
    km = Settings(path).keymap
    assert (km.display("find"), km.display("replace")) == ("Ctrl+H", "Ctrl+F")


def test_detached_copy_does_not_touch_settings(tmp_path):
    st = Settings(tmp_path / "s.json")
    staged = KeyMap(overrides=st.keymap.overrides)
    staged.assign("find", "Ctrl+Shift+K")
    assert st.keymap.display("find") == "Ctrl+F"
    st.keymap.replace(staged.overrides)
    assert st.keymap.display("find") == "Ctrl+Shift+K"


# -- the running window --------------------------------------------------------

def make_window(tmp_path, saved=None):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.geometry("1000x700")
    path = tmp_path / "settings.json"
    if saved is not None:
        path.write_text(json.dumps({"key_bindings": saved}))
    win = MainWindow(root, Settings(path))
    root.update()
    return root, win


@pytest.fixture
def env(tmp_path):
    root, win = make_window(tmp_path)
    yield root, win
    try:
        win.shell.shutdown()
        root.destroy()
    except tk.TclError:
        pass


def press(root, widget, seq):
    widget.focus_force()
    root.update()
    widget.event_generate(seq)
    root.update()


def menu_accelerator(win, menu_label, entry_label):
    menu = win.nametowidget(win.menubar.entrycget(win.menubar.index(menu_label), "menu"))
    return menu.entrycget(menu.index(entry_label), "accelerator")


def test_new_key_runs_the_command_and_the_old_key_does_not(env):
    root, win = env
    ed = win._get_current_editor()
    ed.set_text("x = 1\n")
    win.keymap.assign("toggle_comment", "Ctrl+Shift+K")
    press(root, ed.text, "<Control-slash>")
    assert ed.get_text() == "x = 1\n"
    press(root, ed.text, "<Control-Shift-K>")
    assert ed.get_text() == "# x = 1\n"


def test_new_key_works_while_the_shell_has_focus(env, monkeypatch):
    root, win = env
    calls = []
    monkeypatch.setattr(win, "_show_find", lambda: calls.append("find"))
    win.keymap.assign("find", "Ctrl+Shift+K")
    press(root, win.shell.text, "<Control-f>")
    assert calls == []
    press(root, win.shell.text, "<Control-Shift-K>")
    assert calls == ["find"]


def test_function_key_can_be_moved(env, monkeypatch):
    root, win = env
    calls = []
    monkeypatch.setattr(win, "_toggle_breakpoint", lambda: calls.append(1))
    win.keymap.assign("toggle_breakpoint", "F8")
    press(root, win.parent, "<F9>")
    assert calls == []
    press(root, win.parent, "<F8>")
    assert calls == [1]


def test_aliases_follow_the_command(env, monkeypatch):
    root, win = env
    ed = win._get_current_editor()
    calls = []
    monkeypatch.setattr(win, "_zoom_in", lambda: calls.append(1))
    win.keymap.assign("zoom_in", "Ctrl+J")
    press(root, ed.text, "<Control-equal>")
    press(root, ed.text, "<Control-plus>")
    assert calls == []
    press(root, ed.text, "<Control-j>")
    assert calls == [1]


def test_swapped_keys_both_work(env, monkeypatch):
    root, win = env
    ed = win._get_current_editor()
    calls = []
    monkeypatch.setattr(win, "_show_find", lambda: calls.append("find"))
    monkeypatch.setattr(win, "_show_replace", lambda: calls.append("replace"))
    win.keymap.assign("find", "Ctrl+H", swap=True)
    press(root, ed.text, "<Control-h>")
    press(root, ed.text, "<Control-f>")
    assert calls == ["find", "replace"]


def test_next_tab_key_can_be_moved(env):
    root, win = env
    win._new_file()
    root.update()
    ed = win._get_current_editor()
    first = win.tab_manager.get_current_tab_id()
    win.keymap.assign("next_tab", "Ctrl+J")
    press(root, ed.text, "<Control-Tab>")
    assert win.tab_manager.get_current_tab_id() == first
    press(root, win._get_current_editor().text, "<Control-j>")
    assert win.tab_manager.get_current_tab_id() != first


def test_a_tab_opened_after_the_change_uses_the_new_keys(env):
    root, win = env
    win.keymap.assign("toggle_comment", "Ctrl+Shift+K")
    win._new_file()
    ed = win._get_current_editor()
    ed.set_text("y = 2\n")
    press(root, ed.text, "<Control-slash>")
    assert ed.get_text() == "y = 2\n"
    press(root, ed.text, "<Control-Shift-K>")
    assert ed.get_text() == "# y = 2\n"


def test_menu_accelerator_text_follows_the_key(env):
    _, win = env
    assert menu_accelerator(win, "Edit", "Toggle comment") == "Ctrl+/"
    win.keymap.assign("toggle_comment", "Ctrl+Shift+K")
    assert menu_accelerator(win, "Edit", "Toggle comment") == "Ctrl+Shift+K"
    win.keymap.reset("toggle_comment")
    assert menu_accelerator(win, "Edit", "Toggle comment") == "Ctrl+/"


def test_run_and_continue_keys_show_separately(env):
    _, win = env
    win.keymap.assign("run", "F7")
    assert menu_accelerator(win, "Run", "Run file") == "F7"
    assert menu_accelerator(win, "Debug", "Continue") == "F5"


def test_palette_shows_the_new_key(env):
    _, win = env
    win.keymap.assign("toggle_comment", "Ctrl+Shift+K")
    palette = {c.name: c.shortcut for c in win._get_all_commands()}
    assert palette["Toggle comment"] == "Ctrl+Shift+K"


def test_f1_window_rows_show_the_new_key(env):
    _, win = env
    win.keymap.assign("toggle_comment", "Ctrl+Shift+K")
    rows = [(r.group, r.label, r.shortcut)
            for r in shortcut_rows(win.menubar, win._get_all_commands())]
    assert ("Edit", "Toggle comment", "Ctrl+Shift+K") in rows
    assert not any(r[2] == "Ctrl+/" for r in rows)


def test_welcome_hints_show_the_new_key(env):
    root, win = env
    win.keymap.assign("new_file", "Ctrl+Shift+K")
    win.welcome.refresh()
    texts = [label.cget("text") for label, _ in win.welcome._key_labels]
    assert "Ctrl+Shift+K" in texts and "Ctrl+N" not in texts


def test_reset_through_settings_reaches_the_window(env):
    root, win = env
    win.keymap.assign("toggle_comment", "Ctrl+Shift+K")
    win.settings.reset()
    assert menu_accelerator(win, "Edit", "Toggle comment") == "Ctrl+/"
    ed = win._get_current_editor()
    ed.set_text("z = 3\n")
    press(root, ed.text, "<Control-slash>")
    assert ed.get_text() == "# z = 3\n"


def test_window_starts_with_saved_keys(tmp_path):
    root, win = make_window(tmp_path, {"toggle_comment": "Ctrl+Shift+K"})
    try:
        assert menu_accelerator(win, "Edit", "Toggle comment") == "Ctrl+Shift+K"
        ed = win._get_current_editor()
        ed.set_text("w = 4\n")
        press(root, ed.text, "<Control-slash>")
        assert ed.get_text() == "w = 4\n"
        press(root, ed.text, "<Control-Shift-K>")
        assert ed.get_text() == "# w = 4\n"
    finally:
        win.shell.shutdown()
        root.destroy()


def test_an_unknown_key_name_is_ignored_at_startup(tmp_path, caplog):
    with caplog.at_level(logging.WARNING):
        root, win = make_window(tmp_path, {"toggle_comment": "Ctrl+Bogus",
                                           "find": "Ctrl+Shift+K"})
    try:
        assert "not a key name" in caplog.text
        assert menu_accelerator(win, "Edit", "Toggle comment") == "Ctrl+/"
        assert menu_accelerator(win, "Edit", "Find\u2026") == "Ctrl+Shift+K"
        assert win.settings.get("key_bindings") == {"find": "Ctrl+Shift+K"}
    finally:
        win.shell.shutdown()
        root.destroy()


def test_a_destroyed_window_stops_listening(tmp_path):
    root, win = make_window(tmp_path)
    km = win.keymap
    win.shell.shutdown()
    win.destroy()
    root.update()
    km.assign("find", "Ctrl+Shift+K")  # must not raise or touch the dead window
    root.destroy()


def test_ctrl_k_is_still_harmless_in_the_editor_but_can_be_assigned(env):
    root, win = env
    ed = win._get_current_editor()
    ed.set_text("abc\n")
    ed.text.mark_set("insert", "1.1")
    press(root, ed.text, "<Control-k>")
    assert ed.get_text() == "abc\n"
    win.keymap.assign("find", "Ctrl+K")
    calls = []
    win._show_find = lambda: calls.append(1)
    press(root, ed.text, "<Control-k>")
    assert calls == [1]


def _no_two_commands_share_a_sequence(km):
    owners = {}
    for command in km.commands():
        for seq in km.sequences(command.id):
            owners.setdefault(seq, []).append(command)
    return {s: [c.id for c in cs] for s, cs in owners.items()
            if any(not can_share(a, b) for a, b in itertools.combinations(cs, 2))}


def test_reset_never_leaves_two_commands_on_one_key(tmp_path):
    km = Settings(tmp_path / "s.json").keymap
    km.assign("zoom_in", "Ctrl+Shift+Z", swap=True)
    km.reset("redo")
    assert _no_two_commands_share_a_sequence(km) == {}
    assert km.keys("redo") == ["Ctrl+Y", "Ctrl+Shift+Z"]
    assert km.is_default("zoom_in")


def test_reset_resolves_a_clash_with_an_extra_key(tmp_path):
    km = Settings(tmp_path / "s.json").keymap
    km.assign("find", "Ctrl++", swap=True)
    km.reset("zoom_in")
    assert _no_two_commands_share_a_sequence(km) == {}


def test_a_hand_edited_tk_event_word_does_not_break_cut(tmp_path):
    # {"find": "Ctrl+Key"} used to bind <Control-Key>, which matched Ctrl+X.
    root, win = make_window(tmp_path, {"find": "Ctrl+Key"})
    try:
        win._new_file()
        editor = win._get_current_editor()
        found = []
        win._show_find = lambda: found.append(1)
        editor.text.insert("1.0", "hello")
        editor.text.tag_add("sel", "1.0", "end-1c")
        editor.text.focus_force()
        root.update()
        editor.text.event_generate("<Control-x>")
        root.update()
        assert win.keymap.overrides == {}
        assert found == []
        assert editor.text.get("1.0", "end-1c") == ""
    finally:
        win.shell.shutdown()
        root.destroy()


def test_shadow_sequences_cover_extra_modifiers_but_not_owned_keys():
    from idlenext.core.keymap import shadow_sequences
    out = shadow_sequences(["<F5>", "<Shift-F5>", "<Control-s>"])
    assert "<Shift-F5>" not in out and "<Control-Shift-F5>" in out
    assert "<Alt-Shift-F5>" in out and "<Control-Alt-s>" in out
    assert not any("Shift" in s and s.endswith("-s>") for s in out)
    assert len(out) == len(set(out))
    # X sends Shift together with ISO_Left_Tab, so that pattern must stay unshadowed
    assert "<Control-Shift-ISO_Left_Tab>" not in shadow_sequences(["<Control-ISO_Left_Tab>"])


def test_unbinding_a_key_does_not_let_the_bare_key_fire_on_the_shifted_one(tmp_path):
    root, win = make_window(tmp_path)
    try:
        win._new_file()
        root.update()
        calls = []
        win._run_or_debug = lambda: calls.append("run")
        win._stop_debug = lambda: calls.append("stop")
        win._goto_definition = lambda: calls.append("goto")
        win._find_references = lambda: calls.append("refs")
        editor = win._get_current_editor()
        editor.text.focus_force()
        root.update()
        for seq, want in (("<Shift-F5>", "stop"), ("<Shift-F12>", "refs"), ("<F5>", "run")):
            calls.clear()
            editor.text.event_generate(seq)
            root.update()
            assert calls == [want], (seq, calls)
        win.keymap.assign("stop_debug", "Ctrl+K")
        win.keymap.assign("find_references", "Ctrl+J")
        root.update()
        for seq, want in (("<Shift-F5>", []), ("<Shift-F12>", []), ("<F5>", ["run"]),
                          ("<Control-k>", ["stop"]), ("<Control-j>", ["refs"])):
            calls.clear()
            editor.text.event_generate(seq)
            root.update()
            assert calls == want, (seq, calls)
    finally:
        win.shell.shutdown()
        root.destroy()


def test_moving_toggle_comment_onto_ctrl_k_and_back_keeps_the_kill_line_swallow(tmp_path):
    root, win = make_window(tmp_path)
    try:
        win._new_file()
        editor = win._get_current_editor()

        def press_ctrl_k():
            editor.text.delete("1.0", "end")
            editor.text.insert("1.0", "hello world\nsecond")
            editor.text.mark_set("insert", "1.3")
            editor.text.focus_force()
            root.update()
            editor.text.event_generate("<Control-k>")
            root.update()
            return editor.text.get("1.0", "end-1c")

        assert press_ctrl_k() == "hello world\nsecond"
        win.keymap.assign("toggle_comment", "Ctrl+K")
        root.update()
        assert press_ctrl_k().startswith("# hello world")
        win.keymap.reset("toggle_comment")
        root.update()
        assert press_ctrl_k() == "hello world\nsecond"
    finally:
        win.shell.shutdown()
        root.destroy()

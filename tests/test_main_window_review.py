"""Regression tests for MainWindow find/replace, path identity and save handling."""

import re
import tkinter as tk
from tkinter import messagebox

import pytest

from idlenext.core.settings import Settings
from idlenext.ui.main_window import MainWindow


@pytest.fixture
def env(tmp_path, monkeypatch):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    win = MainWindow(root, Settings(tmp_path / "settings.json"))
    for name in ("showerror", "showwarning", "showinfo"):
        monkeypatch.setattr(messagebox, name, lambda *a, **k: None)
    yield root, win
    try:
        win.shell.shutdown()
        root.destroy()
    except tk.TclError:
        pass


def new_editor(win, text):
    win._new_file()
    ed = win._get_current_editor()
    ed.set_text(text)
    return ed


def test_replace_all_honours_case_sensitive(env):
    _, win = env
    ed = new_editor(win, "Foo foo FOO\n")
    assert win._do_replace_all("foo", "bar", True) == 1
    assert ed.get_text() == "Foo bar FOO\n"
    assert win._do_replace_all("foo", "x", False) == 2
    assert ed.get_text() == "x bar x\n"


def test_find_regex_selects_match_length(env):
    _, win = env
    ed = new_editor(win, "abc 12345 def\n")
    ed.text.mark_set("insert", "1.0")
    win._do_find(r"\d+", False, True)
    assert ed.text.get("sel.first", "sel.last") == "12345"


def test_replace_all_regex(env):
    _, win = env
    ed = new_editor(win, "a1 b22 c333\n")
    assert win._do_replace_all(r"\d+", "#", False, True) == 3
    assert ed.get_text() == "a# b# c#\n"
    with pytest.raises(re.error):  # invalid regex propagates to the dialog
        win._do_replace_all("(", "x", False, True)


def test_replace_regex_and_literal_flag(env):
    _, win = env
    ed = new_editor(win, "a.b axb\n")
    ed.text.mark_set("insert", "1.0")
    assert win._do_replace("a.b", "Z", False, False) == 1
    assert ed.get_text() == "Z axb\n"  # literal: '.' not a wildcard
    ed.set_text("axb a.b\n")
    assert win._do_replace("a.b", "Z", False, True) == 1
    assert ed.get_text() == "Z a.b\n"  # regex: '.' matches x


def test_dialog_passes_regex_flag(env):
    from idlenext.ui.dialogs.find_replace import FindReplaceDialog
    root, _ = env
    got = []
    dlg = FindReplaceDialog(root, on_replace=lambda *a: got.append(a) or 1,
                            on_replace_all=lambda *a: got.append(a) or 1)
    dlg.find_var.set("x"); dlg.replace_var.set("y"); dlg.regex_var.set(True)
    dlg._do_replace(); dlg._do_replace_all()
    assert got == [("x", "y", False, True)] * 2
    dlg.destroy()


def test_replace_hits_match_at_cursor_and_selection(env):
    _, win = env
    ed = new_editor(win, "foo foo\n")
    ed.text.mark_set("insert", "1.0")
    assert win._do_replace("foo", "X", False) == 1
    assert ed.get_text() == "X foo\n"
    ed.text.tag_add("sel", "1.2", "1.5")  # selection is the match itself
    ed.text.mark_set("insert", "1.5")
    assert win._do_replace("foo", "Y", False) == 1
    assert ed.get_text() == "X Y\n"
    ed.text.tag_add("sel", "1.0", "1.1")  # selection "X" matches
    assert win._do_replace("X", "Z", False) == 1
    assert ed.get_text() == "Z Y\n"


def test_replace_wraps_to_top(env):
    _, win = env
    ed = new_editor(win, "foo bar\nbaz\n")
    ed.text.mark_set("insert", "2.0")
    assert win._do_replace("foo", "Q", False) == 1
    assert ed.get_text() == "Q bar\nbaz\n"
    assert win._do_replace("nope", "Q", False) == 0


def test_open_same_file_via_symlink_and_dotdot_reuses_tab(env, tmp_path):
    _, win = env
    p = tmp_path / "a.py"
    p.write_text("a\n", encoding="utf-8")
    link = tmp_path / "link.py"
    link.symlink_to(p)
    sub = tmp_path / "sub"
    sub.mkdir()
    base = len(win.tab_manager.get_all_tab_ids())
    win._open_file(str(p))
    win._open_file(str(link))
    win._open_file(str(sub / ".." / "a.py"))
    assert len(win.tab_manager.get_all_tab_ids()) == base + 1


def test_save_refused_when_another_tab_owns_realpath(env, tmp_path):
    _, win = env
    p = tmp_path / "a.py"
    p.write_text("orig\n", encoding="utf-8")
    link = tmp_path / "link.py"
    link.symlink_to(p)
    win._open_file(str(p))
    first = win.tab_manager.get_current_tab_id()
    new_editor(win, "other\n")
    second = win.tab_manager.get_current_tab_id()
    assert win._do_save(second, str(link)) is False
    assert p.read_text(encoding="utf-8") == "orig\n"
    assert win._do_save(first, str(p)) is True


def test_debug_line_event_reuses_symlinked_tab(env, tmp_path):
    from idlenext.services.debugger.debugger import DebugEvent
    _, win = env
    p = tmp_path / "a.py"
    p.write_text("a\nb\n", encoding="utf-8")
    link = tmp_path / "link.py"
    link.symlink_to(p)
    win._open_file(str(link))
    base = len(win.tab_manager.get_all_tab_ids())
    win._handle_debug_event(DebugEvent(type="line", filename=str(p), lineno=2))
    assert len(win.tab_manager.get_all_tab_ids()) == base


def test_save_as_rekeys_breakpoints(env, tmp_path, monkeypatch):
    from tkinter import filedialog
    _, win = env
    p = tmp_path / "a.py"
    p.write_text("x=1\ny=2\n", encoding="utf-8")
    win._open_file(str(p))
    ed = win._get_current_editor()
    win.breakpoint_manager.toggle(str(p), 2)
    win.breakpoint_manager.set_condition(str(p), 2, "y > 1")
    new = tmp_path / "b.py"
    monkeypatch.setattr(filedialog, "asksaveasfilename", lambda **k: str(new))
    assert win._save_file_as() is True
    assert win.breakpoint_manager.get_lines_for_file(str(p)) == set()
    assert win.breakpoint_manager.get_lines_for_file(str(new)) == {2}
    assert win.breakpoint_manager.get(str(new), 2).condition == "y > 1"
    assert ed.line_numbers._breakpoints == {2}


def test_breakpoint_in_untitled_tab_tells_the_user(env):
    _, win = env
    ed = new_editor(win, "x=1\n")
    ed.text.mark_set("insert", "1.0")
    win._toggle_breakpoint()
    assert "Save the file" in win.status_bar.message_var.get()
    assert win.breakpoint_manager.get_all() == {}


def test_recent_files_failure_does_not_fail_a_completed_save(env, tmp_path, monkeypatch):
    _, win = env
    p = tmp_path / "a.py"
    p.write_text("old\n", encoding="utf-8")
    win._open_file(str(p))
    ed = win._get_current_editor()
    ed.set_text("new\n")

    def boom(_path):
        raise OSError("disk full")

    monkeypatch.setattr(win.settings, "add_recent_file", boom)
    assert win._save_file() is True
    assert p.read_text(encoding="utf-8") == "new\n"
    assert not win.tab_manager.is_modified(win.tab_manager.get_current_tab_id())


def test_find_next_continues_from_selection_end_and_wraps(env):
    _, win = env
    ed = new_editor(win, "foo x foo\n")
    msgs = []
    win.status_bar.set_message = lambda msg, *a, **k: msgs.append(msg)
    ed.text.mark_set("insert", "1.0")
    win._do_find("foo", False, False)
    assert ed.text.get("sel.first", "sel.last") == "foo"
    assert ed.text.index("sel.first") == "1.0"
    win._do_find("foo", False, False)  # continues after the selection
    assert ed.text.index("sel.first") == "1.6"
    assert msgs == []
    assert win._do_find("foo", False, False) == "1.0"  # nothing below: wrap
    assert ed.text.index("sel.first") == "1.0"
    assert msgs == ["Search wrapped"]


def test_find_next_not_found_returns_none_without_wrap_message(env):
    _, win = env
    ed = new_editor(win, "foo\n")
    msgs = []
    win.status_bar.set_message = lambda msg, *a, **k: msgs.append(msg)
    assert win._do_find("zzz", False, False) is None
    assert msgs == []
    assert ed.text.tag_ranges("sel") == ()


def test_regex_replace_all_expands_backreferences(env):
    _, win = env
    ed = new_editor(win, "joe@example bob@test\n")
    assert win._do_replace_all(r"(\w+)@(\w+)", r"\2 at \1", False, True) == 2
    assert ed.get_text() == "example at joe test at bob\n"


def test_regex_replace_single_expands_named_group(env):
    _, win = env
    ed = new_editor(win, "joe@example bob@test\n")
    ed.text.mark_set("insert", "1.0")
    assert win._do_replace(r"(?P<u>\w+)@(\w+)", r"\g<2>:\g<u>", False, True) == 1
    assert ed.get_text() == "example:joe bob@test\n"


def test_regex_replace_skips_empty_matches_like_find(env):
    _, win = env
    ed = new_editor(win, "a1b\n")
    assert win._do_replace_all(r"x*", "-", False, True) == 0
    assert ed.get_text() == "a1b\n"


def test_regex_invalid_pattern_or_template_leaves_text_unchanged(env):
    _, win = env
    ed = new_editor(win, "abc ab\n")
    with pytest.raises(re.error):
        win._do_replace_all("(", "x", False, True)
    with pytest.raises(re.error):
        win._do_replace("(", "x", False, True)
    with pytest.raises(re.error):
        win._do_replace_all("(a)", r"\9", False, True)  # bad group ref
    assert ed.get_text() == "abc ab\n"


def test_regex_find_uses_python_syntax_same_as_replace(env):
    _, win = env
    ed = new_editor(win, "xaay\n")
    ed.text.mark_set("insert", "1.0")
    # Python-only named backreference: Tk regex cannot compile it.
    assert win._do_find("(?P<n>a)(?P=n)", True, True) == "1.0+1c"
    assert ed.text.get("sel.first", "sel.last") == "aa"
    assert win._do_replace("(?P<n>a)(?P=n)", "Z", True, True) == 1
    assert ed.get_text() == "xZy\n"


def test_regex_find_invalid_pattern_raises_for_dialog(env):
    _, win = env
    new_editor(win, "abc\n")
    with pytest.raises(re.error):
        win._do_find("(", False, True)


def test_dialog_shows_invalid_regex_error_in_its_own_label(env):
    from idlenext.ui.dialogs.find_replace import FindReplaceDialog
    root, _ = env

    def bad(*_a):
        raise re.error("missing ), unterminated subpattern")

    dlg = FindReplaceDialog(root, on_find=bad, on_replace=bad, on_replace_all=bad)
    dlg.find_var.set("("); dlg.regex_var.set(True)
    for action in (dlg._do_find, dlg._do_replace, dlg._do_replace_all):
        action()
        assert dlg.status_var.get().startswith("Invalid regex: missing )")
    dlg.destroy()


def ranges(ed, tag):
    r = [str(x) for x in ed.text.tag_ranges(tag)]
    return list(zip(r[::2], r[1::2], strict=True))


def test_find_highlights_all_matches_and_current(env):
    root, win = env
    ed = new_editor(win, "foo Foo\nbar foo\nfoobar\n")
    assert win._count_matches("foo", False, False) == (0, 4)
    assert ranges(ed, "find_match") == [("1.0", "1.3"), ("1.4", "1.7"),
                                        ("2.4", "2.7"), ("3.0", "3.3")]
    assert ranges(ed, "find_current") == []
    # case-sensitive and whole-word (as folded by the dialog) are respected
    assert win._count_matches("foo", True, False) == (0, 3)
    assert win._count_matches(r"\b(?:foo)\b", True, True) == (0, 2)
    # selecting a match makes it the current one
    ed.text.tag_add("sel", "2.4", "2.7")
    assert win._count_matches("foo", False, False) == (3, 4)
    assert ranges(ed, "find_current") == [("2.4", "2.7")]


def test_find_highlights_invalid_regex_clears_and_raises(env):
    _, win = env
    ed = new_editor(win, "abc\n")
    win._count_matches("b", False, False)
    with pytest.raises(re.error):
        win._count_matches("(", False, True)
    assert ranges(ed, "find_match") == []


def test_find_highlights_capped_but_total_exact(env):
    _, win = env
    ed = new_editor(win, "x\n" * 6000)
    assert win._count_matches("x", True, False) == (0, 6000)
    assert len(ranges(ed, "find_match")) == 5000
    assert not ed.text.tag_nextrange("find_match", "5001.0")


def test_find_highlights_cleared_when_dialog_closes_and_refreshed_on_replace(env):
    root, win = env
    ed = new_editor(win, "a b a\n")
    win._show_find()
    dlg = win._find_dialog
    dlg.find_var.set("a")
    root.update()
    assert dlg.status_var.get() == "2 found"
    assert len(ranges(ed, "find_match")) == 2
    win._do_replace_all("a", "z", True, False)
    assert ranges(ed, "find_match") == []
    dlg.find_var.set("z")
    root.update()
    assert dlg.status_var.get() == "2 found"
    dlg.destroy()
    root.update()
    assert ranges(ed, "find_match") == []


def test_recent_projects_offered_in_empty_explorer(env, tmp_path):
    _, win = env
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    win._set_project(str(a))
    win._set_project(str(b))
    assert win.settings.get("recent_projects")[:2] == [str(b), str(a)]
    # the current project is not offered; the other one is
    assert win.filetree._recent == [str(a)]
    # a deleted folder is dropped
    a.rmdir()
    win._offer_recent_projects()
    assert win.filetree._recent == []

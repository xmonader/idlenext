"""Dedent, comment toggle and newline indentation, driven through key events."""

import pytest

from idlenext.ui.editor import CodeEditor


@pytest.fixture
def ed(root):
    root.geometry("600x400")
    e = CodeEditor(root)
    e.pack(fill="both", expand=True)
    root.deiconify()
    root.update()
    e.text.focus_force()
    root.update()
    yield e
    if e.winfo_exists():
        e.destroy()


def press(root, ed, seq):
    ed.text.event_generate(seq)
    root.update()


def select(ed, start, end):
    ed.text.tag_add("sel", start, end)
    ed.text.mark_set("insert", end)


# --- dedent ---------------------------------------------------------------

@pytest.mark.parametrize("seq", ["<Shift-Tab>", "<ISO_Left_Tab>"])
def test_shift_tab_dedents_current_line_without_selection(root, ed, seq):
    ed.set_text("        a\nb\n")
    ed.text.mark_set("insert", "1.9")
    press(root, ed, seq)
    assert ed.get_text() == "    a\nb\n"
    assert ed.text.index("insert") == "1.5"


@pytest.mark.parametrize("seq", ["<Shift-Tab>", "<ISO_Left_Tab>"])
def test_shift_tab_dedents_selected_lines_as_one_undo_step(root, ed, seq):
    ed.set_text("    a\n    b\n    c\n")
    select(ed, "1.0", "2.5")
    press(root, ed, seq)
    assert ed.get_text() == "a\nb\n    c\n"
    ed.text.edit_undo()
    assert ed.get_text() == "    a\n    b\n    c\n"


def test_dedent_handles_lines_indented_less_than_a_tab_width(root, ed):
    ed.set_text("  a\n b\n\tc\nd\n")
    select(ed, "1.0", "4.1")
    press(root, ed, "<Shift-Tab>")
    assert ed.get_text() == "a\nb\nc\nd\n"


def test_ctrl_shift_tab_does_not_dedent(root, ed):
    ed.set_text("    a\n")
    ed.text.mark_set("insert", "1.4")
    press(root, ed, "<Control-ISO_Left_Tab>")
    assert ed.get_text() == "    a\n"


# --- comment toggle -------------------------------------------------------

def test_ctrl_slash_comments_and_uncomments_current_line(root, ed):
    ed.set_text("x = 1\n    y = 2\n")
    ed.text.mark_set("insert", "2.6")
    press(root, ed, "<Control-slash>")
    assert ed.get_text() == "x = 1\n    # y = 2\n"
    press(root, ed, "<Control-slash>")
    assert ed.get_text() == "x = 1\n    y = 2\n"


def test_ctrl_slash_selection_is_one_undo_step_and_keeps_blank_lines(root, ed):
    ed.set_text("def f():\n    a = 1\n\n    b = 2\n")
    select(ed, "2.0", "4.9")
    press(root, ed, "<Control-slash>")
    assert ed.get_text() == "def f():\n    # a = 1\n\n    # b = 2\n"
    ed.text.edit_undo()
    assert ed.get_text() == "def f():\n    a = 1\n\n    b = 2\n"


def test_ctrl_slash_mixed_selection_comments_all(root, ed):
    ed.set_text("# a\nb\n")
    select(ed, "1.0", "2.1")
    press(root, ed, "<Control-slash>")
    assert ed.get_text() == "# # a\n# b\n"


def test_ctrl_slash_does_not_select_all(root, ed):
    ed.set_text("a\nb\n")
    press(root, ed, "<Control-slash>")
    assert not ed.text.tag_ranges("sel")


# --- newline indentation --------------------------------------------------

def newline_after(root, ed, text):
    ed.set_text(text)
    ed.text.mark_set("insert", "end-1c")
    press(root, ed, "<Return>")
    return ed.get_text()


def test_newline_indents_after_colon_with_trailing_comment(root, ed):
    assert newline_after(root, ed, "if x:  # note") == "if x:  # note\n    "


@pytest.mark.parametrize("kw", ["return", "return 1", "break", "continue", "pass", "raise ValueError()"])
def test_newline_dedents_one_level_after_block_enders(root, ed, kw):
    assert newline_after(root, ed, f"def f():\n    if x:\n        {kw}") == \
        f"def f():\n    if x:\n        {kw}\n    "


def test_newline_ignores_colon_in_string_or_comment(root, ed):
    assert newline_after(root, ed, '    x = "a:"') == '    x = "a:"\n    '
    assert newline_after(root, ed, "    x = 1  # then:") == "    x = 1  # then:\n    "
    assert newline_after(root, ed, '    s = "#"; t = {1:') == '    s = "#"; t = {1:\n    '


# --- display and editing preferences --------------------------------------

from idlenext.core.settings import Settings  # noqa: E402


@pytest.fixture
def prefs_ed(root, tmp_path):
    root.geometry("600x400")
    settings = Settings(tmp_path / "s.json")
    e = CodeEditor(root, settings=settings)
    e.pack(fill="both", expand=True)
    root.deiconify()
    root.update()
    e.text.focus_force()
    root.update()
    yield e, settings
    if e.winfo_exists():
        e.destroy()


def test_auto_indent_off_gives_plain_newline(root, prefs_ed):
    ed, settings = prefs_ed
    settings.set("auto_indent", False, save=False)
    assert newline_after(root, ed, "    if x:") == "    if x:\n"
    settings.set("auto_indent", True, save=False)
    assert newline_after(root, ed, "    if x:") == "    if x:\n        "


def test_line_numbers_follow_preference_live_and_on_new_editors(root, prefs_ed):
    ed, settings = prefs_ed
    assert ed.line_numbers.winfo_ismapped()
    settings.set("show_line_numbers", False, save=False)
    ed.apply_settings()
    root.update()
    assert not ed.line_numbers.winfo_ismapped()
    fresh = CodeEditor(root, settings=settings)
    fresh.pack()
    root.update()
    assert not fresh.line_numbers.winfo_ismapped()
    settings.set("show_line_numbers", True, save=False)
    ed.apply_settings()
    root.update()
    assert ed.line_numbers.winfo_ismapped()
    fresh.destroy()


def test_current_line_highlight_follows_preference(root, prefs_ed):
    ed, settings = prefs_ed
    ed.set_text("a\nb\nc\n")
    ed.text.mark_set("insert", "2.0")
    press(root, ed, "<Key-Down>")
    assert ed.text.tag_ranges("current_line")
    settings.set("highlight_current_line", False, save=False)
    ed.apply_settings()
    assert not ed.text.tag_ranges("current_line")
    press(root, ed, "<Key-Up>")
    ed.text.event_generate("<KeyRelease-Up>")
    root.update()
    assert not ed.text.tag_ranges("current_line")
    settings.set("highlight_current_line", True, save=False)
    ed.apply_settings()
    assert ed.text.tag_ranges("current_line")

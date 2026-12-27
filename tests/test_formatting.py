"""Format-menu text transforms, tested on plain strings."""

from idlenext.core.formatting import strip_trailing_whitespace


def test_strip_removes_spaces_and_tabs_at_line_end():
    assert strip_trailing_whitespace(["x = 1   \n", "y = 2\t \n"]) == ["x = 1\n", "y = 2\n"]


def test_strip_keeps_inner_whitespace_and_blank_lines():
    assert strip_trailing_whitespace(["a  b  \n", "   \n", "\n"]) == ["a  b\n", "\n", "\n"]


def test_strip_keeps_a_last_line_without_newline():
    assert strip_trailing_whitespace(["x = 1  "]) == ["x = 1"]


def test_strip_does_not_touch_clean_text():
    assert strip_trailing_whitespace(["ok\n", ""]) == ["ok\n", ""]


import pytest  # noqa: E402

from idlenext.ui.editor import CodeEditor  # noqa: E402


@pytest.fixture
def ed(root):
    root.geometry("600x400")
    e = CodeEditor(root)
    e.pack(fill="both", expand=True)
    root.deiconify()
    root.update()
    yield e
    if e.winfo_exists():
        e.destroy()


def test_editor_strip_removes_trailing_whitespace_and_keeps_cursor_line(ed):
    ed.set_text("x = 1   \ny\t\nz = 3  \n")
    ed.text.mark_set("insert", "2.0")
    ed.strip_trailing_whitespace()
    assert ed.get_text() == "x = 1\ny\nz = 3\n"
    assert ed.text.index("insert").split(".")[0] == "2"


def test_editor_strip_is_one_undo_step(ed):
    ed.set_text("x = 1   \ny\t\nz = 3  \n")
    ed.text.edit_reset()
    ed.strip_trailing_whitespace()
    ed.undo()
    assert ed.get_text() == "x = 1   \ny\t\nz = 3  \n"


from idlenext.core.formatting import tabify_lines, untabify_lines  # noqa: E402


def test_tabify_converts_leading_spaces_to_tabs():
    assert tabify_lines(["        x = 1\n"], 4) == ["\t\tx = 1\n"]


def test_tabify_keeps_leftover_spaces_after_the_tabs():
    assert tabify_lines(["      x\n"], 4) == ["\t  x\n"]


def test_tabify_leaves_inner_whitespace_alone():
    assert tabify_lines(["a        b\n"], 4) == ["a        b\n"]


def test_untabify_expands_tabs_to_the_next_stop():
    assert untabify_lines(["\tx\n", "a\tb\n"], 4) == ["    x\n", "a   b\n"]


def test_tab_width_round_trip_on_indentation():
    original = ["    if x:\n", "        y()\n"]
    assert untabify_lines(tabify_lines(original, 4), 4) == original


def test_editor_tabify_uses_the_tab_width_setting_and_is_one_undo_step(ed):
    ed.set_text("def f():\n        return 1\n")
    ed.text.edit_reset()
    ed.text.mark_set("insert", "2.9")
    ed.tabify_region()
    assert ed.get_text() == "def f():\n\t\treturn 1\n"
    ed.undo()
    assert ed.get_text() == "def f():\n        return 1\n"


def test_editor_untabify_expands_selected_lines_only(ed):
    ed.set_text("\tone\n\ttwo\n\tthree\n")
    ed.text.tag_add("sel", "1.0", "2.end")
    ed.untabify_region()
    assert ed.get_text() == "    one\n    two\n\tthree\n"
    assert ed.text.tag_ranges("sel"), "selection should survive the command"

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

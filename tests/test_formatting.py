"""Format-menu text transforms, tested on plain strings."""

import time
import tkinter as tk

from idlenext.core.formatting import format_block, strip_trailing_whitespace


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


from idlenext.core.formatting import paragraph_span  # noqa: E402


def test_paragraph_reflows_to_the_limit():
    assert format_block(["alpha beta gamma delta epsilon"], 12) == [
        "alpha beta", "gamma delta", "epsilon"]


def test_paragraph_keeps_its_indent_on_every_line():
    assert format_block(["    one two three four"], 12) == [
        "    one two", "    three", "    four"]


def test_comment_block_keeps_its_comment_marker():
    assert format_block(["# alpha beta gamma delta epsilon"], 12) == [
        "# alpha beta gamma", "# delta epsilon"]


def test_paragraph_span_stops_at_blank_lines():
    lines = ["a", "b", "", "c"]
    assert paragraph_span(lines, 0) == (0, 2)
    assert paragraph_span(lines, 1) == (0, 2)


def test_paragraph_span_from_a_blank_line_finds_the_next_paragraph():
    assert paragraph_span(["a", "", "c", "d"], 1) == (2, 4)


def test_paragraph_span_is_none_when_only_blank_lines_follow():
    assert paragraph_span(["a", "", ""], 1) is None


def test_comment_span_stops_when_the_marker_changes():
    assert paragraph_span(["# a", "# b", "x = 1"], 0) == (0, 2)


def test_format_block_leaves_the_following_paragraph_alone():
    assert format_block(["a b c d e", "", "f g h"], 5) == ["a b c", "d e", "", "f g h"]


def test_format_block_stops_at_a_code_line_after_a_comment():
    assert format_block(["# a b c d e", "x = 1"], 6) == ["# a b c d e", "x = 1"]


def test_editor_format_paragraph_reflows_cursor_paragraph_as_one_undo_step(ed):
    original = ("alpha beta gamma delta epsilon zeta eta theta iota kappa lambda "
                "mu nu xi omicron pi rho sigma tau upsilon phi chi psi omega end\n"
                "\nnext paragraph stays\n")
    ed.set_text(original)
    ed.text.edit_reset()
    ed.text.mark_set("insert", "1.3")
    ed.format_paragraph()
    lines = ed.get_text().split("\n")
    assert all(len(line) <= 72 for line in lines)
    assert ed.get_text().split() == original.split()
    assert ed.get_text().endswith("\n\nnext paragraph stays\n")
    ed.undo()
    assert ed.get_text() == original


from idlenext.core.formatting import comment_lines, uncomment_lines  # noqa: E402


def test_comment_puts_marker_at_the_block_left_column():
    assert comment_lines(["x = 1\n", "    y = 2\n"]) == ["# x = 1\n", "#     y = 2\n"]


def test_comment_indents_with_the_code_and_skips_blank_lines():
    assert comment_lines(["    a\n", "\n", "    b\n"]) == ["    # a\n", "\n", "    # b\n"]


def test_uncomment_removes_one_marker_and_its_space():
    assert uncomment_lines(["# a\n", "#   b\n", "    # c\n", "x\n"]) == [
        "a\n", "  b\n", "    c\n", "x\n"]


def test_uncomment_removes_marker_without_space():
    assert uncomment_lines(["#x\n"]) == ["x\n"]


def test_comment_then_uncomment_round_trips():
    original = ["def f():\n", "    return 1\n", "\n"]
    assert uncomment_lines(comment_lines(original)) == original


def test_format_block_on_200k_comment_lines_is_quick():
    lines = ["# some comment words here"] * 200_000
    times = []
    for _ in range(3):  # the best of three, so a busy machine does not fail it
        started = time.perf_counter()
        out = format_block(lines, 72)
        times.append(time.perf_counter() - started)
    assert out[0] == "# " + " ".join(["some comment words here"] * 2) + " some comment words"
    assert min(times) < 0.75, f"format_block took {min(times):.2f} s"


def test_format_block_keeps_double_gaps_and_overlong_words():
    lines = ["One.  Two.\t", "x" * 30 + " three", "four  "]
    assert format_block(lines, 20) == ["One.  Two.", "x" * 30, "three four"]


def test_format_block_on_a_bare_hash_line_changes_nothing():
    assert format_block(["#", "# text"], 72) == ["#", "# text"]


def test_format_paragraph_on_a_long_text_shows_a_busy_cursor(monkeypatch):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    try:
        editor = CodeEditor(root)
        editor.set_text("some words here\n" * (CodeEditor.BUSY_LINES + 1))
        before = str(editor.text.cget("cursor"))
        seen = []

        def spy(lines, limit):
            seen.append(str(editor.text.cget("cursor")))
            return format_block(lines, limit)

        monkeypatch.setattr("idlenext.ui.editor.format_block", spy)
        editor.text.tag_add("sel", "1.0", "end-1c")
        editor.format_paragraph()
        assert seen == ["watch"]
        assert str(editor.text.cget("cursor")) == before
    finally:
        root.destroy()


def test_uncomment_removes_idle_style_double_hash():
    assert uncomment_lines(["##x = 1", "##    y = 2", "    ##z", "##", "# a"]) == [
        "x = 1", "    y = 2", "    z", "", "a"]

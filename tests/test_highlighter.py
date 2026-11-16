"""Tests for the syntax highlighter (needs a display; skipped without one)."""

import time
import tkinter as tk

import pytest

from idlenext.services.syntax.highlighter import SyntaxHighlighter


@pytest.fixture
def widget():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    text = tk.Text(root)
    text.pack()
    hl = SyntaxHighlighter(text)
    yield text, hl
    root.destroy()


def spans(text, tag):
    r = text.tag_ranges(tag)
    return [(str(r[i]), str(r[i + 1])) for i in range(0, len(r), 2)]


def tagged(text, tag):
    return ["".join(text.get(a, b)) for a, b in spans(text, tag)]


def test_basic_tokens(widget):
    text, hl = widget
    text.insert("1.0", "def foo(self):\n    return 42  # hi\n")
    hl.highlight_all()
    assert "def" in tagged(text, "keyword") and "return" in tagged(text, "keyword")
    assert tagged(text, "function_name") == ["foo"]
    assert tagged(text, "number") == ["42"]
    assert tagged(text, "comment") == ["# hi"]
    assert tagged(text, "self_param") == ["self"]


def test_multiline_string_single_span(widget):
    text, hl = widget
    text.insert("1.0", 'x = """a\nif b\n"""\ny = 1\n')
    hl.highlight_all()
    assert tagged(text, "string") == ['"""a\nif b\n"""']
    assert "if" not in tagged(text, "keyword")


def test_region_inside_multiline_string_not_mistokenised(widget):
    """Re-highlighting only the middle of a docstring must keep it a string."""
    text, hl = widget
    text.insert("1.0", 'x = """\nimport os\nreturn 1\n"""\n')
    hl.highlight_all()
    hl.highlight_region("2.0", "3.end")
    assert tagged(text, "keyword") == []
    assert tagged(text, "string") == ['"""\nimport os\nreturn 1\n"""']


def test_unterminated_single_quote_stays_on_its_line(widget):
    text, hl = widget
    text.insert("1.0", "x = 'abc\ny = 2\n")
    hl.highlight_all()
    assert tagged(text, "string") == ["'abc"]
    assert tagged(text, "number") == ["2"]


def test_unterminated_triple_quote_runs_to_end(widget):
    text, hl = widget
    text.insert("1.0", 'x = """abc\nimport os\n')
    hl.highlight_all()
    assert tagged(text, "keyword") == []
    assert tagged(text, "string")[0].startswith('"""abc\nimport os')


def test_escaped_quote_and_line_continuation(widget):
    text, hl = widget
    text.insert("1.0", 'x = "a\\"b" + 1\ny = "p\\\nq"\n')
    hl.highlight_all()
    assert tagged(text, "string") == ['"a\\"b"', '"p\\\nq"']


def test_rehighlight_clears_stale_tags(widget):
    text, hl = widget
    text.insert("1.0", "import os\n")
    hl.highlight_all()
    text.delete("1.0", "1.6")
    text.insert("1.0", "xxxxxx")
    hl.highlight_all()
    assert tagged(text, "keyword") == []


def test_unicode_columns(widget):
    text, hl = widget
    text.insert("1.0", "s = 'héllo ✓'; n = 7\n")
    hl.highlight_all()
    assert tagged(text, "string") == ["'héllo ✓'"]
    assert tagged(text, "number") == ["7"]


def test_large_file_is_fast(widget):
    text, hl = widget
    text.insert("1.0", "def f(a, b):\n    return a + b  # c\n" * 5000)
    t = time.perf_counter()
    hl.highlight_all()
    assert time.perf_counter() - t < 5
    assert len(tagged(text, "function_name")) == 5000


def test_opening_triple_quote_updates_tags_below_region(widget):
    """Region ends mid-document; an opened docstring must restyle the rest."""
    text, hl = widget
    body = "".join(f"import m{i}\n" for i in range(40))
    text.insert("1.0", "x = 1\n" + body)
    hl.highlight_all()
    assert len(tagged(text, "keyword")) == 40
    text.insert("1.0", '"""\n')
    hl.highlight_region("1.0", "5.end")
    assert tagged(text, "keyword") == []
    assert len(tagged(text, "string")) == 1


def test_closing_triple_quote_restores_tags_below_region(widget):
    text, hl = widget
    text.insert("1.0", '"""\n' + "".join(f"import m{i}\n" for i in range(40)))
    hl.highlight_all()
    assert tagged(text, "keyword") == []
    text.insert("3.0", '"""\n')  # closes the string at line 3
    hl.highlight_region("1.0", "2.end")
    assert len(tagged(text, "keyword")) == 39  # line 2 is inside the string


def test_shorter_string_clears_old_tail(widget):
    text, hl = widget
    text.insert("1.0", '"""\n' + "a = 1\n" * 10 + '"""\nimport os\n')
    hl.highlight_all()
    text.insert("3.0", '"""\n')  # now ends at line 3; rest is code
    hl.highlight_region("1.0", "2.end")
    assert tagged(text, "number")[:1] == ["1"]
    assert len(tagged(text, "number")) == 9

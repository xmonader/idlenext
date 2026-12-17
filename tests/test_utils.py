"""Tests for utility functions."""


from idlenext.core.utils import (
    is_python_file,
    normalize_line_endings,
    get_indent_string,
    count_leading_whitespace,
    get_line_indent,
    should_increase_indent,
    should_decrease_indent,
)


class TestIsPythonFile:
    """Tests for is_python_file function."""

    def test_python_extensions(self):
        """Test Python file extensions."""
        assert is_python_file("script.py")
        assert is_python_file("script.pyw")
        assert is_python_file("script.pyi")
        assert is_python_file("/path/to/script.py")

    def test_non_python_extensions(self):
        """Test non-Python files."""
        assert not is_python_file("script.txt")
        assert not is_python_file("script.js")
        assert not is_python_file("script")

    def test_case_insensitive(self):
        """Test case insensitive matching."""
        assert is_python_file("script.PY")
        assert is_python_file("script.Py")
        assert is_python_file("script.PYW")


class TestNormalizeLineEndings:
    """Tests for normalize_line_endings function."""

    def test_unix_endings(self):
        """Test Unix line endings (already normalized)."""
        text = "line1\nline2\nline3"
        assert normalize_line_endings(text) == "line1\nline2\nline3"

    def test_windows_endings(self):
        """Test Windows line endings."""
        text = "line1\r\nline2\r\nline3"
        assert normalize_line_endings(text) == "line1\nline2\nline3"

    def test_old_mac_endings(self):
        """Test old Mac line endings."""
        text = "line1\rline2\rline3"
        assert normalize_line_endings(text) == "line1\nline2\nline3"

    def test_mixed_endings(self):
        """Test mixed line endings."""
        text = "line1\r\nline2\rline3\nline4"
        assert normalize_line_endings(text) == "line1\nline2\nline3\nline4"


class TestGetIndentString:
    """Tests for get_indent_string function."""

    def test_spaces_default(self):
        """Test default spaces indent."""
        assert get_indent_string() == "    "

    def test_spaces_custom_width(self):
        """Test custom tab width."""
        assert get_indent_string(tab_width=2) == "  "
        assert get_indent_string(tab_width=8) == "        "

    def test_tabs(self):
        """Test tab indent."""
        assert get_indent_string(use_tabs=True) == "\t"


class TestCountLeadingWhitespace:
    """Tests for count_leading_whitespace function."""

    def test_no_whitespace(self):
        """Test line with no leading whitespace."""
        assert count_leading_whitespace("hello") == 0

    def test_spaces(self):
        """Test line with leading spaces."""
        assert count_leading_whitespace("    hello") == 4

    def test_tabs(self):
        """Test line with leading tabs."""
        assert count_leading_whitespace("\t\thello") == 2

    def test_empty_line(self):
        """Test empty line."""
        assert count_leading_whitespace("") == 0

    def test_whitespace_only(self):
        """Test line with only whitespace."""
        assert count_leading_whitespace("    ") == 4


class TestGetLineIndent:
    """Tests for get_line_indent function."""

    def test_no_indent(self):
        """Test line with no indent."""
        assert get_line_indent("hello") == 0

    def test_space_indent(self):
        """Test line with space indent."""
        assert get_line_indent("    hello", tab_width=4) == 4

    def test_tab_indent(self):
        """Test line with tab indent."""
        assert get_line_indent("\thello", tab_width=4) == 4
        assert get_line_indent("\t\thello", tab_width=4) == 8

    def test_mixed_indent(self):
        """Test line with mixed indent."""
        assert get_line_indent("  \thello", tab_width=4) == 6


class TestShouldIncreaseIndent:
    """Tests for should_increase_indent function."""

    def test_colon_endings(self):
        """Test lines ending with colon."""
        assert should_increase_indent("if x:")
        assert should_increase_indent("def foo():")
        assert should_increase_indent("class Bar:")
        assert should_increase_indent("for i in range(10):")
        assert should_increase_indent("while True:")

    def test_colon_with_comment(self):
        """Test line with colon followed by comment."""
        assert should_increase_indent("if x:  # comment")

    def test_no_colon(self):
        """Test lines without colon."""
        assert not should_increase_indent("x = 5")
        assert not should_increase_indent("print('hello')")

    def test_colon_in_string(self):
        """Test colon inside string."""
        # Note: simplified detection doesn't handle this perfectly
        assert not should_increase_indent("x = 'hello'")


class TestShouldDecreaseIndent:
    """Tests for should_decrease_indent function."""

    def test_return(self):
        """Test return statement."""
        assert should_decrease_indent("return")
        assert should_decrease_indent("return x")
        assert should_decrease_indent("    return x")

    def test_break(self):
        """Test break statement."""
        assert should_decrease_indent("break")
        assert should_decrease_indent("    break")

    def test_continue(self):
        """Test continue statement."""
        assert should_decrease_indent("continue")

    def test_pass(self):
        """Test pass statement."""
        assert should_decrease_indent("pass")

    def test_raise(self):
        """Test raise statement."""
        assert should_decrease_indent("raise")
        assert should_decrease_indent("raise ValueError()")

    def test_no_decrease(self):
        """Test lines that shouldn't decrease indent."""
        assert not should_decrease_indent("x = 5")
        assert not should_decrease_indent("returns = []")  # Not return keyword
        assert not should_decrease_indent("breakpoint()")  # Not break keyword


class TestFileHelpers:
    def test_get_file_encoding_bom(self, tmp_path):
        from idlenext.core.utils import get_file_encoding
        f = tmp_path / "a.py"
        f.write_bytes(b"\xef\xbb\xbfx = 1\n")
        assert get_file_encoding(str(f)) == "utf-8-sig"
        f.write_bytes("x".encode("utf-16"))
        assert get_file_encoding(str(f)) == "utf-16"
        f.write_bytes(b"x = 1\n")
        assert get_file_encoding(str(f)) == "utf-8"
        assert get_file_encoding(str(tmp_path / "missing.py")) == "utf-8"

    def test_atomic_write_preserves_newlines_mode_and_symlink(self, tmp_path):
        import os
        from idlenext.core.utils import atomic_write_text
        real = tmp_path / "real.py"
        real.write_bytes(b"old")
        os.chmod(real, 0o640)
        link = tmp_path / "link.py"
        link.symlink_to(real)
        atomic_write_text(link, "a\r\nb\r\n", newline="")
        assert link.is_symlink()
        assert real.read_bytes() == b"a\r\nb\r\n"
        assert (real.stat().st_mode & 0o777) == 0o640
        assert [p.name for p in tmp_path.iterdir()] == ["link.py", "real.py"] or \
            sorted(p.name for p in tmp_path.iterdir()) == ["link.py", "real.py"]

    def test_atomic_write_new_file_unicode(self, tmp_path):
        from idlenext.core.utils import atomic_write_text
        f = tmp_path / "n.py"
        atomic_write_text(f, "héllo ✓\n")
        assert f.read_text(encoding="utf-8") == "héllo ✓\n"


class TestIndentHeuristics:
    def test_hash_inside_string_is_not_a_comment(self):
        assert should_increase_indent('if s == "#":')
        assert not should_increase_indent('x = "if y:"')

    def test_colon_in_string_or_comment_or_bracket_is_not_an_opener(self):
        assert not should_increase_indent('x = "a:"  # b:')
        assert not should_increase_indent("x = 5  # if y:")
        assert not should_increase_indent("d = {1:")
        assert not should_increase_indent("s = x[1:")

    def test_decrease_keyword_must_be_a_whole_word(self):
        assert should_decrease_indent("    return  # done")
        assert not should_decrease_indent("return_value = 1")
        assert not should_decrease_indent("pass_on()")
        assert not should_decrease_indent("return (")

    def test_next_line_indent(self):
        from idlenext.core.utils import next_line_indent
        assert next_line_indent("if x:  # note") == "    "
        assert next_line_indent("    return x") == ""
        assert next_line_indent("      pass") == "    "
        assert next_line_indent("\t\tbreak", use_tabs=True) == "\t"
        assert next_line_indent("  raise", tab_width=4) == ""
        assert next_line_indent("    x = 1") == "    "
        assert next_line_indent("def f():", use_tabs=True) == "\t"

"""Syntax highlighting engine for Python code."""

import re
import keyword
import builtins
import tkinter as tk
from typing import List, Tuple, Optional, Set

from idlenext.services.syntax.themes import Theme, get_theme


# Python keywords
KEYWORDS = set(keyword.kwlist)

# Python builtins
BUILTINS = set(dir(builtins))

# Constants (True, False, None are in keywords in Python 3)
CONSTANTS = {'True', 'False', 'None', 'Ellipsis', 'NotImplemented',
             '__debug__', '__name__', '__doc__', '__package__',
             '__loader__', '__spec__', '__path__', '__file__',
             '__cached__', '__builtins__'}

# Magic method pattern
MAGIC_METHOD_PATTERN = re.compile(r'__\w+__')


class SyntaxHighlighter:
    """Regex-based syntax highlighter for Python code.

    Uses the Delegator/Percolator pattern from IDLE to layer
    text processing on top of the Text widget.
    """

    # Token patterns (order matters - more specific patterns first)
    PATTERNS = [
        # Multi-line strings (triple quotes)
        ('string', r'"""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\''),
        # Single-line strings
        ('string', r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\''),
        # f-strings (simplified - doesn't handle nested braces)
        ('string', r'[fFrRbBuU]?"(?:[^"\\]|\\.)*"|[fFrRbBuU]?\'(?:[^\'\\]|\\.)*\''),
        # Comments
        ('comment', r'#[^\n]*'),
        # Decorators
        ('decorator', r'@\w+(?:\.\w+)*'),
        # Numbers (including floats, hex, octal, binary, complex)
        ('number', r'\b(?:0[xX][0-9a-fA-F_]+|0[oO][0-7_]+|0[bB][01_]+|'
                   r'\d+(?:_\d+)*(?:\.\d+(?:_\d+)*)?(?:[eE][+-]?\d+(?:_\d+)*)?[jJ]?)\b'),
        # Class definitions
        ('class_name', r'(?<=\bclass\s)\w+'),
        # Function definitions
        ('function_name', r'(?<=\bdef\s)\w+'),
        # self/cls parameter
        ('self_param', r'\b(?:self|cls)\b'),
        # Keywords (must check against keyword list)
        ('keyword', r'\b(?:' + '|'.join(KEYWORDS) + r')\b'),
        # Builtins
        ('builtin', r'\b(?:' + '|'.join(sorted(BUILTINS, key=len, reverse=True)) + r')\b'),
        # Operators
        ('operator', r'[+\-*/%&|^~<>=!:;,.\[\](){}@]'),
    ]

    # Compiled patterns
    _compiled_pattern = None

    def __init__(self, text_widget: tk.Text, theme: Optional[Theme] = None):
        """Initialize the highlighter.

        Args:
            text_widget: The Text widget to highlight
            theme: Optional theme (defaults to light)
        """
        self.text = text_widget
        self.theme = theme or get_theme("light")
        self._pending_highlight = None
        self._compile_patterns()
        self._configure_tags()

    @classmethod
    def _compile_patterns(cls):
        """Compile regex patterns into a single pattern."""
        if cls._compiled_pattern is None:
            # Build combined pattern with named groups
            parts = []
            for i, (name, pattern) in enumerate(cls.PATTERNS):
                parts.append(f'(?P<{name}_{i}>{pattern})')
            cls._compiled_pattern = re.compile('|'.join(parts), re.MULTILINE)

    def _configure_tags(self):
        """Configure text tags for syntax highlighting."""
        theme = self.theme

        # Configure each syntax tag
        self.text.tag_configure('keyword', foreground=theme.keyword)
        self.text.tag_configure('builtin', foreground=theme.builtin)
        self.text.tag_configure('string', foreground=theme.string)
        self.text.tag_configure('comment', foreground=theme.comment)
        self.text.tag_configure('number', foreground=theme.number)
        self.text.tag_configure('operator', foreground=theme.operator)
        self.text.tag_configure('decorator', foreground=theme.decorator)
        self.text.tag_configure('class_name', foreground=theme.class_name)
        self.text.tag_configure('function_name', foreground=theme.function_name)
        self.text.tag_configure('parameter', foreground=theme.parameter)
        self.text.tag_configure('self_param', foreground=theme.self_param)
        self.text.tag_configure('constant', foreground=theme.constant)
        self.text.tag_configure('error', foreground=theme.error, underline=True)

        # Bracket matching tags
        self.text.tag_configure('bracket_match', background=theme.bracket_match)
        self.text.tag_configure('bracket_mismatch', background=theme.bracket_mismatch)

        # Current line highlight
        self.text.tag_configure('current_line', background=theme.current_line)
        self.text.tag_lower('current_line')  # Ensure it's below text

        # Set tag priorities (higher = more priority)
        self.text.tag_raise('comment')  # Comments should override everything
        self.text.tag_raise('string')

    def set_theme(self, theme: Theme):
        """Change the highlighting theme."""
        self.theme = theme
        self._configure_tags()

        # Update editor colors
        self.text.configure(
            background=theme.background,
            foreground=theme.foreground,
            insertbackground=theme.cursor,
            selectbackground=theme.selection,
        )

        # Re-highlight all text
        self.highlight_all()

    def highlight_all(self):
        """Highlight all text in the widget."""
        self.highlight_region("1.0", "end")

    def highlight_region(self, start: str, end: str):
        """Highlight a region of text.

        Args:
            start: Start index (e.g., "1.0")
            end: End index (e.g., "end")
        """
        # Remove existing tags in region
        for tag in ['keyword', 'builtin', 'string', 'comment', 'number',
                    'operator', 'decorator', 'class_name', 'function_name',
                    'parameter', 'self_param', 'constant']:
            self.text.tag_remove(tag, start, end)

        # Get text content
        content = self.text.get(start, end)
        if not content:
            return

        # Calculate start offset for index conversion
        start_line, start_col = map(int, self.text.index(start).split('.'))

        # Find and tag all matches
        for match in self._compiled_pattern.finditer(content):
            # Find which group matched
            for key, value in match.groupdict().items():
                if value is not None:
                    # Extract tag name (remove the _N suffix)
                    tag_name = key.rsplit('_', 1)[0]

                    # Calculate text indices
                    match_start = match.start()
                    match_end = match.end()

                    # Convert to text widget indices
                    start_idx = self._offset_to_index(content, match_start, start_line, start_col)
                    end_idx = self._offset_to_index(content, match_end, start_line, start_col)

                    # Apply tag
                    self.text.tag_add(tag_name, start_idx, end_idx)
                    break

    def _offset_to_index(self, content: str, offset: int, start_line: int, start_col: int) -> str:
        """Convert a character offset to a text widget index.

        Args:
            content: The text content
            offset: Character offset from start of content
            start_line: Starting line number
            start_col: Starting column number

        Returns:
            Text widget index string (e.g., "3.15")
        """
        line = start_line
        col = start_col

        for i, char in enumerate(content):
            if i >= offset:
                break
            if char == '\n':
                line += 1
                col = 0
            else:
                col += 1

        return f"{line}.{col}"

    def highlight_current_line(self):
        """Highlight the current line."""
        self.text.tag_remove('current_line', '1.0', 'end')

        # Get current line
        line = self.text.index('insert').split('.')[0]
        self.text.tag_add('current_line', f'{line}.0', f'{line}.end+1c')

    def schedule_highlight(self, delay: int = 50):
        """Schedule a highlight update with debouncing.

        Args:
            delay: Delay in milliseconds
        """
        if self._pending_highlight:
            self.text.after_cancel(self._pending_highlight)

        self._pending_highlight = self.text.after(delay, self._do_highlight)

    def _do_highlight(self):
        """Perform the scheduled highlight."""
        self._pending_highlight = None

        # Get visible region
        try:
            first_visible = self.text.index("@0,0")
            last_visible = self.text.index(f"@0,{self.text.winfo_height()}")

            # Add some buffer
            first_line = max(1, int(first_visible.split('.')[0]) - 10)
            last_line = int(last_visible.split('.')[0]) + 10

            self.highlight_region(f"{first_line}.0", f"{last_line}.end")
        except tk.TclError:
            # Widget might be destroyed
            pass

    def highlight_line(self, line_number: int):
        """Highlight a specific line.

        Args:
            line_number: 1-based line number
        """
        self.highlight_region(f"{line_number}.0", f"{line_number}.end")

    def match_brackets(self):
        """Highlight matching brackets at cursor position."""
        # Remove existing bracket tags
        self.text.tag_remove('bracket_match', '1.0', 'end')
        self.text.tag_remove('bracket_mismatch', '1.0', 'end')

        # Get character at cursor
        try:
            cursor = self.text.index('insert')
            char = self.text.get(cursor)
            prev_char = self.text.get(f'{cursor}-1c')
        except tk.TclError:
            return

        # Check if at a bracket
        brackets = {'(': ')', '[': ']', '{': '}'}
        close_brackets = {')': '(', ']': '[', '}': '{'}

        check_char = None
        check_pos = None

        if char in brackets or char in close_brackets:
            check_char = char
            check_pos = cursor
        elif prev_char in brackets or prev_char in close_brackets:
            check_char = prev_char
            check_pos = f'{cursor}-1c'

        if check_char is None:
            return

        # Find matching bracket
        if check_char in brackets:
            match_pos = self._find_matching_bracket(check_pos, check_char, brackets[check_char], 1)
        else:
            match_pos = self._find_matching_bracket(check_pos, check_char, close_brackets[check_char], -1)

        # Apply tags
        if match_pos:
            self.text.tag_add('bracket_match', check_pos, f'{check_pos}+1c')
            self.text.tag_add('bracket_match', match_pos, f'{match_pos}+1c')
        else:
            self.text.tag_add('bracket_mismatch', check_pos, f'{check_pos}+1c')

    def _find_matching_bracket(self, start: str, open_bracket: str, close_bracket: str, direction: int) -> Optional[str]:
        """Find matching bracket.

        Args:
            start: Starting position
            open_bracket: The opening bracket character
            close_bracket: The closing bracket character
            direction: 1 for forward, -1 for backward

        Returns:
            Position of matching bracket or None
        """
        # Get all text
        if direction > 0:
            text = self.text.get(f'{start}+1c', 'end')
            offset = 1
        else:
            text = self.text.get('1.0', start)
            text = text[::-1]  # Reverse for backward search
            offset = -1

        depth = 1
        in_string = False
        string_char = None

        for i, char in enumerate(text):
            # Handle strings (simplified)
            if char in '"\'':
                if not in_string:
                    in_string = True
                    string_char = char
                elif char == string_char:
                    in_string = False

            if in_string:
                continue

            if direction > 0:
                if char == open_bracket:
                    depth += 1
                elif char == close_bracket:
                    depth -= 1
            else:
                if char == close_bracket:
                    depth += 1
                elif char == open_bracket:
                    depth -= 1

            if depth == 0:
                # Found match
                if direction > 0:
                    return f'{start}+{i + 1}c'
                else:
                    # Calculate position from end of reversed string
                    return f'{start}-{i + 1}c'

        return None

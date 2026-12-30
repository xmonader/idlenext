"""Syntax highlighting engine for Python code."""

import bisect
import re
import keyword
import builtins
import tkinter as tk
from typing import Optional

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

# What can hide or open a triple quote: comments and both kinds of string.
# The open_* groups match only when a triple-quoted string is still open at
# the end of the scanned text.
_STRING_SCAN = re.compile(
    r'''"""[^"\\]*(?:(?:\\[\s\S]|"(?!""))[^"\\]*)*(?:"""|(?P<open_double>\\?\Z))'''
    r"""|'''[^'\\]*(?:(?:\\[\s\S]|'(?!''))[^'\\]*)*(?:'''|(?P<open_single>\\?\Z))"""
    r'''|"[^"\\\n]*(?:\\[\s\S][^"\\\n]*)*"?|'[^'\\\n]*(?:\\[\s\S][^'\\\n]*)*'?|#[^\n]*''')


def open_triple_quote(text: str, quote: str = "") -> str:
    """The triple quote still open after text, or "".

    ``quote`` is the triple quote already open where the text starts.
    """
    text = quote + text
    if '"""' not in text and "'''" not in text:
        return ""
    opened = None  # only the last token can still be open
    for match in _STRING_SCAN.finditer(text):
        opened = match.lastgroup
    if opened is None:
        return ""
    return '"""' if opened == "open_double" else "'''"


class SyntaxHighlighter:
    """Regex-based syntax highlighter for Python code.

    Uses the Delegator/Percolator pattern from IDLE to layer
    text processing on top of the Text widget.
    """

    # Token patterns (order matters - more specific patterns first)
    PATTERNS = [
        # Multi-line strings (triple quotes)
        # (an unterminated one runs to end of text, like in Python)
        ('string', r'"""(?:\\[\s\S]|[\s\S])*?(?:"""|\Z)|\'\'\'(?:\\[\s\S]|[\s\S])*?(?:\'\'\'|\Z)'),
        # Single-line strings (an unterminated one stops at end of line;
        # a backslash may escape the newline)
        ('string', r'"(?:[^"\\\n]|\\[\s\S])*(?:"|$)|\'(?:[^\'\\\n]|\\[\s\S])*(?:\'|$)'),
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
        self.current_line_enabled = True
        # Large files: colour only the lines near the screen (see _highlight_window)
        self.window_only = False
        # Known string state: at the start of line _scan_lines[i] the triple
        # quote _scan_quotes[i] is open. Line 1 is always outside a string.
        self._scan_lines = [1]
        self._scan_quotes = [""]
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
        self.text.tag_raise('sel')  # selection stays above line/bracket tints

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
            selectforeground=theme.foreground,
            inactiveselectbackground=theme.selection,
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
        # Normalise indices so the scan below can work with plain offsets
        start_idx = self.text.index(start)
        end_idx = self.text.index(end)
        if self.text.compare(start_idx, '>=', end_idx):
            return
        if self.window_only:
            self._highlight_window(start_idx, end_idx)
            return

        # Tokenise from a safe line start (one not inside a multi-line string
        # according to the current tags) so cost is ~O(region), not O(file).
        base_line = self._safe_start_line(int(start_idx.split('.')[0]))
        content = self.text.get(f'{base_line}.0', 'end')
        if not content:
            return

        line_starts = [0]
        pos = content.find('\n')
        while pos != -1:
            line_starts.append(pos + 1)
            pos = content.find('\n', pos + 1)

        def to_index(offset: int) -> str:
            line = bisect.bisect_right(line_starts, offset) - 1
            return f"{line + base_line}.{offset - line_starts[line]}"

        def to_offset(index: str) -> int:
            line, col = map(int, index.split('.'))
            return line_starts[line - base_line] + col

        region_start = to_offset(start_idx)
        region_end = to_offset(end_idx)

        # Lazily tokenised: only as far as the region (plus straddling
        # strings) needs.
        matches = []
        it = self._compiled_pattern.finditer(content)

        def upto(offset: int) -> None:
            while not matches or matches[-1].start() <= offset:
                m = next(it, None)
                if m is None:
                    return
                matches.append(m)

        # A string token straddling the region end must be fully covered,
        # otherwise its tail keeps stale tags from before the edit.
        # Likewise, if the "inside a string" state at the region end differs
        # from what the old tags say, everything below is stale: extend to
        # the end of the document.
        def string_at(offset: int):
            upto(offset)
            for m in reversed(matches):
                if m.start() > offset:
                    continue
                if m.end() > offset and m.lastgroup.startswith('string_'):
                    return m
                if m.end() <= offset:
                    break
            return None

        def stale_at(offset: int) -> bool:
            """True if the old tags disagree with the new tokenisation."""
            old = 'string' in self.text.tag_names(to_index(offset))
            return old != (string_at(offset) is not None)

        if region_end < len(content):
            if stale_at(region_end):
                region_end = len(content)
            else:
                tok = string_at(region_end)
                if tok is not None and tok.start() < region_end:
                    region_end = tok.end()
                    if region_end < len(content) and stale_at(region_end):
                        region_end = len(content)
            end_idx = to_index(region_end)
        upto(region_end)

        # Remove existing tags in region
        for tag in ['keyword', 'builtin', 'string', 'comment', 'number',
                    'operator', 'decorator', 'class_name', 'function_name',
                    'parameter', 'self_param', 'constant']:
            self.text.tag_remove(tag, start_idx, end_idx)

        for match in matches:
            if match.start() >= region_end:
                break
            if match.end() <= region_start:
                continue
            # lastgroup is e.g. "keyword_9"; strip the _N suffix
            tag_name = match.lastgroup.rsplit('_', 1)[0]
            self.text.tag_add(tag_name, to_index(match.start()), to_index(match.end()))

    # Large files: lines around the screen that are coloured, and the longest
    # line that is tokenised (a longer one stays plain).
    WINDOW_MARGIN_LINES = 20
    WINDOW_MAX_LINE_CHARS = 2000
    _TOKEN_TAGS = ('keyword', 'builtin', 'string', 'comment', 'number', 'operator',
                   'decorator', 'class_name', 'function_name', 'parameter',
                   'self_param', 'constant')

    # Lines read per step of the string scan; each step leaves a checkpoint.
    SCAN_CHUNK_LINES = 2000

    def invalidate_from(self, line: int) -> None:
        """Forget string state that an edit of ``line`` may have changed."""
        keep = max(bisect.bisect_right(self._scan_lines, line), 1)
        del self._scan_lines[keep:], self._scan_quotes[keep:]

    def _quote_open_at(self, line: int) -> str:
        """The triple quote open at the start of ``line``, or "".

        Only the text since the nearest checkpoint above is read, so after the
        first visit a lookup costs at most SCAN_CHUNK_LINES lines.
        """
        i = bisect.bisect_right(self._scan_lines, line) - 1
        at, quote = self._scan_lines[i], self._scan_quotes[i]
        while at < line:
            step = min(at + self.SCAN_CHUNK_LINES, line)
            quote = open_triple_quote(self.text.get(f'{at}.0', f'{step}.0'), quote)
            at = step
            # Keep one checkpoint per chunk, not one per line scrolled past
            if at - self._scan_lines[i] >= self.SCAN_CHUNK_LINES:
                i += 1
                self._scan_lines.insert(i, at)
                self._scan_quotes.insert(i, quote)
        return quote

    def _visible_lines(self) -> tuple:
        top = int(self.text.index("@0,0").split('.')[0])
        bottom = int(self.text.index(f"@0,{self.text.winfo_height()}").split('.')[0])
        return top, bottom

    def _highlight_window(self, start_idx: str, end_idx: str) -> None:
        """Colour the requested lines that lie near the screen, reading only those.

        Tokenising costs in proportion to the window, not the file. A
        triple-quoted string that began above the window is found by
        _quote_open_at. A line over WINDOW_MAX_LINE_CHARS stays plain.
        """
        top, bottom = self._visible_lines()
        total = int(self.text.index('end').split('.')[0]) - 1  # "end-1c" would walk a huge last line
        first = max(int(start_idx.split('.')[0]), top - self.WINDOW_MARGIN_LINES, 1)
        last = min(int(end_idx.split('.')[0]), bottom + self.WINDOW_MARGIN_LINES, total)
        if first > last:
            return
        for tag in self._TOKEN_TAGS:
            self.text.tag_remove(tag, f'{first}.0', f'{last}.end')
        lines = []
        for n in range(first, last + 1):
            # Read one char past the limit: a newline inside it means the line is short
            head = self.text.get(f'{n}.0', f'{n}.0+{self.WINDOW_MAX_LINE_CHARS + 1}c')
            lines.append(head.split('\n', 1)[0] if '\n' in head else '')
        # Re-open a string that began above, so the pattern sees its start;
        # the columns of the first line are shifted back below.
        quote = self._quote_open_at(first)
        content = quote + '\n'.join(lines)
        shift = len(quote)
        row, line_start = first, 0
        for match in self._compiled_pattern.finditer(content):
            tag_name = match.lastgroup.rsplit('_', 1)[0]
            # Tokens (triple-quoted strings) may span lines: locate both ends
            while True:
                nxt = content.find('\n', line_start)
                if nxt == -1 or nxt >= match.start():
                    break
                line_start = nxt + 1
                row += 1
            end_row = row + content.count('\n', match.start(), match.end())
            end_col = (match.end() - (content.rfind('\n', 0, match.end()) + 1)
                       if end_row > row else match.end() - line_start)
            start_col = match.start() - line_start
            if row == first:
                start_col = max(start_col - shift, 0)
            if end_row == first:
                end_col = max(end_col - shift, 0)
            self.text.tag_add(tag_name, f'{row}.{start_col}', f'{end_row}.{end_col}')

    def _safe_start_line(self, line: int) -> int:
        """Nearest line at or above `line` whose start is outside any string."""
        while line > 1 and 'string' in self.text.tag_names(f'{line}.0'):
            r = self.text.tag_prevrange('string', f'{line}.0+1c')
            new_line = int(str(r[0]).split('.')[0]) if r else line - 1
            line = new_line if new_line < line else line - 1
        return max(line, 1)

    def highlight_current_line(self):
        """Highlight the current line (nothing when the preference is off)."""
        self.text.tag_remove('current_line', '1.0', 'end')
        if not self.current_line_enabled:
            return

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
            open_bracket: The bracket character at `start`
            close_bracket: Its partner character
            direction: 1 for forward, -1 for backward

        Returns:
            Position of matching bracket or None
        """
        # Bounded window: never read the whole document per cursor move.
        limit = self.BRACKET_SEARCH_CHARS
        if direction > 0:
            text = self.text.get(f'{start}+1c', f'{start}+{limit + 1}c')
        else:
            text = self.text.get(f'{start}-{limit}c', start)

        def skipped(offset: int) -> bool:
            """True if the bracket at `offset` (from start) is in a string/comment."""
            names = self.text.tag_names(self._offset_index(start, offset))
            return 'string' in names or 'comment' in names

        # Brackets inside strings/comments are ignored, unless the origin
        # bracket is itself inside one (then only match within that kind).
        origin_skipped = skipped(0)

        depth = 1
        for m in self._BRACKET_RE.finditer(text) if direction > 0 else \
                reversed(list(self._BRACKET_RE.finditer(text))):
            char = m.group()
            if direction > 0:
                offset = m.start() + 1
            else:
                offset = m.start() - len(text)  # negative, distance back from start
            if skipped(offset) != origin_skipped:
                continue
            # `open_bracket` is the origin character, `close_bracket` its partner
            if char == open_bracket:
                depth += 1
            elif char == close_bracket:
                depth -= 1
            if depth == 0:
                return self._offset_index(start, offset)

        return None

    # Characters examined on each side of the cursor when matching brackets
    BRACKET_SEARCH_CHARS = 100_000
    _BRACKET_RE = re.compile(r'[()\[\]{}]')

    def _offset_index(self, start: str, offset: int) -> str:
        """Text index `offset` characters from `start` (may be negative)."""
        if offset >= 0:
            return self.text.index(f'{start}+{offset}c')
        return self.text.index(f'{start}-{-offset}c')

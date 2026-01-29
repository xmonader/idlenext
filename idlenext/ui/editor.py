"""Code editor widget with line numbers and syntax highlighting."""

import tkinter as tk
from tkinter import ttk
from typing import Optional, Callable, Set, List

from idlenext.services.syntax.highlighter import SyntaxHighlighter
from idlenext.services.syntax.themes import Theme, get_theme
from idlenext.services.completion.completer import Completer, Completion
from idlenext.services.completion.popup import CompletionPopup, CalltipPopup
from idlenext.services.snippets.manager import SnippetManager, Snippet
from idlenext.ui.minimap import Minimap


class LineNumbers(tk.Canvas):
    """Canvas widget displaying line numbers."""

    def __init__(self, parent, text_widget: tk.Text, **kwargs):
        super().__init__(parent, **kwargs)

        self.text_widget = text_widget
        self._line_count = 0
        self._font = ("Monospace", 11)
        self._fg_color = "#999999"
        self._bg_color = "#f0f0f0"
        self._breakpoints: Set[int] = set()
        self._current_line: Optional[int] = None

        self.configure(
            width=50,
            highlightthickness=0,
            bg=self._bg_color,
        )

        # Bind click for breakpoints
        self.bind("<Button-1>", self._on_click)

        self._on_breakpoint_toggle: Optional[Callable[[int], None]] = None

    def set_breakpoint_callback(self, callback: Callable[[int], None]) -> None:
        """Set callback for breakpoint toggle."""
        self._on_breakpoint_toggle = callback

    def set_theme(self, theme: Theme) -> None:
        """Update colors from theme."""
        self._bg_color = theme.line_numbers_bg
        self._fg_color = theme.line_numbers_fg
        self.configure(bg=self._bg_color)
        self.redraw()

    def set_font(self, font: tuple) -> None:
        """Set the font for line numbers."""
        self._font = font
        self.redraw()

    def set_breakpoints(self, lines: Set[int]) -> None:
        """Set which lines have breakpoints."""
        self._breakpoints = lines
        self.redraw()

    def set_current_line(self, line: Optional[int]) -> None:
        """Set the current execution line (for debugging)."""
        self._current_line = line
        self.redraw()

    def redraw(self) -> None:
        """Redraw all line numbers."""
        self.delete("all")

        # Get visible line range
        first_visible = self.text_widget.index("@0,0")
        last_visible = self.text_widget.index(f"@0,{self.text_widget.winfo_height()}")

        first_line = int(first_visible.split('.')[0])
        last_line = int(last_visible.split('.')[0])

        # Get total lines
        total_lines = int(self.text_widget.index('end-1c').split('.')[0])

        # Adjust canvas width based on number of digits
        digits = len(str(total_lines))
        width = max(40, digits * 10 + 20)
        self.configure(width=width)

        # Draw line numbers
        for line_num in range(first_line, last_line + 1):
            # Get y coordinate for this line
            try:
                bbox = self.text_widget.bbox(f"{line_num}.0")
                if bbox is None:
                    continue
                y = bbox[1]
            except tk.TclError:
                continue

            # Draw breakpoint indicator
            if line_num in self._breakpoints:
                self.create_oval(
                    3, y + 2,
                    13, y + 12,
                    fill="#ff0000",
                    outline="#cc0000",
                    tags="breakpoint"
                )

            # Draw current line indicator
            if line_num == self._current_line:
                self.create_polygon(
                    16, y + 7,
                    24, y + 3,
                    24, y + 11,
                    fill="#00aa00",
                    outline="#008800",
                    tags="current"
                )

            # Draw line number
            self.create_text(
                width - 5, y,
                anchor="ne",
                text=str(line_num),
                font=self._font,
                fill=self._fg_color,
                tags="line_number"
            )

    def _on_click(self, event) -> None:
        """Handle click to toggle breakpoint."""
        # Find which line was clicked
        # Get the y coordinate relative to text widget
        y = event.y

        # Find corresponding line in text widget
        index = self.text_widget.index(f"@0,{y}")
        line = int(index.split('.')[0])

        if self._on_breakpoint_toggle:
            self._on_breakpoint_toggle(line)


class CodeEditor(ttk.Frame):
    """Code editor widget with line numbers and syntax highlighting."""

    def __init__(self, parent, settings=None, **kwargs):
        super().__init__(parent, **kwargs)

        self.settings = settings
        self._filepath: Optional[str] = None
        self._modified = False
        self._on_modified: Optional[Callable[[bool], None]] = None
        self._on_cursor_move: Optional[Callable[[int, int], None]] = None

        # Get theme
        theme_name = settings.theme if settings else "light"
        self._theme = get_theme(theme_name)

        # Create main container
        self._create_widgets()

        # Initialize services
        self._highlighter = SyntaxHighlighter(self.text, self._theme)
        self._completer = Completer()
        self._snippet_manager = SnippetManager()

        # Create popups
        self._completion_popup = CompletionPopup(
            self.text,
            on_select=self._on_completion_select
        )
        self._calltip_popup = CalltipPopup(self.text)

        # Snippet expansion state
        self._snippet_active = False
        self._snippet_tab_stops: List = []
        self._snippet_tab_index = 0

        # Apply theme
        self._apply_theme()

        # Bind events
        self._bind_events()

        # Focus the text widget
        self.text.focus_set()

    def _create_widgets(self) -> None:
        """Create editor widgets."""
        # Main container with line numbers and text
        self._container = ttk.Frame(self)
        self._container.pack(fill="both", expand=True)

        # Text widget with scrollbars
        self.text = tk.Text(
            self._container,
            wrap="none",
            undo=True,
            autoseparators=True,
            maxundo=-1,
            font=("Monospace", 11),
            padx=5,
            pady=5,
        )

        # Vertical scrollbar
        self._v_scrollbar = ttk.Scrollbar(self._container, orient="vertical",
                                           command=self._on_scrollbar)
        self._v_scrollbar.pack(side="right", fill="y")

        # Minimap (initially hidden)
        self.minimap = Minimap(self._container, self.text, width=80)
        self.minimap.set_scroll_callback(self._on_minimap_scroll)
        self._minimap_visible = False

        # Horizontal scrollbar
        h_scrollbar = ttk.Scrollbar(self._container, orient="horizontal",
                                     command=self.text.xview)
        h_scrollbar.pack(side="bottom", fill="x")

        # Line numbers
        self.line_numbers = LineNumbers(self._container, self.text)
        self.line_numbers.pack(side="left", fill="y")

        # Pack text widget
        self.text.pack(side="left", fill="both", expand=True)

        # Configure scrollbars
        self.text.configure(
            yscrollcommand=self._on_scroll,
            xscrollcommand=h_scrollbar.set
        )

    def _on_scroll(self, *args) -> None:
        """Handle vertical scroll - update line numbers and minimap."""
        # Update scrollbar
        if len(args) == 2:
            self._v_scrollbar.set(*args)

        # Redraw line numbers
        self.line_numbers.redraw()

        # Update minimap
        if self._minimap_visible:
            self.minimap.update()

    def _on_scrollbar(self, *args) -> None:
        """Handle scrollbar movement."""
        self.text.yview(*args)
        self.line_numbers.redraw()
        if self._minimap_visible:
            self.minimap.update()

    def _on_minimap_scroll(self, fraction: float) -> None:
        """Handle minimap click/drag to scroll."""
        self.text.yview_moveto(fraction)
        self.line_numbers.redraw()

    def show_minimap(self, show: bool = True) -> None:
        """Show or hide the minimap."""
        if show and not self._minimap_visible:
            self.minimap.pack(side="right", fill="y", before=self._v_scrollbar)
            self._minimap_visible = True
            self.minimap.update()
        elif not show and self._minimap_visible:
            self.minimap.pack_forget()
            self._minimap_visible = False

    def toggle_minimap(self) -> None:
        """Toggle minimap visibility."""
        self.show_minimap(not self._minimap_visible)

    def _apply_theme(self) -> None:
        """Apply the current theme to the editor."""
        self.text.configure(
            background=self._theme.background,
            foreground=self._theme.foreground,
            insertbackground=self._theme.cursor,
            selectbackground=self._theme.selection,
        )
        self.line_numbers.set_theme(self._theme)
        self._highlighter.set_theme(self._theme)

    def _bind_events(self) -> None:
        """Bind editor events."""
        # Text modification
        self.text.bind("<<Modified>>", self._on_text_modified)

        # Key bindings
        self.text.bind("<KeyRelease>", self._on_key_release)
        self.text.bind("<Key>", self._on_key_press)
        self.text.bind("<Return>", self._on_return)
        self.text.bind("<Tab>", self._on_tab)
        self.text.bind("<BackSpace>", self._on_backspace)

        # Cursor movement
        self.text.bind("<ButtonRelease-1>", self._on_cursor_change)
        self.text.bind("<KeyRelease-Up>", self._on_cursor_change)
        self.text.bind("<KeyRelease-Down>", self._on_cursor_change)
        self.text.bind("<KeyRelease-Left>", self._on_cursor_change)
        self.text.bind("<KeyRelease-Right>", self._on_cursor_change)
        self.text.bind("<KeyRelease-Home>", self._on_cursor_change)
        self.text.bind("<KeyRelease-End>", self._on_cursor_change)

        # Completion triggers
        self.text.bind("<Control-space>", self._trigger_completion)
        self.text.bind("<KeyRelease-period>", self._on_period)

        # Bracket matching
        self.text.bind("<KeyRelease-bracketleft>", self._on_bracket)
        self.text.bind("<KeyRelease-bracketright>", self._on_bracket)
        self.text.bind("<KeyRelease-parenleft>", self._on_bracket)
        self.text.bind("<KeyRelease-parenright>", self._on_bracket)
        self.text.bind("<KeyRelease-braceleft>", self._on_bracket)
        self.text.bind("<KeyRelease-braceright>", self._on_bracket)

        # Scroll events for line numbers
        self.text.bind("<MouseWheel>", self._on_mousewheel)
        self.text.bind("<Button-4>", self._on_mousewheel)
        self.text.bind("<Button-5>", self._on_mousewheel)
        self.text.bind("<Configure>", lambda e: self.line_numbers.redraw())

    def _on_text_modified(self, event) -> None:
        """Handle text modification."""
        if self.text.edit_modified():
            if not self._modified:
                self._modified = True
                if self._on_modified:
                    self._on_modified(True)

            # Schedule syntax highlighting
            self._highlighter.schedule_highlight()

            # Update line numbers
            self.line_numbers.redraw()

            # Update minimap
            if self._minimap_visible:
                self.after_idle(self.minimap.update)

    def _on_key_release(self, event) -> None:
        """Handle key release for highlighting."""
        # Update current line highlight
        self._highlighter.highlight_current_line()

        # Update completions as user types (if popup is visible)
        if self._completion_popup.is_visible():
            if event.keysym.isalnum() or event.keysym == 'underscore':
                # Re-trigger completion to filter results
                self._trigger_completion(event)

    def _on_key_press(self, event) -> str:
        """Handle key press."""
        # Handle completion popup navigation - must intercept BEFORE default handling
        if self._completion_popup.is_visible():
            if event.keysym == 'Up':
                self._completion_popup.move_selection(-1)
                return "break"
            elif event.keysym == 'Down':
                self._completion_popup.move_selection(1)
                return "break"
            elif event.keysym == 'Return':
                self._completion_popup.select_current()
                return "break"
            elif event.keysym == 'Tab':
                self._completion_popup.select_current()
                return "break"
            elif event.keysym == 'Escape':
                self._completion_popup.hide()
                return "break"

        # Hide popups and cancel snippet on Escape
        if event.keysym in ('Escape',):
            self._completion_popup.hide()
            self._calltip_popup.hide()
            self._cancel_snippet()

        return None

    def _on_return(self, event) -> None:
        """Handle return key for auto-indent."""
        if self._completion_popup.is_visible():
            self._completion_popup.select_current()
            return "break"

        # Get current line
        line_idx = self.text.index("insert linestart")
        current_line = self.text.get(line_idx, "insert")

        # Calculate indent
        indent = ""
        for char in current_line:
            if char in ' \t':
                indent += char
            else:
                break

        # Increase indent after colon
        if current_line.rstrip().endswith(':'):
            tab_width = self.settings.tab_width if self.settings else 4
            use_tabs = self.settings.get("use_tabs", False) if self.settings else False
            if use_tabs:
                indent += '\t'
            else:
                indent += ' ' * tab_width

        # Insert newline with indent
        self.text.insert("insert", "\n" + indent)
        self.text.see("insert")
        return "break"

    def _on_tab(self, event) -> None:
        """Handle tab key."""
        if self._completion_popup.is_visible():
            self._completion_popup.select_current()
            return "break"

        # If we're in snippet mode, move to next tab stop
        if self._snippet_tab_stops:
            self._next_tab_stop()
            return "break"

        # Check if there's a selection (but not from snippet)
        try:
            sel_start = self.text.index("sel.first")
            sel_end = self.text.index("sel.last")
            # Indent selection
            self._indent_selection()
            return "break"
        except tk.TclError:
            pass

        # Try to expand snippet
        if self._try_expand_snippet():
            return "break"

        # Insert tab/spaces
        tab_width = self.settings.tab_width if self.settings else 4
        use_tabs = self.settings.get("use_tabs", False) if self.settings else False

        if use_tabs:
            self.text.insert("insert", "\t")
        else:
            self.text.insert("insert", " " * tab_width)

        return "break"

    def _try_expand_snippet(self) -> bool:
        """Try to expand a snippet at the current cursor position.

        Returns True if a snippet was expanded.
        """
        # Get the word before cursor
        line_start = self.text.index("insert linestart")
        cursor = self.text.index("insert")
        line_text = self.text.get(line_start, cursor)

        # Find the word (snippet trigger)
        word = ""
        word_start_col = 0
        for i in range(len(line_text) - 1, -1, -1):
            char = line_text[i]
            if char.isalnum() or char == '_':
                word = char + word
                word_start_col = i
            else:
                break

        if not word:
            return False

        # Check if it matches a snippet
        snippet = self._snippet_manager.get_snippet(word)
        if not snippet:
            return False

        # Get current indentation
        indent = ""
        for char in line_text:
            if char in ' \t':
                indent += char
            else:
                break

        # Expand the snippet
        expanded = self._snippet_manager.expand(snippet, indent)

        # Delete the trigger word
        line_num = cursor.split('.')[0]
        word_start = f"{line_num}.{word_start_col}"
        self.text.delete(word_start, cursor)

        # Insert the expanded text
        self.text.insert(word_start, expanded.text)

        # Handle tab stops
        if expanded.tab_stops:
            self._snippet_tab_stops = expanded.tab_stops
            self._snippet_tab_index = 0
            self._snippet_start_pos = word_start
            self._select_tab_stop(0)
        else:
            # Move cursor to final position
            final_pos = f"{word_start}+{expanded.final_position}c"
            self.text.mark_set("insert", final_pos)

        return True

    def _select_tab_stop(self, index: int) -> None:
        """Select the tab stop at the given index."""
        if not self._snippet_tab_stops or index >= len(self._snippet_tab_stops):
            # Done with all tab stops, exit snippet mode
            self._snippet_tab_stops = []
            self._snippet_tab_index = 0
            return

        self._snippet_tab_index = index
        tab_stop = self._snippet_tab_stops[index]
        start_pos = f"{self._snippet_start_pos}+{tab_stop.start}c"
        end_pos = f"{self._snippet_start_pos}+{tab_stop.end}c"

        # Clear any existing selection
        self.text.tag_remove("sel", "1.0", "end")

        if tab_stop.placeholder:
            # Select the placeholder text
            self.text.tag_add("sel", start_pos, end_pos)
            self.text.mark_set("insert", end_pos)
        else:
            # Just position cursor
            self.text.mark_set("insert", start_pos)

        self.text.see("insert")

    def _next_tab_stop(self) -> None:
        """Move to the next tab stop in the snippet."""
        if not self._snippet_tab_stops:
            return

        # Move to next tab stop
        next_index = self._snippet_tab_index + 1

        if next_index >= len(self._snippet_tab_stops):
            # Done with snippet, clear state
            self._snippet_tab_stops = []
            self._snippet_tab_index = 0
        else:
            self._select_tab_stop(next_index)

    def _cancel_snippet(self) -> None:
        """Cancel the current snippet editing session."""
        self._snippet_tab_stops = []
        self._snippet_tab_index = 0

    def _on_backspace(self, event) -> None:
        """Handle backspace for smart dedent."""
        # Get character before cursor
        try:
            before = self.text.get("insert linestart", "insert")
            if before and before.isspace():
                # Delete to previous indent level
                tab_width = self.settings.tab_width if self.settings else 4
                indent = len(before)
                if indent > 0:
                    # Delete to previous tab stop
                    delete_count = indent % tab_width or tab_width
                    delete_count = min(delete_count, indent)
                    self.text.delete(f"insert-{delete_count}c", "insert")
                    return "break"
        except tk.TclError:
            pass

        return None  # Let default handling occur

    def _on_cursor_change(self, event=None) -> None:
        """Handle cursor position change."""
        # Update current line highlight
        self._highlighter.highlight_current_line()

        # Update bracket matching
        self._highlighter.match_brackets()

        # Notify callback
        if self._on_cursor_move:
            line, col = self.get_cursor_position()
            self._on_cursor_move(line, col)

    def _on_bracket(self, event) -> None:
        """Handle bracket input for matching."""
        self.after_idle(self._highlighter.match_brackets)

    def _on_mousewheel(self, event) -> None:
        """Handle mousewheel scrolling."""
        self.after_idle(self.line_numbers.redraw)

    def _on_period(self, event) -> None:
        """Trigger completion after period."""
        # Period is already inserted (KeyRelease), trigger completion immediately
        self._trigger_completion(None)

    def _trigger_completion(self, event) -> str:
        """Trigger code completion."""
        if not (self.settings and self.settings.get("auto_complete", True)):
            return ""

        # Get current position and source
        source = self.text.get("1.0", "end-1c")
        pos = self.text.index("insert")
        line, col = map(int, pos.split('.'))  # line is 1-based, col is 0-based (what Jedi needs)

        # Get completions
        completions = self._completer.get_completions(source, line, col, self._filepath)

        if completions:
            # Get screen position for popup
            bbox = self.text.bbox("insert")
            if bbox:
                x = self.text.winfo_rootx() + bbox[0]
                y = self.text.winfo_rooty() + bbox[1] + bbox[3]
                self._completion_popup.show(completions, x, y)
        else:
            self._completion_popup.hide()

        return "break" if event and event.keysym == 'space' else ""

    def _on_completion_select(self, completion: Completion) -> None:
        """Handle completion selection."""
        # Find the partial word to replace
        insert_pos = self.text.index("insert")
        line_start = self.text.index("insert linestart")
        line_text = self.text.get(line_start, insert_pos)

        # Find word start
        word_start = len(line_text)
        for i in range(len(line_text) - 1, -1, -1):
            char = line_text[i]
            if not (char.isalnum() or char == '_'):
                break
            word_start = i

        # Calculate positions
        word_start_pos = f"{insert_pos.split('.')[0]}.{word_start}"

        # Replace partial word with completion
        self.text.delete(word_start_pos, insert_pos)
        self.text.insert(word_start_pos, completion.name)

    def _indent_selection(self) -> None:
        """Indent selected lines."""
        try:
            sel_start = self.text.index("sel.first linestart")
            sel_end = self.text.index("sel.last lineend")

            tab_width = self.settings.tab_width if self.settings else 4
            use_tabs = self.settings.get("use_tabs", False) if self.settings else False
            indent = '\t' if use_tabs else ' ' * tab_width

            # Get selected lines
            start_line = int(sel_start.split('.')[0])
            end_line = int(sel_end.split('.')[0])

            for line_num in range(start_line, end_line + 1):
                self.text.insert(f"{line_num}.0", indent)

            # Restore selection
            self.text.tag_add("sel", sel_start, f"{end_line}.end")

        except tk.TclError:
            pass

    def dedent_selection(self) -> None:
        """Dedent selected lines."""
        try:
            sel_start = self.text.index("sel.first linestart")
            sel_end = self.text.index("sel.last lineend")

            tab_width = self.settings.tab_width if self.settings else 4

            start_line = int(sel_start.split('.')[0])
            end_line = int(sel_end.split('.')[0])

            for line_num in range(start_line, end_line + 1):
                line = self.text.get(f"{line_num}.0", f"{line_num}.end")
                if line.startswith('\t'):
                    self.text.delete(f"{line_num}.0", f"{line_num}.1")
                elif line.startswith(' ' * tab_width):
                    self.text.delete(f"{line_num}.0", f"{line_num}.{tab_width}")

        except tk.TclError:
            pass

    # Public API

    def set_theme(self, theme: Theme) -> None:
        """Set the editor theme."""
        self._theme = theme
        self._apply_theme()

    def get_text(self) -> str:
        """Get all text content."""
        return self.text.get("1.0", "end-1c")

    def set_text(self, content: str) -> None:
        """Set text content."""
        self.text.delete("1.0", "end")
        self.text.insert("1.0", content)
        self.text.edit_reset()  # Clear undo history
        self.text.edit_modified(False)
        self._modified = False

        # Highlight
        self._highlighter.highlight_all()
        self.line_numbers.redraw()

    def get_cursor_position(self) -> tuple:
        """Get cursor position as (line, column)."""
        pos = self.text.index("insert")
        line, col = map(int, pos.split('.'))
        return line, col + 1  # 1-based column

    def set_cursor_position(self, line: int, column: int) -> None:
        """Set cursor position."""
        self.text.mark_set("insert", f"{line}.{column - 1}")
        self.text.see("insert")

    def get_selection(self) -> Optional[tuple]:
        """Get selection range or None."""
        try:
            start = self.text.index("sel.first")
            end = self.text.index("sel.last")
            return (start, end)
        except tk.TclError:
            return None

    @property
    def filepath(self) -> Optional[str]:
        """Get the file path."""
        return self._filepath

    @filepath.setter
    def filepath(self, value: Optional[str]) -> None:
        """Set the file path."""
        self._filepath = value

    @property
    def modified(self) -> bool:
        """Check if content is modified."""
        return self._modified

    @modified.setter
    def modified(self, value: bool) -> None:
        """Set modified state."""
        self._modified = value
        self.text.edit_modified(value)
        if self._on_modified:
            self._on_modified(value)

    def set_modified_callback(self, callback: Callable[[bool], None]) -> None:
        """Set callback for modification changes."""
        self._on_modified = callback

    def set_cursor_callback(self, callback: Callable[[int, int], None]) -> None:
        """Set callback for cursor movement."""
        self._on_cursor_move = callback

    def set_breakpoint_callback(self, callback: Callable[[int], None]) -> None:
        """Set callback for breakpoint toggles."""
        self.line_numbers.set_breakpoint_callback(callback)

    def set_breakpoints(self, lines: Set[int]) -> None:
        """Set which lines have breakpoints."""
        self.line_numbers.set_breakpoints(lines)

    def set_current_debug_line(self, line: Optional[int]) -> None:
        """Set the current debug execution line."""
        self.line_numbers.set_current_line(line)

    def goto_line(self, line: int) -> None:
        """Go to a specific line."""
        self.text.mark_set("insert", f"{line}.0")
        self.text.see("insert")
        self._on_cursor_change()

    def find_text(self, pattern: str, case_sensitive: bool = False,
                  regex: bool = False, start: str = "1.0") -> Optional[str]:
        """Find text in the editor.

        Returns the index of the match or None.
        """
        if not pattern:
            return None

        search_args = {"forwards": True}
        if not case_sensitive:
            search_args["nocase"] = True
        if regex:
            search_args["regexp"] = True

        try:
            pos = self.text.search(pattern, start, "end", **search_args)
            return pos if pos else None
        except tk.TclError:
            return None

    def replace_text(self, old: str, new: str, all_occurrences: bool = False) -> int:
        """Replace text. Returns count of replacements."""
        count = 0
        start = "1.0"

        while True:
            pos = self.find_text(old, start=start)
            if not pos:
                break

            end_pos = f"{pos}+{len(old)}c"
            self.text.delete(pos, end_pos)
            self.text.insert(pos, new)
            count += 1

            if not all_occurrences:
                break

            start = f"{pos}+{len(new)}c"

        return count

    def undo(self) -> None:
        """Undo last change."""
        try:
            self.text.edit_undo()
        except tk.TclError:
            pass  # Nothing to undo

    def redo(self) -> None:
        """Redo last undone change."""
        try:
            self.text.edit_redo()
        except tk.TclError:
            pass  # Nothing to redo

    def cut(self) -> None:
        """Cut selection to clipboard."""
        try:
            self.text.event_generate("<<Cut>>")
        except tk.TclError:
            pass

    def copy(self) -> None:
        """Copy selection to clipboard."""
        try:
            self.text.event_generate("<<Copy>>")
        except tk.TclError:
            pass

    def paste(self) -> None:
        """Paste from clipboard."""
        try:
            self.text.event_generate("<<Paste>>")
        except tk.TclError:
            pass

    def select_all(self) -> None:
        """Select all text."""
        self.text.tag_add("sel", "1.0", "end")

    def focus(self) -> None:
        """Focus the text widget."""
        self.text.focus_set()

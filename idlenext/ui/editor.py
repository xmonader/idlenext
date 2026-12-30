"""Code editor widget with line numbers and syntax highlighting."""

import bisect
import re
import sys
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk
from contextlib import contextmanager
from typing import Optional, Callable, Set, List, Dict, Tuple

from idlenext.core.large_file import plain_mode_reason
from idlenext.core.utils import next_line_indent
from idlenext.core.formatting import (
    FORMAT_WIDTH, comment_lines, format_block, paragraph_span, strip_trailing_whitespace,
    tabify_lines, uncomment_lines, untabify_lines,
)
from idlenext.services.syntax.highlighter import SyntaxHighlighter
from idlenext.services.syntax.themes import Theme, get_theme
from idlenext.services.completion.completer import (
    JEDI_MISSING_EVENT, Completer, Completion, word_typed_since)
from idlenext.services.completion.popup import CompletionPopup, CalltipPopup
from idlenext.services.snippets.manager import SnippetManager
from idlenext.ui import design
from idlenext.ui.code_context import CodeContextBar, DEFAULT_MAX_LINES
from idlenext.ui.design import SP_1, SP_2, SP_3, SP_4
from idlenext.ui.minimap import Minimap, _mix
from idlenext.ui.calltips import CalltipController
from idlenext.ui.diagnostics_view import EditorDiagnostics


class LineNumbers(tk.Canvas):
    """Gutter canvas: right-aligned line numbers, breakpoints, debug arrow."""

    _MARKER_W = SP_4 + SP_1   # left column reserved for breakpoint/arrow
    _MIN_DIGITS = 3           # keeps width stable up to 999 lines

    def __init__(self, parent, text_widget: tk.Text, **kwargs):
        kwargs.setdefault("highlightthickness", 0)
        kwargs.setdefault("borderwidth", 0)
        super().__init__(parent, **kwargs)

        self.text_widget = text_widget
        self._line_count = 0
        self._font = design.font(self, "code_small")
        self._fg_color = "#999999"
        self._bg_color = "#ffffff"
        self._text_color = "#000000"
        self._error_color = "#cc0000"
        self._debug_color = "#aa7700"
        self._warning_color = "#aa7700"
        self._diag_errors: Set[int] = set()
        self._diag_warnings: Set[int] = set()
        self._breakpoints: Set[int] = set()
        self._conditional: Set[int] = set()
        self._disabled: Set[int] = set()
        self._current_line: Optional[int] = None
        self._cursor_line: Optional[int] = None
        self._hover_line: Optional[int] = None
        self._width = 0

        self.configure(width=50, bg=self._bg_color)

        self.bind("<Button-1>", self._on_click)
        self.bind("<Button-3>", self._on_context)
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)

        self._on_breakpoint_toggle: Optional[Callable[[int], None]] = None
        self._on_breakpoint_menu: Optional[Callable[[int, int, int], None]] = None

    def set_breakpoint_menu_callback(self, callback: Callable[[int, int, int], None]) -> None:
        """Set callback(line, x_root, y_root) for a right-click on the gutter."""
        self._on_breakpoint_menu = callback

    def set_breakpoint_callback(self, callback: Callable[[int], None]) -> None:
        """Set callback for breakpoint toggle."""
        self._on_breakpoint_toggle = callback

    def set_theme(self, theme: Theme) -> None:
        """Update colors from the syntax theme and design tokens."""
        tokens = design.current(self)
        self._bg_color = theme.line_numbers_bg
        self._fg_color = theme.line_numbers_fg
        self._text_color = theme.foreground
        self._error_color = tokens["error"]
        self._debug_color = tokens["warning"]
        self._warning_color = tokens["warning"]
        self.configure(bg=self._bg_color)
        self.redraw()

    def set_font(self, font) -> None:
        """Set the font for line numbers."""
        self._font = font
        self.redraw()

    def set_breakpoints(self, lines: Set[int], conditional: Set[int] = frozenset(),
                        disabled: Set[int] = frozenset()) -> None:
        """Set which lines have breakpoints.

        ``conditional`` (diamond) and ``disabled`` (hollow) are subsets of ``lines``.
        """
        self._breakpoints = lines
        self._conditional = set(conditional)
        self._disabled = set(disabled)
        self.redraw()

    def set_diagnostic_lines(self, errors: Set[int], warnings: Set[int]) -> None:
        """Mark lines that have errors or warnings (a bar by the text edge)."""
        if errors != self._diag_errors or warnings != self._diag_warnings:
            self._diag_errors = set(errors)
            self._diag_warnings = set(warnings)
            self.redraw()

    def set_current_line(self, line: Optional[int]) -> None:
        """Set the current execution line (for debugging)."""
        self._current_line = line
        self.redraw()

    def set_cursor_line(self, line: Optional[int]) -> None:
        """Emphasise the number of the line holding the text cursor."""
        if line != self._cursor_line:
            self._cursor_line = line
            self.redraw()

    def _gutter_width(self, total_lines: int) -> int:
        digits = max(self._MIN_DIGITS, len(str(total_lines)))
        try:
            char_w = tkfont.Font(font=self._font).measure("0")
        except tk.TclError:
            char_w = 8
        return self._MARKER_W + digits * char_w + SP_3

    def redraw(self) -> None:
        """Redraw all visible line numbers and markers."""
        self.delete("all")

        first_line = int(self.text_widget.index("@0,0").split('.')[0])
        last_line = int(self.text_widget.index(
            f"@0,{self.text_widget.winfo_height()}").split('.')[0])
        total_lines = int(self.text_widget.index('end').split('.')[0]) - 1

        width = self._gutter_width(total_lines)
        if width != self._width:
            self._width = width
            self.configure(width=width)

        if self._cursor_line is None:
            self._cursor_line = int(self.text_widget.index("insert").split('.')[0])

        for line_num in range(first_line, last_line + 1):
            try:
                bbox = self.text_widget.bbox(f"{line_num}.0")
            except tk.TclError:
                continue
            if bbox is None:
                continue
            y, h = bbox[1], bbox[3]
            cy = y + h / 2

            if line_num == self._current_line:
                self.create_polygon(
                    SP_1, cy - 5, SP_1 + 9, cy, SP_1, cy + 5,
                    fill=self._debug_color, outline=self._debug_color,
                    tags="current",
                )
            if line_num in self._breakpoints:
                self._draw_breakpoint(line_num, cy)
            elif line_num == self._hover_line:
                faint = _mix(self._error_color, self._bg_color, 0.30)
                self.create_oval(
                    SP_2 - 3, cy - 5, SP_2 + 7, cy + 5,
                    fill=faint, outline=faint, tags="hover",
                )

            if line_num in self._diag_errors or line_num in self._diag_warnings:
                color = self._error_color if line_num in self._diag_errors else self._warning_color
                self.create_rectangle(width - 3, y, width, y + h, fill=color, outline=color,
                                      tags="diagnostic")

            self.create_text(
                width - SP_3, cy,
                anchor="e",
                text=str(line_num),
                font=self._font,
                fill=self._text_color if line_num == self._cursor_line else self._fg_color,
                tags="line_number",
            )

    def _draw_breakpoint(self, line_num: int, cy: float) -> None:
        """Circle = plain, diamond = conditional, outline only = disabled."""
        r = 3 if line_num == self._current_line else 5
        cx = SP_2 + 2
        disabled = line_num in self._disabled
        conditional = line_num in self._conditional
        tags = ["breakpoint"]
        if conditional:
            tags.append("breakpoint_conditional")
        if disabled:
            tags.append("breakpoint_disabled")
        style = dict(fill="" if disabled else self._error_color,
                     outline=self._error_color, width=2 if disabled else 1,
                     tags=tuple(tags))
        if conditional:
            r += 1
            self.create_polygon(cx, cy - r, cx + r, cy, cx, cy + r, cx - r, cy, **style)
        else:
            self.create_oval(cx - r, cy - r, cx + r, cy + r, **style)

    def _line_at(self, y: int) -> int:
        return int(self.text_widget.index(f"@0,{y}").split('.')[0])

    def _on_motion(self, event) -> None:
        self.configure(cursor="hand2")
        line = self._line_at(event.y)
        if line != self._hover_line:
            self._hover_line = line
            self.redraw()

    def _on_leave(self, event) -> None:
        self.configure(cursor="")
        if self._hover_line is not None:
            self._hover_line = None
            self.redraw()

    def _on_click(self, event) -> None:
        """Handle click to toggle breakpoint."""
        line = self._line_at(event.y)
        if self._on_breakpoint_toggle:
            self._on_breakpoint_toggle(line)

    def _on_context(self, event) -> None:
        """Right-click: let the owner show the breakpoint menu for this line."""
        if self._on_breakpoint_menu:
            self._on_breakpoint_menu(self._line_at(event.y), event.x_root, event.y_root)


# Bindtag that carries the app-wide shortcuts. It sits ahead of the Text class
# tag so Tk's own Ctrl+O/H/F/N/Y behaviour never runs for an app shortcut.
APP_SHORTCUT_TAG = "IdleNextShortcuts"

# A typed word of this length opens completion after this pause, as in IDLE
WORD_TRIGGER_LENGTH = 3
WORD_TRIGGER_MS = 300


def install_shortcut_tag(widget: tk.Misc) -> None:
    """Put APP_SHORTCUT_TAG right before the widget's class tag."""
    tags = list(widget.bindtags())
    if APP_SHORTCUT_TAG in tags:
        return
    tags.insert(tags.index(widget.winfo_class()), APP_SHORTCUT_TAG)
    widget.bindtags(tuple(tags))


STATE_SHIFT, STATE_CONTROL = 0x1, 0x4
# Alt is bit 0x20000 in Tk generally and Mod1 (0x8) in X11 key events; on
# Windows 0x8 is Num Lock.
_STATE_ALT = 0x20000 if sys.platform == "win32" else 0x20008
_STATE_MODS = STATE_SHIFT | STATE_CONTROL | _STATE_ALT
_TK_MOD_BITS = {"Shift": STATE_SHIFT, "Control": STATE_CONTROL, "Alt": _STATE_ALT}


def yields_to_app(widget: tk.Misc, event, base: int = 0) -> bool:
    """True if a widget key handler should step aside for an app shortcut.

    Tk runs a widget's ``<Return>`` handler for Ctrl+Return and Alt+Return too.
    A handler calls this first and returns None when it is True, so the app
    shortcut bound to that exact key (on APP_SHORTCUT_TAG) runs instead.
    ``base`` is the modifier state the handler's own pattern already has
    (Ctrl for ``<Control-space>``). A key with no extra modifier, or one no
    shortcut owns, keeps its editing behaviour.
    """
    if event is None:
        return False
    extra = event.state & _STATE_MODS & ~base
    if not extra:
        return False
    for pattern in widget.bind_class(APP_SHORTCUT_TAG):
        parts = pattern.strip("<>").split("-")
        masks = [_TK_MOD_BITS[n] for n in parts[:-1] if n in _TK_MOD_BITS]
        need = 0
        for mask in masks:
            need |= mask
        if (parts[-1] == event.keysym and need & extra
                and all(event.state & bit for bit in masks)):
            return True
    return False


def yielding_handler(widget: tk.Misc, seq: str, func: Callable) -> Callable:
    """Wrap ``func``, bound to Tk pattern ``seq`` on ``widget``, to step aside
    for an app shortcut on the same key plus extra modifiers (see yields_to_app)."""
    base = 0
    for name in seq.strip("<>").split("-")[:-1]:
        base |= _TK_MOD_BITS.get(name, 0)

    def handler(event):
        return None if yields_to_app(widget, event, base) else func(event)
    return handler


class CodeEditor(ttk.Frame):
    """Code editor widget with line numbers and syntax highlighting."""

    def __init__(self, parent, settings=None, **kwargs):
        super().__init__(parent, **kwargs)

        self.settings = settings
        self._filepath: Optional[str] = None
        self._modified = False
        self._saved_text = ""  # snapshot used to detect undo back to clean state
        self._undo_depth = 0
        self._idle_pending: Dict[str, str] = {}
        self._on_modified: Optional[Callable[[bool], None]] = None
        self._on_cursor_move: Optional[Callable[[int, int], None]] = None
        self._on_lines_changed: Optional[Callable[[int, int], None]] = None
        self._suppress_lines_hook = False
        # Edit volume since plain mode was last decided; see _note_size.
        self._edit_churn = 0
        self._plain_recheck_due = False
        self._on_plain_mode_changed: Optional[Callable[[], None]] = None
        # Why the heavy features are off for this text (None: all on); see core/large_file.py
        self.plain_reason: Optional[str] = None
        self._minimap_wanted = False

        # Get theme
        theme_name = settings.theme if settings else "light"
        self._theme = get_theme(theme_name)

        # Create main container
        self._create_widgets()

        # Initialize services
        self._highlighter = SyntaxHighlighter(self.text, self._theme)
        self._completer = Completer()
        self._completion_req = 0  # id of the newest completion request
        self._completion_ctx: Optional[tuple] = None  # (id, index, line prefix)
        self._completion_poll: Optional[str] = None
        self._details_poll: Optional[str] = None
        self._word_timer: Optional[str] = None
        # True while the popup opened by itself and no row was chosen: Return
        # then ends the line as usual instead of taking the first name
        self._popup_unasked = False
        # (word being completed, cursor) as of the last completion request
        self._popup_at: Optional[tuple] = None
        self._chorded: Set[str] = set()  # keys pressed with Control or Alt held
        self._edit_span: Optional[Tuple[int, int]] = None  # dirty lines awaiting re-highlight
        self._edit_hl_id: Optional[str] = None
        self._snippet_manager = SnippetManager()

        # Create popups
        self._completion_popup = CompletionPopup(
            self.text,
            on_select=self._on_completion_select,
            on_need_details=self._request_details,
        )
        self._calltip_popup = CalltipPopup(self.text)
        self._calltips = CalltipController(self)
        self.diagnostics = EditorDiagnostics(self)

        # Snippet expansion state
        self._snippet_active = False
        self._snippet_tab_stops: List = []
        self._snippet_tab_index = 0
        self._snippet_marks: List[str] = []

        # Apply theme, and follow appearance switches
        self._apply_theme()
        self._toplevel = self.winfo_toplevel()
        self._appearance_bind = self._toplevel.bind(
            design.APPEARANCE_EVENT, self._on_appearance_changed, add="+")

        # Bind events
        self._bind_events()
        self._cursor_sync_pending = False
        self._install_lines_proxy()
        self.apply_settings()
        wanted = self.settings.get("show_code_context", False) \
            if hasattr(self.settings, "get") else False
        self.show_code_context(bool(wanted))

        # Focus the text widget
        self.text.focus_set()

    def _create_widgets(self) -> None:
        """Create editor widgets (gutter | text | minimap | scrollbar grid)."""
        self._container = ttk.Frame(self, style="Editor.TFrame")
        self._container.pack(fill="both", expand=True)
        self._container.grid_rowconfigure(0, weight=1)
        self._container.grid_columnconfigure(1, weight=1)

        self.text = tk.Text(
            self._container,
            wrap="none",
            undo=True,
            autoseparators=True,
            maxundo=-1,
            font=design.font(self, "code"),
            padx=SP_3,
            pady=SP_2,
            spacing1=1,
            spacing3=1,
            insertwidth=2,
            insertofftime=0,
            borderwidth=0,
            highlightthickness=0,
            relief="flat",
        )

        self._v_scrollbar = ttk.Scrollbar(self._container, orient="vertical",
                                           command=self._on_scrollbar)
        self._h_scrollbar = ttk.Scrollbar(self._container, orient="horizontal",
                                           command=self.text.xview)

        self.code_context = CodeContextBar(self, self._context_max_lines())
        self._code_context_wanted = False
        self.minimap = Minimap(self._container, self.text, width=88)
        self.minimap.set_scroll_callback(self._on_minimap_scroll)
        self._minimap_visible = False

        self.line_numbers = LineNumbers(self._container, self.text)

        self.line_numbers.grid(row=0, column=0, sticky="ns")
        self.text.grid(row=0, column=1, sticky="nsew")
        self._v_scrollbar.grid(row=0, column=3, sticky="ns")
        self._h_scrollbar.grid(row=1, column=0, columnspan=3, sticky="ew")

        self.text.configure(
            yscrollcommand=self._on_scroll,
            xscrollcommand=self._on_xscroll,
        )

    def _autohide(self, bar: ttk.Scrollbar, lo: str, hi: str) -> None:
        """Set a scrollbar and hide it when everything fits.

        The vertical bar keeps its column (no horizontal text jitter); the
        horizontal bar gives its row back so no empty strip remains.
        """
        bar.set(lo, hi)
        fits = float(lo) <= 0.0 and float(hi) >= 1.0
        horizontal = bar is self._h_scrollbar
        if fits:
            if bar.winfo_ismapped():
                bar.grid_remove()
                if horizontal:
                    self._container.grid_rowconfigure(1, minsize=0)
        elif not bar.winfo_ismapped():
            bar.grid()
            if horizontal:
                self._container.grid_rowconfigure(1, minsize=SP_2 + 2)

    def _on_xscroll(self, lo, hi) -> None:
        self._autohide(self._h_scrollbar, lo, hi)

    def _on_scroll(self, *args) -> None:
        """Handle vertical scroll - update line numbers and minimap."""
        if len(args) == 2:
            self._autohide(self._v_scrollbar, *args)

        # Redraw line numbers
        self.line_numbers.redraw()
        self.code_context.schedule()

        # Newly exposed lines may be stale/untagged
        self._highlighter.schedule_highlight()

        # Update minimap
        if self._minimap_visible:
            self.minimap.schedule_update()

    def _on_scrollbar(self, *args) -> None:
        """Handle scrollbar movement."""
        self.text.yview(*args)
        self._highlighter.schedule_highlight()
        self.line_numbers.redraw()
        self.code_context.schedule()
        if self._minimap_visible:
            self.minimap.schedule_update()

    def _on_minimap_scroll(self, fraction: float) -> None:
        """Handle minimap click/drag to scroll."""
        self.text.yview_moveto(fraction)
        self.line_numbers.redraw()
        self.code_context.schedule()

    def show_minimap(self, show: bool = True) -> None:
        """Show or hide the minimap (it stays hidden while the text is large)."""
        self._minimap_wanted = show
        if show and self.plain_reason:
            return
        if show and not self._minimap_visible:
            self.minimap.grid(row=0, column=2, sticky="ns")
            self._minimap_visible = True
            self.minimap.schedule_update()
        elif not show and self._minimap_visible:
            self.minimap.grid_remove()
            self._minimap_visible = False

    def _context_max_lines(self) -> int:
        value = self.settings.get("code_context_max_lines", DEFAULT_MAX_LINES) \
            if hasattr(self.settings, "get") else DEFAULT_MAX_LINES
        return value if isinstance(value, int) and value > 0 else DEFAULT_MAX_LINES

    def show_code_context(self, show: bool = True) -> None:
        """Show or hide the block context bar (it stays off while the text is large)."""
        self._code_context_wanted = show
        self.code_context.max_lines = self._context_max_lines()
        self.code_context.set_enabled(show and not self.plain_reason)

    def toggle_minimap(self) -> None:
        """Toggle minimap visibility."""
        self.show_minimap(not self._minimap_visible)

    def _after_idle_once(self, key: str, func: Callable[[], None]) -> None:
        """Run func once at idle; coalesces repeats and is cancelled on destroy."""
        if key in self._idle_pending:
            return

        def run():
            self._idle_pending.pop(key, None)
            try:
                func()
            except tk.TclError:
                if self.winfo_exists():
                    raise

        self._idle_pending[key] = self.after_idle(run)

    def destroy(self) -> None:
        """Cancel pending timers before the widgets go away."""
        for after_id in self._idle_pending.values():
            try:
                self.after_cancel(after_id)
            except tk.TclError:
                pass
        self._idle_pending.clear()
        self._completion_ctx = None
        if self._edit_hl_id is not None:
            try:
                self.after_cancel(self._edit_hl_id)
            except tk.TclError:
                pass
            self._edit_hl_id = None
        if self._completion_poll is not None:
            try:
                self.after_cancel(self._completion_poll)
            except tk.TclError:
                pass
            self._completion_poll = None
        if self._details_poll is not None:
            try:
                self.after_cancel(self._details_poll)
            except tk.TclError:
                pass
            self._details_poll = None
        self._cancel_word_trigger()
        self._completer.shutdown()
        self.diagnostics.destroy()
        self._calltips.destroy()
        try:
            self._toplevel.unbind(design.APPEARANCE_EVENT, self._appearance_bind)
        except (tk.TclError, AttributeError):
            pass
        pending = getattr(self._highlighter, "_pending_highlight", None)
        if pending:
            try:
                self.text.after_cancel(pending)
            except tk.TclError:
                pass
            self._highlighter._pending_highlight = None
        super().destroy()

    @contextmanager
    def _undo_group(self):
        """Make all edits inside the block a single undo step."""
        if self._undo_depth == 0:
            self.text.edit_separator()
            self.text.configure(autoseparators=False)
        self._undo_depth += 1
        try:
            yield
        finally:
            self._undo_depth -= 1
            if self._undo_depth == 0:
                self.text.edit_separator()
                self.text.configure(autoseparators=True)

    def apply_settings(self) -> None:
        """Apply the display preferences (line numbers, current-line highlight)."""
        def pref(key: str) -> bool:
            return bool(self.settings.get(key, True)) if self.settings else True

        if pref("show_line_numbers"):
            self.line_numbers.grid()
            self.line_numbers.redraw()
        else:
            self.line_numbers.grid_remove()
        self._highlighter.current_line_enabled = pref("highlight_current_line")
        self._highlighter.highlight_current_line()
        self.diagnostics.refresh()
        self.apply_tab_stops()

    def apply_tab_stops(self) -> None:
        """Draw a tab as tab_width columns of the current font.

        The Text widget measures tab stops in pixels, so this runs again when
        the width setting or the font size changes.
        """
        font = tkfont.Font(font=self.text.cget("font"))
        self.text.configure(tabs=(font.measure("0") * self._tab_width(),))

    def _tab_width(self) -> int:
        width = self.settings.tab_width if self.settings else 4
        return width if isinstance(width, int) and width > 0 else 4

    def _delete_selection(self) -> None:
        """Delete the selection (if any), as a normal Return/typing would."""
        if self.text.tag_ranges("sel"):
            self.text.delete("sel.first", "sel.last")

    def _apply_theme(self) -> None:
        """Apply the current theme to the editor."""
        theme = self._theme
        self.text.configure(
            background=theme.background,
            foreground=theme.foreground,
            insertbackground=theme.cursor,
            selectbackground=theme.selection,
            selectforeground=theme.foreground,
            inactiveselectbackground=theme.selection,
        )
        self.line_numbers.set_theme(theme)
        self.minimap.set_theme(theme)
        self._highlighter.set_theme(theme)
        self._apply_find_tags()
        self.diagnostics.apply_theme()

    def _apply_find_tags(self) -> None:
        """Find-highlight tags: tinted backgrounds below the selection."""
        tokens = design.current(self)
        self.text.tag_configure("find_match", background=tokens["find_match_bg"])
        self.text.tag_configure("find_current", background=tokens["find_current_bg"])
        self.text.tag_configure("debug_line", background=tokens["debug_line_bg"])
        self.text.tag_raise("find_match")
        self.text.tag_raise("find_current", "find_match")
        self.text.tag_raise("sel")

    def _on_appearance_changed(self, event=None) -> None:
        """Re-theme when the app-wide light/dark appearance flips."""
        try:
            if not self.winfo_exists():
                return
            mode = design.mode(self)
            if self._theme.appearance != mode:
                self._theme = get_theme(mode)
            self.text.configure(font=design.font(self, "code"))
            self.line_numbers.set_font(design.font(self, "code_small"))
            self._apply_theme()
            self.code_context.apply_theme()
        except tk.TclError:
            pass

    def _bind_events(self) -> None:
        """Bind editor events."""
        # Text modification
        self.text.bind("<<Modified>>", self._on_text_modified)
        self.text.bind("<<Undo>>", self._on_undo_redo, add="+")
        self.text.bind("<<Redo>>", self._on_undo_redo, add="+")

        # Key bindings
        self.text.bind("<KeyRelease>", self._on_key_release)
        self.text.bind("<Key>", self._on_key_press)
        self.text.bind("<Return>", self._on_return)
        self.text.bind("<Tab>", self._on_tab)
        self.text.bind("<Shift-Tab>", self._on_dedent_key)
        self.text.bind("<ISO_Left_Tab>", self._on_dedent_key)
        # A tag of its own, read first: the KeyRelease-<key> bindings on the
        # widget would hide a plain <KeyRelease> there (Left, ")", ",")
        follow = f"IdleNextPopup{id(self)}"
        self.text.bindtags((follow,) + self.text.bindtags())
        self.text.bind_class(follow, "<KeyRelease>", self._follow_popup)
        self.text.bind_class(follow, "<KeyPress>", self._note_chord)
        self._comment_sequences: List[str] = []
        self._displaced: Dict[str, str] = {}
        self.set_comment_keys(["<Control-slash>"])
        install_shortcut_tag(self.text)
        # No editor meaning; keep Tk's delete-char / kill-line out of the editor,
        # unless the user gave the key to an app command (that runs on the shortcut tag).
        self.text.bind("<Control-d>", self._swallow_unless_app_key("<Control-d>"))
        self.text.bind("<Control-k>", self._swallow_unless_app_key("<Control-k>"))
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
        self.text.bind("<Control-space>", self._on_ctrl_space)
        self.text.bind("<Button-1>", self._on_text_click, add="+")
        self.text.bind("<FocusOut>", self._on_text_focus_out, add="+")
        self.text.bind("<KeyRelease-period>", self._on_period)

        # Bracket matching
        self.text.bind("<KeyRelease-bracketleft>", self._on_bracket)
        self.text.bind("<KeyRelease-bracketright>", self._on_bracket)
        self.text.bind("<KeyRelease-parenleft>", self._on_bracket)
        self.text.bind("<KeyRelease-parenright>", self._on_bracket)
        self.text.bind("<KeyRelease-parenleft>", self._calltips.typed_open_or_comma, add="+")
        self.text.bind("<KeyRelease-comma>", self._calltips.typed_open_or_comma, add="+")
        self.text.bind("<KeyRelease-parenright>", self._calltips.typed_close, add="+")
        self.text.bind("<KeyRelease-braceleft>", self._on_bracket)
        self.text.bind("<KeyRelease-braceright>", self._on_bracket)

        # Scroll events for line numbers
        self.text.bind("<MouseWheel>", self._on_mousewheel)
        self.text.bind("<Button-4>", self._on_mousewheel)
        self.text.bind("<Button-5>", self._on_mousewheel)
        self.text.bind("<Configure>", self._on_text_configure)

    def _on_text_configure(self, event) -> None:
        self.line_numbers.redraw()
        if self.plain_reason:
            self._highlighter.schedule_highlight()  # the window grew: colour the new lines

    def _install_lines_proxy(self) -> None:
        """Intercept Tk text insert/delete to report line-count changes.

        The widget command is renamed and replaced by a Tcl proxy so every
        insert/delete (typing, paste, programmatic) is seen with its exact
        position, which <<Modified>> cannot provide. Tk's undo/redo re-enter
        the widget command with insert/delete, so they are covered too.

        The proxy is Tcl (not a Python command) so that every other widget
        command, and any error it raises, reaches Tk natively: a Python
        command that raises would abort the mainloop instead.
        """
        tk_ = self.text.tk
        name = str(self.text)
        orig = name + "_orig"
        self._text_orig = orig
        pre = tk_.createcommand(f"{name}_pre", self._lines_pre)
        post = tk_.createcommand(f"{name}_post", self._lines_post)
        mark = tk_.createcommand(f"{name}_mark", self._insert_mark_moved)
        tk_.call("rename", name, orig)
        tk_.eval(
            "proc %(n)s {args} {\n"
            "  set cmd [lindex $args 0]\n"
            "  if {$cmd eq \"mark\"} {\n"
            "    set rc [catch {uplevel 1 [linsert $args 0 %(o)s]} result opts]\n"
            "    if {$rc == 0 && [lindex $args 1] eq \"set\" "
            "&& [lindex $args 2] eq \"insert\"} {%(n)s_mark}\n"
            # catch says -level 0, which would fall through and run it twice
            "    dict incr opts -level\n"
            "    return -options $opts $result\n"
            "  }\n"
            "  if {$cmd ne \"insert\" && $cmd ne \"delete\"} {\n"
            "    return [uplevel 1 [linsert $args 0 %(o)s]]\n"
            "  }\n"
            "  if {$cmd eq \"insert\"} {\n"
            "    set map [list \"\\r\\n\" \"\\n\"]\n"
            "    if {[info exists ::%(n)s_paste]} {lappend map \"\\r\" \"\\n\"}\n"
            "    for {set i 2} {$i < [llength $args]} {incr i 2} {\n"
            "      lset args $i [string map $map [lindex $args $i]]\n"
            "    }\n"
            "  }\n"
            "  set change [%(n)s_pre {*}$args]\n"
            "  set rc [catch {uplevel 1 [linsert $args 0 %(o)s]} result opts]\n"
            "  if {$rc == 0 && $change ne \"\"} {%(n)s_post {*}$change}\n"
            "  if {$rc == 0} {%(n)s_mark}\n"
            "  return -options $opts $result\n"
            "}" % {"n": name, "o": orig})
        del pre, post, mark
        # Whatever is inserted by a paste (clipboard or middle-click selection)
        # is plain text: its line endings, even a bare CR, become newlines.
        for event in ("<<Paste>>", "<<PasteSelection>>"):
            self.text.bind(event, self._mark_paste, add="+")

    def _mark_paste(self, _event=None) -> None:
        """Tell the insert proxy that the next insert is pasted text (Tk's own binding runs next)."""
        flag = f"::{self.text}_paste"
        self.text.tk.call("set", flag, "1")
        self.text.after_idle(lambda: self._clear_paste_mark(flag))

    def _clear_paste_mark(self, flag: str) -> None:
        try:
            self.text.tk.call("unset", "-nocomplain", flag)
        except tk.TclError:
            pass

    def _insert_mark_moved(self) -> None:
        """Coalesce every insert-mark move into one idle cursor refresh.

        The insert mark is the single source of truth for the cursor; the
        status bar, gutter emphasis and current-line highlight all follow it.
        """
        if self._cursor_sync_pending:
            return
        self._cursor_sync_pending = True
        try:
            self.text.after_idle(self._sync_cursor)
        except tk.TclError:
            self._cursor_sync_pending = False

    def _sync_cursor(self) -> None:
        self._cursor_sync_pending = False
        try:
            self._on_cursor_change()
        except tk.TclError:
            pass

    def _lines_pre(self, *args) -> str:
        """Compute (start_line delta) for an insert/delete about to happen."""
        if self._suppress_lines_hook:
            return ""
        self.diagnostics.note_edit()
        call = self.text.tk.call
        orig = self._text_orig
        try:
            self._note_edit(args)
            self._note_size(args)
            if not self._on_lines_changed:
                return ""
            if args[0] == "insert" and len(args) >= 3:
                newlines = sum(str(t).count("\n") for t in args[2::2])
                if newlines:
                    line, col = str(call(orig, "index", args[1])).split(".")
                    return f"{int(line) if col == '0' else int(line) + 1} {newlines}"
            elif args[0] == "delete" and len(args) >= 2:
                first = str(call(orig, "index", args[1]))
                last = str(call(orig, "index", args[2])) if len(args) > 2 \
                    else str(call(orig, "index", first + "+1c"))
                removed = str(call(orig, "get", first, last)).count("\n")
                if removed:
                    l1, c1 = first.split(".")
                    c2 = last.split(".")[1]
                    # Whole lines removed -> they (and their breakpoints) go;
                    # otherwise line l1 survives, joined to l2's tail.
                    whole = c1 == "0" and c2 == "0"
                    return f"{int(l1) if whole else int(l1) + 1} {-removed}"
        except (tk.TclError, ValueError):
            pass
        return ""

    # Edit volume (characters inserted, 80 per line deleted) that makes the
    # editor decide again whether the buffer is too big for the full features.
    PLAIN_RECHECK_CHURN = 20_000

    def _note_size(self, args) -> None:
        """Count edit volume; a big paste or delete re-decides plain mode.

        Only a running total is kept, so the whole text is scanned once per
        PLAIN_RECHECK_CHURN characters of editing, never on each keystroke.
        """
        if args[0] == "insert" and len(args) >= 3:
            self._edit_churn += sum(len(str(t)) for t in args[2::2])
        elif args[0] == "delete" and len(args) >= 2:
            call, orig = self.text.tk.call, self._text_orig
            first = int(str(call(orig, "index", args[1])).split(".")[0])
            last = int(str(call(orig, "index", args[2])).split(".")[0]) if len(args) > 2 else first
            self._edit_churn += 1 + 80 * abs(last - first)
        else:
            return
        if self._edit_churn >= self.PLAIN_RECHECK_CHURN:
            self._edit_churn = 0
            self._plain_recheck_due = True
            self._after_idle_once("plain_mode", self._recheck_plain_mode)

    def _recheck_plain_mode(self) -> None:
        """Decide plain mode again for the text as it is now."""
        if not self._plain_recheck_due:
            return
        self._plain_recheck_due = False
        reason = plain_mode_reason(self.get_text())
        was_plain = bool(self.plain_reason)
        if reason == self.plain_reason:
            return
        self._set_plain_mode(reason)
        if bool(reason) != was_plain:
            self._highlighter.highlight_all()
            if self._on_plain_mode_changed:
                self._on_plain_mode_changed()

    def set_plain_mode_callback(self, callback: Callable[[], None]) -> None:
        """Set callback() fired when an edit switches the large-file features on or off."""
        self._on_plain_mode_changed = callback

    def _note_edit(self, args) -> None:
        """Record the exact lines an insert/delete dirties for re-highlighting."""
        if args[0] == "insert" and len(args) >= 3:
            line = int(str(self.text.tk.call(self._text_orig, "index", args[1])).split(".")[0])
            last = line + sum(str(t).count("\n") for t in args[2::2])
        elif args[0] == "delete" and len(args) >= 2:
            line = last = int(str(self.text.tk.call(
                self._text_orig, "index", args[1])).split(".")[0])
        else:
            return
        self._highlighter.invalidate_from(line)
        first, end = self._edit_span or (line, last)
        self._edit_span = (min(first, line), max(end, last))
        if self._edit_hl_id is None:
            self._edit_hl_id = self.after(40, self._rehighlight_edit)

    def _lines_post(self, start: str, delta: str) -> None:
        if not self._on_lines_changed:
            return
        try:
            self._on_lines_changed(int(start), int(delta))
        except Exception:
            self.report_callback_exception(*sys.exc_info())

    def set_lines_changed_callback(self, callback: Callable[[int, int], None]) -> None:
        """Set callback(start_line, delta) fired when edits add/remove lines.

        Lines >= start_line move by delta; for delta < 0 lines in
        [start_line, start_line - delta) were deleted.
        """
        self._on_lines_changed = callback

    def _on_text_modified(self, event) -> None:
        """Handle text modification.

        Tk only emits <<Modified>> when its flag flips to True, so the flag is
        cleared here to get one event per edit. Dirty state is tracked in
        self._modified instead.
        """
        if not self.text.edit_modified():
            return
        self.text.edit_modified(False)

        if not self._modified:
            self._modified = True
            if self._on_modified:
                self._on_modified(True)

        # Schedule syntax highlighting: the visible region, plus the edited
        # lines themselves (an edit far above the viewport can change string
        # state for the viewport).
        self._highlighter.schedule_highlight()

        # Update line numbers
        self.line_numbers.redraw()
        self.code_context.invalidate()

        # Update minimap (debounced)
        if self._minimap_visible:
            self.minimap.schedule_update()

    def _rehighlight_edit(self) -> None:
        """Debounced: re-tokenise the edited lines (extends to end of
        document by itself when string state below them changed)."""
        self._edit_hl_id = None
        # A big paste must be judged before its lines are tokenised.
        self._recheck_plain_mode()
        span, self._edit_span = self._edit_span, None
        if span is None:
            return
        last = int(self.text.index("end-1c").split('.')[0])
        first, end = min(span[0], last), min(span[1], last)
        self._highlighter.highlight_region(f"{first}.0", f"{end}.end")

    def _on_undo_redo(self, event=None) -> None:
        """After undo/redo, clear the dirty flag if text matches the saved text."""
        self._after_idle_once("undo_check", self._sync_modified_with_saved)

    def _sync_modified_with_saved(self) -> None:
        if self._modified and self.get_text() == self._saved_text:
            self._modified = False
            if self._on_modified:
                self._on_modified(False)

    def _on_key_release(self, event) -> None:
        """Handle key release for highlighting."""
        # Update current line highlight
        self._highlighter.highlight_current_line()

        if not self._completion_popup.is_visible():
            self._watch_typed_word(event)

    def _completion_place(self) -> tuple:
        """((line, text before the word, text after the cursor), cursor)."""
        before = self.text.get("insert linestart", "insert")
        head = before[:len(before) - len(re.search(r"\w*$", before).group())]
        word = (self.text.index("insert linestart"), head,
                self.text.get("insert", "insert lineend"))
        return word, (self.text.index("insert"), before)

    def _drop_left_popup(self) -> None:
        """Close the popup if the cursor is no longer at the end of its word."""
        if self._completion_popup.is_visible() and self._popup_at \
                and self._completion_place()[0] != self._popup_at[0]:
            self._completion_req += 1  # drop a refresh still running
            self._completion_ctx = None
            self._completion_popup.hide()

    def _follow_popup(self, event) -> None:
        """After any key: close an open popup, or narrow it to the longer word."""
        self._drop_left_popup()
        if self._completion_popup.is_visible() and self._popup_at \
                and self._completion_place()[1] != self._popup_at[1]:
            self._trigger_completion(event)

    def _note_chord(self, event) -> None:
        """Remember shortcut keys: they never start completion.

        Judged on the press, because Control or Alt may be released first.
        """
        key = event.keysym.lower()
        if key.startswith(("control", "alt", "meta")) \
                or event.state & (STATE_CONTROL | _STATE_ALT):
            self._chorded.add(key)
            self._cancel_word_trigger()
        else:
            self._chorded.discard(key)

    def _watch_typed_word(self, event) -> None:
        """Restart the pause after which a typed word opens completion."""
        key = event.keysym
        if key.startswith(("Shift", "Caps", "ISO_Level")):
            return  # typing goes on: a pause already running still counts
        self._cancel_word_trigger()
        if key.lower() in self._chorded:
            return
        typed = (len(key) == 1 and key.isalnum()) or key == "underscore" or (
            bool(event.char) and event.char.isidentifier())
        if typed and self._completion_ctx is None and self.settings \
                and self.settings.get("auto_complete", True) \
                and self.settings.get("complete_while_typing", True):
            self._word_timer = self.after(
                WORD_TRIGGER_MS, self._complete_typed_word, self._cursor_state())

    def _cursor_state(self) -> Tuple[str, str]:
        return self.text.index("insert"), self.text.get("insert linestart", "insert")

    def _cancel_word_trigger(self) -> None:
        if self._word_timer is not None:
            try:
                self.after_cancel(self._word_timer)
            except tk.TclError:
                pass
            self._word_timer = None

    def _complete_typed_word(self, typed_at: Tuple[str, str]) -> None:
        self._word_timer = None
        if self._completion_popup.is_visible() or self._completion_ctx is not None:
            return
        if self._cursor_state() != typed_at:
            return
        word = re.search(r"\w*$", typed_at[1]).group()
        if len(word) < WORD_TRIGGER_LENGTH or word[0].isdigit():
            return
        if {"comment", "string"} & set(self.text.tag_names("insert-1c")):
            return
        self._trigger_completion(None, unasked=True)

    def _on_key_press(self, event) -> str:
        """Handle key press."""
        # Handle completion popup navigation - must intercept BEFORE default handling
        if self._completion_popup.is_visible():
            if event.keysym in ('Up', 'Down'):
                self._popup_unasked = False  # a row is being chosen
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
                self._dismiss_popups()
                return "break"

        # Hide popups and cancel snippet on Escape
        if event.keysym in ('Escape',):
            self._dismiss_popups()  # also drops a lookup still running
            self._cancel_snippet()

        return None

    def _on_return(self, event) -> Optional[str]:
        """Handle return key for auto-indent."""
        if yields_to_app(self.text, event):
            return None
        self._drop_left_popup()
        if self._completion_popup.is_visible() and not self._popup_unasked:
            self._completion_popup.select_current()
            return "break"
        self._dismiss_popups()

        with self._undo_group():
            self._delete_selection()
            self._insert_newline_with_indent()
        return "break"

    def _insert_newline_with_indent(self) -> None:
        line_start = self.text.index("insert linestart")
        current_line = self.text.get(line_start, "insert")

        auto_indent = self.settings.get("auto_indent", True) if self.settings else True
        if not auto_indent:
            indent = ""
        elif "string" in self.text.tag_names(line_start):
            # Inside a multi-line string: keep the indent, no block logic
            indent = current_line[:len(current_line) - len(current_line.lstrip(' \t'))]
        else:
            use_tabs = self.settings.get("use_tabs", False) if self.settings else False
            indent = next_line_indent(current_line, use_tabs, self._tab_width())

        self.text.insert("insert", "\n" + indent)
        self.text.see("insert")

    def _on_tab(self, event) -> Optional[str]:
        """Handle tab key."""
        if yields_to_app(self.text, event):
            return None
        if event is not None and event.state & 0x4:
            return None  # Ctrl+Tab belongs to the tab switcher
        self._drop_left_popup()
        if self._completion_popup.is_visible():
            # A snippet trigger such as "def" still expands under an unasked popup
            if self._popup_unasked and self._try_expand_snippet():
                self._dismiss_popups()
                return "break"
            self._completion_popup.select_current()
            return "break"

        # If we're in snippet mode, move to next tab stop
        if self._snippet_tab_stops:
            if self._cursor_in_snippet():
                self._next_tab_stop()
                return "break"
            self._cancel_snippet()  # cursor left the snippet: Tab is a normal Tab

        # Check if there's a selection (but not from snippet)
        if self.text.tag_ranges("sel"):
            self._indent_selection()
            return "break"

        # Try to expand snippet
        if self._try_expand_snippet():
            return "break"

        # Insert tab/spaces
        tab_width = self._tab_width()
        use_tabs = self.settings.get("use_tabs", False) if self.settings else False

        if use_tabs:
            self.text.insert("insert", "\t")
        else:
            self.text.insert("insert", " " * tab_width)

        return "break"

    def _on_dedent_key(self, event) -> Optional[str]:
        if yields_to_app(self.text, event, base=STATE_SHIFT):
            return None
        if event.state & 0x4:
            return None  # Ctrl+Shift+Tab belongs to the tab switcher
        self.dedent_selection()
        return "break"

    def _on_toggle_comment_key(self, event) -> str:
        self.toggle_comment()
        return "break"

    def set_comment_keys(self, sequences: List[str]) -> None:
        """Bind the Tk ``sequences`` to Toggle comment, replacing the previous ones.

        A pattern that already had an editor binding (the Ctrl+K and Ctrl+D
        swallow handlers, Ctrl+Space) gets it back when Toggle comment leaves.
        """
        for seq in self._comment_sequences:
            self.text.bind(seq, self._displaced.pop(seq, ""))
        for seq in sequences:
            self._displaced.setdefault(seq, self.text.bind(seq))
            self.text.bind(seq, yielding_handler(self.text, seq, self._on_toggle_comment_key))
        self._comment_sequences = list(sequences)

    def _swallow_unless_app_key(self, seq: str):
        """A handler that stops key ``seq`` unless an app shortcut owns it."""
        def handler(event):
            if self.text.bind_class(APP_SHORTCUT_TAG, seq):
                return None
            return None if yields_to_app(self.text, event, STATE_CONTROL) else "break"
        return handler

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
        for i in range(len(line_text) - 1, -1, -1):
            char = line_text[i]
            if char.isalnum() or char == '_':
                word = char + word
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

        # Delete the trigger word (relative to the cursor: columns computed
        # from Python strings can disagree with Tk's for wide characters)
        word_start = self.text.index(f"insert-{len(word)}c")

        with self._undo_group():
            self.text.delete(word_start, "insert")

            # Insert the expanded text
            self.text.insert(word_start, expanded.text)

        # Handle tab stops
        self._clear_snippet_marks()
        if expanded.tab_stops:
            self._begin_snippet(word_start, expanded)
            self._select_tab_stop(0)
        else:
            # Move cursor to final position
            final_pos = f"{word_start}+{expanded.final_position}c"
            self.text.mark_set("insert", final_pos)

        return True

    def _clear_snippet_marks(self) -> None:
        for name in self._snippet_marks:
            try:
                self.text.mark_unset(name)
            except tk.TclError:
                pass
        self._snippet_marks = []

    def _begin_snippet(self, start_index: str, expanded) -> None:
        """Track tab stops with marks so edits inside placeholders don't shift later stops."""
        text = self.text
        base = text.index(start_index)
        groups: Dict[int, List[int]] = {}
        order: List[int] = []
        stops = expanded.tab_stops
        for n, stop in enumerate(stops):
            text.mark_set(f"snip_s{n}", f"{base}+{stop.start}c")
            text.mark_set(f"snip_e{n}", f"{base}+{stop.end}c")
            text.mark_gravity(f"snip_s{n}", "left")
            text.mark_gravity(f"snip_e{n}", "right")
            self._snippet_marks += [f"snip_s{n}", f"snip_e{n}"]
            if stop.index not in groups:
                groups[stop.index] = []
                order.append(stop.index)
            groups[stop.index].append(n)
        text.mark_set("snip_begin", base)
        text.mark_set("snip_end", f"{base}+{len(expanded.text)}c")
        text.mark_gravity("snip_begin", "left")
        text.mark_gravity("snip_end", "right")
        self._snippet_marks += ["snip_begin", "snip_end"]
        # One navigable stop per index; later same-index stops are mirrors.
        self._snippet_tab_stops = [groups[i] for i in order]
        self._snippet_tab_index = 0

    def _cursor_in_snippet(self) -> bool:
        try:
            return (self.text.compare("insert", ">=", "snip_begin")
                    and self.text.compare("insert", "<=", "snip_end"))
        except tk.TclError:
            return False

    def _mirror_stop(self, group: List[int]) -> None:
        """Copy the text of the group's first stop into its mirrors."""
        if len(group) < 2:
            return
        text = self.text
        value = text.get(f"snip_s{group[0]}", f"snip_e{group[0]}")
        with self._undo_group():
            for n in group[1:]:
                if text.get(f"snip_s{n}", f"snip_e{n}") == value:
                    continue
                text.delete(f"snip_s{n}", f"snip_e{n}")
                text.insert(f"snip_s{n}", value)

    def _select_tab_stop(self, index: int) -> None:
        """Select the tab stop at the given index."""
        if not self._snippet_tab_stops or index >= len(self._snippet_tab_stops):
            # Done with all tab stops, exit snippet mode
            self._cancel_snippet()
            return

        self._snippet_tab_index = index
        n = self._snippet_tab_stops[index][0]
        start_pos = f"snip_s{n}"
        end_pos = f"snip_e{n}"

        # Clear any existing selection
        self.text.tag_remove("sel", "1.0", "end")

        if self.text.compare(start_pos, "<", end_pos):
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

        # Propagate what was typed into the current stop to its mirrors
        self._mirror_stop(self._snippet_tab_stops[self._snippet_tab_index])

        next_index = self._snippet_tab_index + 1
        if next_index >= len(self._snippet_tab_stops):
            # Done with snippet: leave the cursor at the last stop
            self._cancel_snippet()
        else:
            self._select_tab_stop(next_index)

    def _cancel_snippet(self) -> None:
        """Cancel the current snippet editing session."""
        self._snippet_tab_stops = []
        self._snippet_tab_index = 0
        self._clear_snippet_marks()

    def _on_backspace(self, event) -> Optional[str]:
        """Handle backspace for smart dedent."""
        if yields_to_app(self.text, event):
            return None
        if self.text.tag_ranges("sel"):
            return None  # default handling deletes the selection
        try:
            before = self.text.get("insert linestart", "insert")
            if before and before.isspace():
                if '\t' in before:
                    delete_count = 1  # tab indentation: one tab per press
                else:
                    tab_width = self._tab_width()
                    indent = len(before)
                    # Delete to previous tab stop
                    delete_count = min(indent % tab_width or tab_width, indent)
                self.text.delete(f"insert-{delete_count}c", "insert")
                return "break"
        except tk.TclError:
            pass

        return None  # Let default handling occur

    def _on_cursor_change(self, event=None) -> None:
        """Handle cursor position change."""
        # Update current line highlight
        self._highlighter.highlight_current_line()

        self.line_numbers.set_cursor_line(
            int(self.text.index("insert").split(".")[0]))
        self.diagnostics.cursor_moved()
        self._calltips.cursor_moved()

        # Update bracket matching
        self._highlighter.match_brackets()

        # Notify callback
        if self._on_cursor_move:
            line, col = self.get_cursor_position()
            self._on_cursor_move(line, col)

    def _on_bracket(self, event) -> None:
        """Handle bracket input for matching."""
        self._after_idle_once("brackets", self._highlighter.match_brackets)

    def _on_mousewheel(self, event) -> None:
        """Handle mousewheel scrolling."""
        self._after_idle_once("linenos", self.line_numbers.redraw)

    def _on_period(self, event) -> None:
        """Trigger completion after period."""
        # Period is already inserted (KeyRelease), trigger completion immediately
        self._trigger_completion(None)

    def _on_ctrl_space(self, event) -> Optional[str]:
        """Explicit completion request: works even with auto-complete off."""
        if yields_to_app(self.text, event, base=STATE_CONTROL):
            return None
        return self._trigger_completion(event, explicit=True)

    def _on_text_click(self, event) -> None:
        self._dismiss_popups()

    def _on_text_focus_out(self, event) -> None:
        # Wait for focus to settle: a click inside the popup must not close it
        self.after_idle(self._close_popups_if_unfocused)

    def _close_popups_if_unfocused(self) -> None:
        try:
            if self.text.focus_get() is not self.text:
                self._dismiss_popups()
        except (tk.TclError, KeyError):
            pass  # widget gone, or focus is in a popdown with no Python name

    def _dismiss_popups(self) -> None:
        self._cancel_word_trigger()
        self._completion_req += 1  # drop any request still in flight
        self._completion_ctx = None
        self._completion_popup.hide()
        self._calltips.dismiss()

    def _trigger_completion(self, event, explicit: bool = False,
                            unasked: bool = False) -> str:
        """Trigger code completion (auto triggers honour the auto_complete preference)."""
        auto_on = self.settings.get("auto_complete", True) if self.settings else False
        if not (explicit or auto_on or self._completion_popup.is_visible()):
            return ""
        if self.plain_reason:
            return ""
        if not self._completer.has_jedi:
            self.text.event_generate(JEDI_MISSING_EVENT)

        if explicit or not self._completion_popup.is_visible():
            self._popup_unasked = unasked  # a refresh keeps what it was
        pos = self.text.index("insert")
        line, col = map(int, pos.split('.'))  # line is 1-based, col is 0-based (what Jedi needs)
        prefix = self.text.get("insert linestart", "insert")
        self._popup_at = self._completion_place()
        if not Completer.line_has_context(prefix):
            # Cheap per-line check: no document copy for the common no-op case
            self._completion_req += 1  # invalidate anything in flight
            self._completion_ctx = None
            self._completion_popup.hide()
        else:
            source = self.text.get("1.0", "end-1c")
            self._completion_req += 1
            self._completion_ctx = (self._completion_req, pos, prefix)
            self._completer.submit(self._completion_req, source, line, col, self._filepath)
            self._schedule_completion_poll()

        return "break" if event and event.keysym == 'space' else ""

    def _schedule_completion_poll(self) -> None:
        if self._completion_poll is None:
            self._completion_poll = self.after(15, self._poll_completions)

    def _poll_completions(self) -> None:
        """Tk-thread side of the worker queue: show the newest, drop stale."""
        self._completion_poll = None
        ctx = self._completion_ctx
        latest = None
        for req_id, completions in self._completer.poll_results():
            if ctx is not None and req_id == ctx[0]:
                latest = completions
        if ctx is None:
            return
        if latest is None:
            self._schedule_completion_poll()  # newest request still running
            return
        self._completion_ctx = None
        word = word_typed_since(ctx[1], ctx[2], self.text.index("insert"),
                                self.text.get("insert linestart", "insert"))
        if word is None:
            return  # cursor or text moved elsewhere since the request: stale
        if word:  # typed on while the lookup ran: narrow its answer
            latest = [c for c in latest if c.name.lower().startswith(word.lower())]
        typed = re.search(r"\w*$", self.text.get("insert linestart", "insert")).group()
        if self._popup_unasked and [c.name for c in latest] == [typed]:
            latest = []  # the word is complete: nothing to offer
        if not latest:
            self._completion_popup.hide()
            return
        bbox = self.text.bbox("insert")
        if bbox:
            x = self.text.winfo_rootx() + bbox[0]
            y = self.text.winfo_rooty() + bbox[1] + bbox[3]
            self._completion_popup.show(latest, x, y)

    def _request_details(self, rows) -> None:
        self._completer.submit_details(rows)
        if self._details_poll is None:
            self._details_poll = self.after(30, self._poll_details)

    def _poll_details(self) -> None:
        """Tk-thread side of the lazy signature and docstring lookups."""
        self._details_poll = None
        arrived = self._completer.poll_details()
        for completion, signature, docstring in arrived:
            completion.signature, completion.docstring = signature, docstring
            completion.resolve = None
        popup = self._completion_popup
        if not popup.is_visible():
            return
        if arrived:
            popup.refresh_details()
        if popup.awaiting_details():
            self._details_poll = self.after(30, self._poll_details)

    def _on_completion_select(self, completion: Completion) -> None:
        """Handle completion selection."""
        # Find the partial word to replace (measured before the cursor so Tk
        # and Python column arithmetic can't disagree on wide characters)
        line_text = self.text.get("insert linestart", "insert")
        prefix_len = 0
        for char in reversed(line_text):
            if not (char.isalnum() or char == '_'):
                break
            prefix_len += 1

        with self._undo_group():
            word_start_pos = self.text.index(f"insert-{prefix_len}c")
            self.text.delete(word_start_pos, "insert")
            self.text.insert(word_start_pos, completion.name)

    def _selected_line_range(self) -> Optional[tuple]:
        """First and last line touched by the selection (a selection ending at
        column 0 does not include that last line)."""
        if not self.text.tag_ranges("sel"):
            return None
        first = int(self.text.index("sel.first").split('.')[0])
        last_line, last_col = map(int, self.text.index("sel.last").split('.'))
        if last_col == 0 and last_line > first:
            last_line -= 1
        return first, last_line

    def _indent_selection(self) -> None:
        """Indent selected lines."""
        rng = self._selected_line_range()
        if rng is None:
            return
        start_line, end_line = rng
        use_tabs = self.settings.get("use_tabs", False) if self.settings else False
        indent = '\t' if use_tabs else ' ' * self._tab_width()

        with self._undo_group():
            for line_num in range(start_line, end_line + 1):
                self.text.insert(f"{line_num}.0", indent)

        # Restore selection
        self.text.tag_remove("sel", "1.0", "end")
        self.text.tag_add("sel", f"{start_line}.0", f"{end_line}.end")

    def _affected_lines(self) -> tuple:
        """Lines a line command acts on: the selection, else the cursor line."""
        rng = self._selected_line_range()
        if rng is not None:
            return rng
        line = int(self.text.index("insert").split('.')[0])
        return line, line

    def dedent_selection(self) -> None:
        """Dedent the selected lines, or the cursor line with no selection."""
        start_line, end_line = self._affected_lines()
        tab_width = self._tab_width()

        with self._undo_group():
            for line_num in range(start_line, end_line + 1):
                line = self.text.get(f"{line_num}.0", f"{line_num}.end")
                if line.startswith('\t'):
                    remove = 1
                else:
                    spaces = len(line) - len(line.lstrip(' '))
                    remove = min(spaces, tab_width)
                if remove:
                    self.text.delete(f"{line_num}.0", f"{line_num}.{remove}")

    def toggle_comment(self) -> None:
        """Comment the selected lines, or uncomment them if all are commented."""
        start_line, end_line = self._affected_lines()
        had_selection = bool(self.text.tag_ranges("sel"))
        lines = {n: self.text.get(f"{n}.0", f"{n}.end")
                 for n in range(start_line, end_line + 1)}
        code = {n: t for n, t in lines.items() if t.strip()}
        if not code:
            return
        uncomment = all(t.lstrip().startswith('#') for t in code.values())
        column = min(len(t) - len(t.lstrip()) for t in code.values())

        with self._undo_group():
            for n, text in code.items():
                if uncomment:
                    indent = len(text) - len(text.lstrip())
                    drop = 2 if text[indent:indent + 2] == "# " else 1
                    self.text.delete(f"{n}.{indent}", f"{n}.{indent + drop}")
                else:
                    self.text.insert(f"{n}.{column}", "# ")

        if had_selection:
            self.text.tag_remove("sel", "1.0", "end")
            self.text.tag_add("sel", f"{start_line}.0", f"{end_line}.end")

    def strip_trailing_whitespace(self) -> None:
        """Remove trailing spaces and tabs from every line as one undo step.

        Only the trailing characters are deleted, so line numbers and the
        cursor's line do not change.
        """
        old = self.text.get("1.0", "end-1c").split("\n")
        self._rewrite_lines(1, old, strip_trailing_whitespace(old))

    def _rewrite_lines(self, first: int, old: List[str], new: List[str]) -> None:
        """Replace lines ``first``.. (1-based) ``old`` by ``new`` (same count).

        One delete and one insert cover the span from the first to the last
        changed line, so the cost does not grow with a Tk call per line. The
        cursor keeps its line and column (clamped) and the selection stays.
        """
        top, bottom = 0, len(old)
        while top < bottom and old[top] == new[top]:
            top += 1
        while bottom > top and old[bottom - 1] == new[bottom - 1]:
            bottom -= 1
        if top == bottom:
            return
        cursor_line, cursor_col = map(int, self.text.index("insert").split('.'))
        sel = self.text.tag_ranges("sel")
        sel_span = (str(sel[0]), str(sel[-1])) if sel else None
        start, end = first + top, first + bottom - 1
        with self._undo_group():
            self.text.delete(f"{start}.0", f"{end}.end")
            self.text.insert(f"{start}.0", "\n".join(new[top:bottom]))
        length = len(self.text.get(f"{cursor_line}.0", f"{cursor_line}.end"))
        self.text.mark_set("insert", f"{cursor_line}.{min(cursor_col, length)}")
        if sel_span:
            self.text.tag_remove("sel", "1.0", "end")
            self.text.tag_add("sel", *sel_span)

    def transform_lines(self, transform: Callable[[List[str]], List[str]]) -> None:
        """Rewrite the selected lines, or the cursor line, through a line transform.

        Only lines whose text changes are edited. The cursor keeps its line and
        column (clamped to the line length), and the selection is restored.
        """
        start, end = self._affected_lines()
        had_selection = bool(self.text.tag_ranges("sel"))
        old = self.text.get(f"{start}.0", f"{end}.end").split("\n")
        self._rewrite_lines(start, old, transform(old))
        if had_selection:
            self.text.tag_remove("sel", "1.0", "end")
            self.text.tag_add("sel", f"{start}.0", f"{end}.end")

    def tabify_region(self) -> None:
        """Turn leading spaces into tabs, using the tab width setting."""
        width = self._tab_width()
        self.transform_lines(lambda lines: tabify_lines(lines, width))

    def untabify_region(self) -> None:
        """Expand tabs to spaces, using the tab width setting."""
        width = self._tab_width()
        self.transform_lines(lambda lines: untabify_lines(lines, width))

    def comment_region(self) -> None:
        """Comment out the selected lines, or the cursor line, with '# '."""
        self.transform_lines(comment_lines)

    def uncomment_region(self) -> None:
        """Remove one comment marker from the selected lines, or the cursor line."""
        self.transform_lines(uncomment_lines)

    def format_paragraph(self) -> None:
        """Reflow the selected lines, or the paragraph at the cursor, to FORMAT_WIDTH.

        The paragraph is one undo step. The cursor moves to its first line when
        the text changes, as in IDLE.
        """
        with self._busy_if_large():
            self._format_paragraph()

    # Text commands on more lines than this show a busy cursor.
    BUSY_LINES = 20_000

    @contextmanager
    def _busy_if_large(self):
        """Show the watch cursor while a slow command runs on a long text."""
        if int(self.text.index("end-1c").split('.')[0]) <= self.BUSY_LINES:
            yield
            return
        cursor = str(self.text.cget("cursor"))
        self.text.configure(cursor="watch")
        self.text.update_idletasks()  # show it before the Tk thread is busy
        try:
            yield
        finally:
            self.text.configure(cursor=cursor)

    def _format_paragraph(self) -> None:
        lines = self.text.get("1.0", "end-1c").split("\n")
        if self.text.tag_ranges("sel"):
            first, last = self._selected_line_range()
            start, end = first - 1, last
        else:
            span = paragraph_span(lines, int(self.text.index("insert").split('.')[0]) - 1)
            if span is None:
                return
            start, end = span
        old = lines[start:end]
        new = format_block(old, FORMAT_WIDTH)
        if new == old:
            return
        with self._undo_group():
            self.text.delete(f"{start + 1}.0", f"{end}.end")
            self.text.insert(f"{start + 1}.0", "\n".join(new))
        self.text.tag_remove("sel", "1.0", "end")
        self.text.mark_set("insert", f"{start + 1}.0")

    # Public API

    def set_theme(self, theme: Theme) -> None:
        """Set the editor theme."""
        self._theme = theme
        self._apply_theme()

    def get_text(self) -> str:
        """Get all text content."""
        return self.text.get("1.0", "end-1c")

    def set_text(self, content: str, keep_cursor: bool = False) -> None:
        """Set text content; the cursor goes to the top unless keep_cursor."""
        self._cancel_snippet()
        self._edit_churn = 0
        self._set_plain_mode(plain_mode_reason(content))
        self._highlighter.invalidate_from(1)  # the insert proxy is bypassed below
        self._suppress_lines_hook = True
        # The insert mark has right gravity: inserting at "1.0" would drag it
        # to the end of the new text, so it is repositioned explicitly.
        old = self.text.index("insert") if keep_cursor else "1.0"
        old_line, old_col = map(int, old.split("."))
        try:
            self.text.delete("1.0", "end")
            self.text.insert("1.0", content)
        finally:
            self._suppress_lines_hook = False
        self.text.mark_set("insert", f"{old_line}.{old_col}")
        self.text.mark_set("insert", self.text.index("insert"))  # clamp
        self.text.edit_reset()  # Clear undo history
        self.text.edit_modified(False)
        self._saved_text = self.get_text()
        was_modified = self._modified
        self._modified = False
        if was_modified and self._on_modified:
            self._on_modified(False)

        # Highlight
        self._highlighter.highlight_all()
        self.line_numbers.redraw()
        self.diagnostics.reset()

    def _set_plain_mode(self, reason: Optional[str]) -> None:
        """Switch the size-dependent features off (reason) or back on (None)."""
        self.plain_reason = reason
        self._highlighter.window_only = bool(reason)
        self.code_context.set_enabled(self._code_context_wanted and not reason)
        if reason:
            self.minimap.grid_remove()
            self._minimap_visible = False
        else:
            self.show_minimap(self._minimap_wanted)

    @property
    def edit_version(self) -> int:
        """Counter that changes whenever the text is edited or replaced."""
        return self.diagnostics.version

    def get_cursor_position(self) -> tuple:
        """Get cursor position as (line, column)."""
        pos = self.text.index("insert")
        line, col = map(int, pos.split('.'))
        return line, col + 1  # 1-based column

    def set_cursor_position(self, line: int, column: int) -> None:
        """Set cursor position."""
        self.text.mark_set("insert", f"{max(1, line)}.{max(0, column - 1)}")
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
        changed = value != self._filepath
        self._filepath = value
        if changed and hasattr(self, "diagnostics"):
            self.diagnostics.reset()

    @property
    def modified(self) -> bool:
        """Check if content is modified."""
        return self._modified

    @modified.setter
    def modified(self, value: bool) -> None:
        """Set modified state."""
        self._modified = value
        self.text.edit_modified(False)  # per-edit events need Tk's flag cleared
        if not value:
            self._saved_text = self.get_text()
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

    def set_breakpoint_menu_callback(self, callback: Callable[[int, int, int], None]) -> None:
        """Set callback(line, x_root, y_root) for right-clicks on the gutter."""
        self.line_numbers.set_breakpoint_menu_callback(callback)

    def set_breakpoints(self, lines: Set[int], conditional: Set[int] = frozenset(),
                        disabled: Set[int] = frozenset()) -> None:
        """Set which lines have breakpoints (see LineNumbers.set_breakpoints)."""
        self.line_numbers.set_breakpoints(lines, conditional, disabled)

    def set_current_debug_line(self, line: Optional[int]) -> None:
        """Mark the paused line: gutter arrow plus a tinted whole-line background."""
        self.line_numbers.set_current_line(line)
        self.text.tag_remove("debug_line", "1.0", "end")
        if line is not None:
            self.text.tag_add("debug_line", f"{line}.0", f"{line + 1}.0")
            # Above the cursor-line tint, below selection and find tags
            self.text.tag_raise("debug_line", "current_line")

    def goto_line(self, line: int) -> None:
        """Go to a specific line."""
        self.text.mark_set("insert", f"{line}.0")
        self.text.see("insert")
        self._on_cursor_change()

    def find_match(self, pattern: str, case_sensitive: bool = False,
                   regex: bool = False, start: str = "1.0",
                   stop: Optional[str] = None) -> Optional[Tuple[str, str]]:
        """Find the next non-empty match; returns (start_index, end_index).

        Regex mode uses Python ``re`` (same engine as replace) and raises
        re.error on an invalid pattern. Literal mode uses Tk search; an
        invalid literal search yields None.
        """
        if not pattern:
            return None
        if regex:
            return self._regex_find(pattern, case_sensitive, start, stop)
        count = tk.IntVar(self.text)
        search_args = {"forwards": True, "count": count}
        if not case_sensitive:
            search_args["nocase"] = True
        try:
            while True:
                pos = self.text.search(pattern, start, stop or "end", **search_args)
                if not pos:
                    return None
                length = count.get()
                if length > 0:
                    return pos, f"{pos}+{length}c"
                nxt = self.text.index(f"{pos}+1c")  # skip empty regex match
                if nxt == self.text.index(pos):
                    return None
                start = nxt
        except tk.TclError:
            return None

    FIND_HIGHLIGHT_LIMIT = 5000

    def highlight_matches(self, pattern: str, case_sensitive: bool = False,
                          regex: bool = False) -> Tuple[int, int]:
        """Tint every match of ``pattern``; returns (current 1-based index or 0, total).

        Uses the same Python-re engine as regex find/replace (literals are
        escaped). The match equal to the current selection is drawn stronger.
        Only the first FIND_HIGHLIGHT_LIMIT matches are tagged; the total is
        still exact. Raises re.error on an invalid pattern (highlights cleared).
        """
        self.clear_find_highlights()
        if not pattern:
            return 0, 0
        spans = self._regex_spans(pattern if regex else re.escape(pattern), case_sensitive)
        if not spans:
            return 0, 0
        text = self.text.get("1.0", "end-1c")
        starts = [0]
        for i, ch in enumerate(text):
            if ch == "\n":
                starts.append(i + 1)

        def index(off: int) -> str:
            line = bisect.bisect_right(starts, off) - 1
            return f"{line + 1}.{off - starts[line]}"

        shown = spans[:self.FIND_HIGHLIGHT_LIMIT]
        args = [index(o) for s, e, _ in shown for o in (s, e)]
        self.text.tag_add("find_match", *args)
        current = 0
        sel = self.text.tag_ranges("sel")
        if sel:
            lo = len(self.text.get("1.0", sel[0]))
            hi = len(self.text.get("1.0", sel[1]))
            for n, (s, e, _) in enumerate(spans, 1):
                if (s, e) == (lo, hi):
                    current = n
                    if n <= len(shown):
                        self.text.tag_add("find_current", index(s), index(e))
                    break
        return current, len(spans)

    def clear_find_highlights(self) -> None:
        """Remove all find highlights."""
        self.text.tag_remove("find_match", "1.0", "end")
        self.text.tag_remove("find_current", "1.0", "end")

    def find_text(self, pattern: str, case_sensitive: bool = False,
                  regex: bool = False, start: str = "1.0") -> Optional[str]:
        """Find text in the editor.

        Returns the index of the match or None.
        """
        match = self.find_match(pattern, case_sensitive, regex, start)
        return match[0] if match else None

    def replace_text(self, old: str, new: str, all_occurrences: bool = False,
                     case_sensitive: bool = False, regex: bool = False) -> int:
        """Replace text. Returns count of replacements.

        In regex mode ``new`` is a Python ``re`` template (``\\1``,
        ``\\g<name>``); an invalid pattern or template raises re.error
        and leaves the text unchanged.
        """
        if regex:
            spans = self._regex_spans(old, case_sensitive)
            if not all_occurrences:
                spans = spans[:1]
            return len(self._apply_regex_replacements(spans, new))
        with self._undo_group():
            return self._replace_loop(old, new, all_occurrences,
                                      case_sensitive, regex)

    def replace_next(self, old: str, new: str, case_sensitive: bool = False,
                     regex: bool = False) -> int:
        """Replace the selection if it is a match, else the next match after
        the cursor (wrapping to the top). Returns 0 or 1."""
        if regex:
            return self._replace_next_regex(old, new, case_sensitive)
        match = None
        sel = self.text.tag_ranges("sel")
        if sel:
            first, last = str(sel[0]), str(sel[1])
            found = self.find_match(old, case_sensitive, regex, first, last)
            if found and self.text.compare(found[0], "==", first) \
                    and self.text.compare(found[1], "==", last):
                match = found
        if match is None:
            match = (self.find_match(old, case_sensitive, regex, "insert")
                     or self.find_match(old, case_sensitive, regex, "1.0"))
        if match is None:
            return 0
        pos, end = match
        with self._undo_group():
            self.text.delete(pos, end)
            self.text.insert(pos, new)
        self.text.tag_remove("sel", "1.0", "end")
        self.text.mark_set("insert", f"{pos}+{len(new)}c")
        self.text.see("insert")
        return 1

    def _regex_spans(self, pattern: str,
                     case_sensitive: bool) -> List[Tuple[int, int, "re.Match[str]"]]:
        """Non-empty Python-re matches as (start, end, match) character offsets.

        Empty matches are skipped to mirror find_match. Raises re.error on an
        invalid pattern.
        """
        text = self.text.get("1.0", "end-1c")
        flags = 0 if case_sensitive else re.IGNORECASE
        return [(m.start(), m.end(), m)
                for m in re.finditer(pattern, text, flags)
                if m.end() > m.start()]

    def _regex_find(self, pattern: str, case_sensitive: bool, start: str,
                    stop: Optional[str]) -> Optional[Tuple[str, str]]:
        """First regex match starting at/after ``start`` and ending by ``stop``."""
        lo = len(self.text.get("1.0", start))
        hi = len(self.text.get("1.0", stop)) if stop else None
        for s, e, _ in self._regex_spans(pattern, case_sensitive):
            if s < lo or (hi is not None and e > hi):
                continue
            return f"1.0+{s}c", f"1.0+{e}c"
        return None

    def _apply_regex_replacements(self, spans, new: str) -> List[str]:
        """Replace each span with its expanded template, in one undo group.

        Every expansion is computed before the first edit, so a bad template
        changes nothing. Edits run back to front so earlier offsets stay valid.
        """
        replacements = [m.expand(new) for _, _, m in spans]
        with self._undo_group():
            for (start, end, _), repl in reversed(list(zip(spans, replacements, strict=True))):
                first, last = f"1.0+{start}c", f"1.0+{end}c"
                self.text.delete(first, last)
                self.text.insert(first, repl)
        return replacements

    def _replace_next_regex(self, old: str, new: str, case_sensitive: bool) -> int:
        spans = self._regex_spans(old, case_sensitive)
        if not spans:
            return 0
        pick = None
        sel = self.text.tag_ranges("sel")
        if sel:
            sel_start = len(self.text.get("1.0", str(sel[0])))
            sel_end = len(self.text.get("1.0", str(sel[1])))
            pick = next((sp for sp in spans
                         if (sp[0], sp[1]) == (sel_start, sel_end)), None)
        if pick is None:
            cursor = len(self.text.get("1.0", "insert"))
            pick = next((sp for sp in spans if sp[0] >= cursor), spans[0])
        (repl,) = self._apply_regex_replacements([pick], new)
        self.text.tag_remove("sel", "1.0", "end")
        self.text.mark_set("insert", f"1.0+{pick[0] + len(repl)}c")
        self.text.see("insert")
        return 1

    def _replace_loop(self, old: str, new: str, all_occurrences: bool,
                      case_sensitive: bool = False, regex: bool = False) -> int:
        count = 0
        start = "1.0"
        while True:
            match = self.find_match(old, case_sensitive, regex, start)
            if not match:
                break
            pos, end_pos = match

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
        self._on_undo_redo()

    def redo(self) -> None:
        """Redo last undone change."""
        try:
            self.text.edit_redo()
        except tk.TclError:
            pass  # Nothing to redo
        self._on_undo_redo()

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

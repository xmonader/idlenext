"""Minimap widget for code overview."""

import tkinter as tk
from typing import Optional, Callable

from idlenext.ui import design
from idlenext.services.syntax.themes import Theme


def _mix(fg: str, bg: str, t: float) -> str:
    """Blend two ``#rrggbb`` colours: ``t`` of fg over bg."""
    def parts(c: str):
        c = c.lstrip("#")
        return [int(c[i:i + 2], 16) for i in (0, 2, 4)]
    try:
        mixed = [round(f * t + b * (1 - t)) for f, b in zip(parts(fg), parts(bg), strict=True)]
    except ValueError:
        return fg
    return "#%02x%02x%02x" % tuple(mixed)


class Minimap(tk.Canvas):
    """A minimap showing a zoomed-out view of the code."""

    def __init__(self, parent, text_widget: tk.Text, **kwargs):
        """Initialize the minimap.

        Args:
            parent: Parent widget
            text_widget: The text widget to mirror
        """
        # Default configuration
        kwargs.setdefault("width", 88)
        kwargs.setdefault("highlightthickness", 0)
        kwargs.setdefault("borderwidth", 0)
        kwargs.setdefault("bg", "#f5f5f5")
        kwargs.setdefault("cursor", "hand2")

        super().__init__(parent, **kwargs)

        self.text_widget = text_widget
        self._scale = 0.15  # How much to shrink the text
        self._char_height = 2  # Height of each line in pixels
        self._char_width = 1  # Width of each character in pixels
        self._visible_region_color = "#d0d0d0"
        self._text_color = "#666666"
        self._keyword_color = "#0000aa"
        self._string_color = "#008800"
        self._comment_color = "#888888"
        self._edge_color = "#dddddd"

        self._dragging = False
        self._pending_update: Optional[str] = None
        self._on_scroll: Optional[Callable[[float], None]] = None

        self._bind_events()

    def _bind_events(self) -> None:
        """Bind mouse events."""
        self.bind("<Button-1>", self._on_click)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<MouseWheel>", self._on_mousewheel)
        self.bind("<Button-4>", self._on_mousewheel)
        self.bind("<Button-5>", self._on_mousewheel)
        self.bind("<Configure>", lambda e: self.schedule_update())

    def set_scroll_callback(self, callback: Callable[[float], None]) -> None:
        """Set callback for when user clicks/drags on minimap.

        Args:
            callback: Function that takes a fraction (0.0-1.0) of document position
        """
        self._on_scroll = callback

    def set_colors(self, bg: str, text: str, visible_region: str) -> None:
        """Set minimap colors.

        Args:
            bg: Background color
            text: Text color
            visible_region: Color for the visible region indicator
        """
        self.configure(bg=bg)
        self._text_color = text
        self._visible_region_color = visible_region
        self.update()

    def set_theme(self, theme: Theme) -> None:
        """Derive all minimap colours from the editor theme and tokens."""
        tokens = design.current(self)
        bg = _mix(theme.foreground, theme.background, 0.04)
        self._text_color = _mix(theme.foreground, bg, 0.45)
        self._keyword_color = _mix(theme.keyword, bg, 0.75)
        self._string_color = _mix(theme.string, bg, 0.75)
        self._comment_color = _mix(theme.comment, bg, 0.55)
        self._visible_region_color = _mix(tokens["accent"], bg, 0.20)
        self._edge_color = _mix(theme.foreground, bg, 0.12)
        self.configure(bg=bg)
        self.schedule_update()

    def schedule_update(self, delay: int = 60) -> None:
        """Coalesce redraw requests; one redraw per `delay` ms at most."""
        if self._pending_update is not None:
            return
        self._pending_update = self.after(delay, self._run_scheduled_update)

    def _run_scheduled_update(self) -> None:
        self._pending_update = None
        try:
            self.update()
        except tk.TclError:
            if self.winfo_exists():
                raise

    def destroy(self) -> None:
        if self._pending_update is not None:
            try:
                self.after_cancel(self._pending_update)
            except tk.TclError:
                pass
            self._pending_update = None
        super().destroy()

    # Longest stretch of a line that is read: more than fits in the strip anyway
    MAX_LINE_CHARS = 400

    def _line_text(self, line: int) -> str:
        """The start of a line, cut so a huge line costs no more than a short one."""
        text = self.text_widget.get(f"{line}.0", f"{line}.0+{self.MAX_LINE_CHARS}c")
        return text.split("\n", 1)[0]

    def update(self) -> None:
        """Redraw the minimap now (prefer schedule_update for frequent calls).

        Only as many lines as fit on the canvas are read, so cost is bounded
        by the canvas height, not the document size.
        """
        self.delete("all")

        canvas_width = self.winfo_width()
        canvas_height = self.winfo_height()
        if canvas_width <= 1 or canvas_height <= 1:
            return

        total_lines = int(self.text_widget.index("end-1c").split('.')[0])

        if total_lines * self._char_height <= canvas_height:
            # Whole document fits: one row of `_char_height` px per line.
            line_height = self._char_height
            row_height = line_height
            rows = [(i * line_height, self._line_text(i + 1)) for i in range(total_lines)]
        else:
            # Large document: one 1px row per canvas pixel, each sampling the
            # line it maps to, so the minimap always spans the whole file.
            line_height = canvas_height / total_lines
            rows = []
            for y in range(int(canvas_height)):
                line = min(total_lines, int(y / line_height) + 1)
                rows.append((y, self._line_text(line)))
            row_height = 1

        for y, line in rows:
            if not line.strip():
                continue
            indent = len(line) - len(line.lstrip())
            text_len = len(line.rstrip())

            x_start = indent * self._char_width
            x_end = min(text_len * self._char_width, canvas_width - 5)
            if x_end <= x_start:
                continue

            stripped = line.strip()
            color = self._text_color
            if stripped.startswith("#"):
                color = self._comment_color
            elif stripped.startswith(("def ", "class ", "if ", "for ", "while ",
                                       "try:", "except", "finally:", "with ",
                                       "import ", "from ", "return ", "yield ")):
                color = self._keyword_color
            elif stripped.startswith(("'", '"', "f'", 'f"', "r'", 'r"')):
                color = self._string_color

            self.create_line(
                x_start, y + row_height / 2,
                x_end, y + row_height / 2,
                fill=color,
                width=row_height,
                tags="code"
            )

        # Draw visible region indicator
        self._draw_visible_region(total_lines, line_height)
        self.create_line(0, 0, 0, canvas_height, fill=self._edge_color, tags="edge")

    def _draw_visible_region(self, total_lines: int, line_height: float) -> None:
        """Draw the rectangle showing the visible portion of the document."""
        try:
            # Get visible range from text widget
            first_visible = self.text_widget.index("@0,0")
            last_visible = self.text_widget.index(f"@0,{self.text_widget.winfo_height()}")

            first_line = int(first_visible.split('.')[0])
            last_line = int(last_visible.split('.')[0])

            canvas_width = self.winfo_width()

            if total_lines <= 0:
                return

            # Calculate positions
            y_start = (first_line - 1) * line_height
            y_end = last_line * line_height

            # Ensure minimum height
            if y_end - y_start < 10:
                y_end = y_start + 10

            # Draw the visible region rectangle
            self.create_rectangle(
                0, y_start,
                canvas_width, y_end,
                fill=self._visible_region_color,
                outline="",
                tags="visible_region"
            )

            # Move code above visible region indicator
            self.tag_raise("code")

        except tk.TclError:
            pass

    def _on_click(self, event) -> None:
        """Handle click to scroll to position."""
        self._dragging = True
        self._scroll_to_position(event.y)

    def _on_drag(self, event) -> None:
        """Handle drag to scroll."""
        if self._dragging:
            self._scroll_to_position(event.y)

    def _on_release(self, event) -> None:
        """Handle button release."""
        self._dragging = False

    def _on_mousewheel(self, event) -> None:
        """Handle mousewheel scrolling."""
        # Forward to main text widget
        if event.num == 4 or event.delta > 0:
            self.text_widget.yview_scroll(-3, "units")
        elif event.num == 5 or event.delta < 0:
            self.text_widget.yview_scroll(3, "units")
        self.schedule_update()

    def _scroll_to_position(self, y: int) -> None:
        """Scroll the text widget to the clicked position.

        Args:
            y: Y coordinate of click in minimap
        """
        canvas_height = self.winfo_height()
        if canvas_height <= 0:
            return

        # Calculate fraction
        fraction = max(0, min(1, y / canvas_height))

        if self._on_scroll:
            self._on_scroll(fraction)
        else:
            # Default: scroll text widget
            self.text_widget.yview_moveto(fraction)

        self.schedule_update()

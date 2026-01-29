"""Minimap widget for code overview."""

import tkinter as tk
from tkinter import ttk
from typing import Optional, Callable


class Minimap(tk.Canvas):
    """A minimap showing a zoomed-out view of the code."""

    def __init__(self, parent, text_widget: tk.Text, **kwargs):
        """Initialize the minimap.

        Args:
            parent: Parent widget
            text_widget: The text widget to mirror
        """
        # Default configuration
        kwargs.setdefault("width", 100)
        kwargs.setdefault("highlightthickness", 0)
        kwargs.setdefault("bg", "#f5f5f5")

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

        self._dragging = False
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

    def update(self) -> None:
        """Update the minimap display."""
        self.delete("all")

        # Get text content
        content = self.text_widget.get("1.0", "end-1c")
        lines = content.split("\n")

        if not lines:
            return

        canvas_width = self.winfo_width()
        canvas_height = self.winfo_height()

        if canvas_width <= 1 or canvas_height <= 1:
            return

        # Calculate scaling
        total_lines = len(lines)
        line_height = max(1, min(self._char_height, canvas_height / max(1, total_lines)))

        # Draw each line as a simplified representation
        y = 0
        for i, line in enumerate(lines):
            if y > canvas_height:
                break

            if line.strip():
                # Calculate line width based on content
                indent = len(line) - len(line.lstrip())
                text_len = len(line.rstrip())

                x_start = indent * self._char_width
                x_end = min(text_len * self._char_width, canvas_width - 5)

                if x_end > x_start:
                    # Determine color based on content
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
                        x_start, y + line_height / 2,
                        x_end, y + line_height / 2,
                        fill=color,
                        width=line_height,
                        tags="code"
                    )

            y += line_height

        # Draw visible region indicator
        self._draw_visible_region(total_lines, line_height)

    def _draw_visible_region(self, total_lines: int, line_height: float) -> None:
        """Draw the rectangle showing the visible portion of the document."""
        try:
            # Get visible range from text widget
            first_visible = self.text_widget.index("@0,0")
            last_visible = self.text_widget.index(f"@0,{self.text_widget.winfo_height()}")

            first_line = int(first_visible.split('.')[0])
            last_line = int(last_visible.split('.')[0])

            canvas_height = self.winfo_height()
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
        self.update()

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

        self.update()

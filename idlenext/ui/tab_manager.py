"""Tab management for multiple open files (custom flat tab bar)."""

import tkinter as tk
from tkinter import ttk
from typing import Callable, Dict, List, Optional, Tuple
import os
from pathlib import Path

from idlenext.ui import design
from idlenext.ui.editor import yielding_handler
from idlenext.ui.widgets import Tooltip

MAX_TITLE_CHARS = 24
_TAB_PAD_X = 12
_CLOSE_SLOT = 18          # square hit area of the close / dirty glyph
_TAB_GAP_TEXT_CLOSE = 6
_OVERFLOW_W = 32
_INDICATOR_H = 2
_TIP_DELAY_MS = 600


def truncate_title(title: str, limit: int = MAX_TITLE_CHARS) -> str:
    """Shorten ``title`` to ``limit`` characters with a trailing ellipsis."""
    if len(title) <= limit:
        return title
    return title[:limit - 1].rstrip() + "\u2026"


class _TabBar(tk.Canvas):
    """Canvas that draws the tab strip and reports hits back to its owner."""

    def __init__(self, owner: "TabManager") -> None:
        super().__init__(owner, highlightthickness=0, borderwidth=0, cursor="arrow")
        self._owner = owner
        self._offset = 0
        self._layout: List[tuple] = []     # (tab_id, x0, x1) in content coords
        self._hover: Optional[str] = None
        self._hover_close = False
        self._hover_overflow = False
        self._tip = Tooltip(self, "", delay=_TIP_DELAY_MS)
        self._tip_for: Optional[str] = None
        self._extent = 0
        self.bind("<Configure>", lambda e: self._on_configure())
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonPress-2>", self._on_middle)
        self.bind("<ButtonPress-3>", self._on_right)
        self.bind("<Double-Button-1>", self._on_double)
        self.bind("<MouseWheel>", self._on_wheel)
        self.bind("<Button-4>", lambda e: self._scroll(-60))
        self.bind("<Button-5>", lambda e: self._scroll(60))
        self.bind("<Destroy>", lambda e: self._tip.hide(), add="+")

    # ---- geometry
    def bar_height(self) -> int:
        return design.header_height(self)

    def _measure(self, tab_id: str) -> int:
        label = truncate_title(self._owner._titles[tab_id])
        w = design.font(self, "ui").measure(label)
        return _TAB_PAD_X + w + _TAB_GAP_TEXT_CLOSE + _CLOSE_SLOT + design.SP_2

    def _compute_layout(self) -> None:
        x = 0
        self._layout = []
        for tab_id in self._owner._order:
            w = self._measure(tab_id)
            self._layout.append((tab_id, x, x + w))
            x += w
        self._extent = x

    def _viewport(self) -> int:
        return max(self.winfo_width(), 1)

    def overflowing(self) -> bool:
        return self._extent > self._viewport()

    def _tabs_width(self) -> int:
        return self._viewport() - (_OVERFLOW_W if self.overflowing() else 0)

    def _clamp_offset(self) -> None:
        limit = max(0, self._extent - self._tabs_width())
        self._offset = max(0, min(self._offset, limit))

    def _scroll(self, dx: int) -> None:
        if not self.overflowing():
            return
        self._offset += dx
        self._clamp_offset()
        self.redraw()

    def reveal(self, tab_id: Optional[str]) -> None:
        """Scroll so ``tab_id`` is fully inside the visible strip."""
        self._compute_layout()
        for tid, x0, x1 in self._layout:
            if tid == tab_id:
                width = self._tabs_width()
                if x0 < self._offset:
                    self._offset = x0
                elif x1 > self._offset + width:
                    self._offset = x1 - width
        self._clamp_offset()

    def _on_configure(self) -> None:
        self._compute_layout()
        self.reveal(self._owner._selected)
        self.redraw()

    # ---- hit testing
    def _hit(self, x: int, y: int):
        """Return (tab_id|None, over_close, over_overflow) for a pointer position."""
        if self.overflowing() and x >= self._viewport() - _OVERFLOW_W:
            return None, False, True
        for tab_id, x0, x1 in self._layout:
            if x0 - self._offset <= x < x1 - self._offset:
                cx1 = x1 - self._offset - design.SP_2
                over_close = cx1 - _CLOSE_SLOT <= x < cx1
                return tab_id, over_close, False
        return None, False, False

    def tab_at(self, x: int) -> Optional[str]:
        return self._hit(x, 0)[0]

    # ---- drawing
    def redraw(self) -> None:
        self.delete("all")
        t = design.current(self)
        self.configure(background=t["panel_bg"])
        h = self.winfo_height() if self.winfo_height() > 1 else self.bar_height()
        w = self._viewport()
        ui = design.font(self, "ui")
        sel = self._owner._selected
        sel_span = None
        for tab_id, x0, x1 in self._layout:
            ox0, ox1 = x0 - self._offset, x1 - self._offset
            if ox1 < 0 or ox0 > w:
                continue
            active = tab_id == sel
            hovered = tab_id == self._hover
            if active:
                bg = t["editor_bg"]
                sel_span = (ox0, ox1)
            elif hovered:
                bg = t["hover_bg"]
            else:
                bg = t["panel_bg"]
            self.create_rectangle(ox0, 0, ox1, h, fill=bg, outline=bg)
            if active:
                self.create_rectangle(ox0, 0, ox1, _INDICATOR_H,
                                      fill=t["accent"], outline=t["accent"])
            fg = t["text"] if active else (t["text"] if hovered else t["text_muted"])
            self.create_text(ox0 + _TAB_PAD_X, h // 2 + 1, anchor="w", font=ui, fill=fg,
                             text=truncate_title(self._owner._titles[tab_id]))
            self._draw_close(tab_id, ox1 - design.SP_2, h, t, active, hovered)
        # hairline under the strip, interrupted by the active tab
        line_y = h - 1
        if sel_span is None:
            self.create_line(0, line_y, w, line_y, fill=t["border"])
        else:
            if sel_span[0] > 0:
                self.create_line(0, line_y, sel_span[0], line_y, fill=t["border"])
            if sel_span[1] < w:
                self.create_line(sel_span[1], line_y, w, line_y, fill=t["border"])
        if self.overflowing():
            self._draw_overflow(w, h, t)

    def _draw_close(self, tab_id, right, h, t, active, hovered) -> None:
        modified = self._owner._modified.get(tab_id, False)
        over = hovered and self._hover_close
        if not (active or hovered or modified):
            return
        cx = right - _CLOSE_SLOT // 2
        cy = h // 2 + 1
        if over:
            r = _CLOSE_SLOT // 2
            self.create_oval(cx - r, cy - r, cx + r, cy + r,
                             fill=t["pressed_bg"], outline=t["pressed_bg"])
        if modified and not over:
            r = 4
            self.create_oval(cx - r, cy - r, cx + r, cy + r,
                             fill=t["text_muted"] if not active else t["text"],
                             outline="")
        else:
            self.create_text(cx, cy - 1, text="\u00d7", font=design.font(self, "ui_heading"),
                             fill=t["text"] if over or active else t["text_muted"])

    def _draw_overflow(self, w, h, t) -> None:
        x0 = w - _OVERFLOW_W
        bg = t["hover_bg"] if self._hover_overflow else t["panel_bg"]
        self.create_rectangle(x0, 0, w, h, fill=bg, outline=bg)
        self.create_line(x0, 6, x0, h - 6, fill=t["border"])
        self.create_line(0, h - 1, w, h - 1, fill=t["border"])
        self.create_text(x0 + _OVERFLOW_W // 2, h // 2, text="\u2304",
                         font=design.font(self, "ui_title"), fill=t["text_muted"])

    # ---- events
    def _set_hover(self, tab_id, over_close, over_overflow) -> None:
        changed = (tab_id, over_close, over_overflow) != (
            self._hover, self._hover_close, self._hover_overflow)
        self._hover, self._hover_close, self._hover_overflow = (
            tab_id, over_close, over_overflow)
        if changed:
            self.configure(cursor="hand2" if (tab_id or over_overflow) else "arrow")
            self.redraw()

    def _on_motion(self, event) -> None:
        tab_id, over_close, over_overflow = self._hit(event.x, event.y)
        self._set_hover(tab_id, over_close, over_overflow)
        if tab_id != self._tip_for:
            self._tip_for = tab_id
            self._tip.hide()
            if tab_id is not None:
                tip = self._owner._tooltip_text(tab_id)
                if tip:
                    self._tip.show_at(tip, event.x_root, event.y_root)

    def _on_leave(self, event) -> None:
        self._tip.hide()
        self._tip_for = None
        self._set_hover(None, False, False)

    def _on_press(self, event) -> None:
        self._tip.hide()
        tab_id, over_close, over_overflow = self._hit(event.x, event.y)
        if over_overflow:
            self._owner._show_overflow_menu(self.winfo_rootx() + self._viewport() - _OVERFLOW_W,
                                            self.winfo_rooty() + self.winfo_height())
        elif tab_id is not None and over_close:
            self._owner.remove_tab(tab_id)
        elif tab_id is not None:
            self._owner.select_tab(tab_id)
            self._owner._focus_content(tab_id)

    def _on_middle(self, event) -> None:
        tab_id = self._hit(event.x, event.y)[0]
        if tab_id is not None:
            self._owner.remove_tab(tab_id)

    def _on_right(self, event) -> None:
        tab_id = self._hit(event.x, event.y)[0]
        if tab_id is not None:
            self._owner._post_context_menu(tab_id, event.x_root, event.y_root)

    def _on_double(self, event) -> None:
        tab_id, _, over_overflow = self._hit(event.x, event.y)
        if tab_id is None and not over_overflow:
            self._owner._request_new_tab()

    def _on_wheel(self, event) -> None:
        self._scroll(-60 if event.delta > 0 else 60)


class TabManager(ttk.Frame):
    """Manages multiple editor tabs behind a flat, themed tab bar.

    Editor frames are children of the manager. Only the selected one is
    packed below the bar; when no tab is open the optional empty widget (the
    welcome screen) is shown instead.
    """

    def __init__(self, parent, on_tab_changed: Optional[Callable] = None,
                 on_tab_close_request: Optional[Callable] = None,
                 on_new_tab_request: Optional[Callable] = None):
        super().__init__(parent, style="Editor.TFrame")
        # Fixed natural size: the paned layout must not depend on which child
        # (editor or welcome screen) happens to be showing.
        self.configure(width=640, height=640)
        self.pack_propagate(False)

        self._tabs: Dict[str, ttk.Frame] = {}  # tab_id -> frame
        self._tab_ids: Dict[str, str] = {}  # filepath -> tab_id
        self._modified: Dict[str, bool] = {}  # tab_id -> modified
        self._filepaths: Dict[str, Optional[str]] = {}  # tab_id -> filepath (None for untitled)
        self._titles: Dict[str, str] = {}  # tab_id -> base title (no modified marker)
        self._order: List[str] = []
        self._selected: Optional[str] = None
        self._shown: Optional[tk.Misc] = None
        self._empty_widget: Optional[tk.Misc] = None
        self._untitled_counter = 0
        self._id_counter = 0

        self._on_tab_changed = on_tab_changed
        self._on_tab_close_request = on_tab_close_request
        self._on_new_tab_request = on_new_tab_request
        # text widget path -> [(sequence, our script, the script it replaced)]
        self._installed_keys: Dict[str, List[Tuple[str, str, str]]] = {}
        self._cycle_keys = (["<Control-Tab>"],
                            ["<Control-Shift-Tab>", "<Control-ISO_Left_Tab>"])

        self._bar = _TabBar(self)
        self._bar.configure(height=self._bar.bar_height())
        self._bar.pack(side="top", fill="x")
        self._bar_visible = True

        self.bind("<<NotebookTabChanged>>", self._handle_tab_changed)
        self.winfo_toplevel().bind(design.APPEARANCE_EVENT, self._on_appearance, add="+")

        self._context_menu = tk.Menu(self, tearoff=0)
        self._context_menu.add_command(label="Close", command=self._close_context_tab)
        self._context_menu.add_command(label="Close others", command=self._close_other_tabs)
        self._context_menu.add_command(label="Close all", command=self._close_all_tabs)
        self._context_menu.add_separator()
        self._context_menu.add_command(label="Copy path", command=self._copy_path)

        self._context_tab_id = None

    def _on_appearance(self, _event=None) -> None:
        try:
            self._bar.configure(height=self._bar.bar_height())
            self._bar.redraw()
        except tk.TclError:
            pass

    # ---- empty state
    def set_empty_widget(self, widget: Optional[tk.Misc]) -> None:
        """Widget shown (instead of any editor) while no tab is open."""
        self._empty_widget = widget
        self._show(self._tabs.get(self._selected) if self._selected else None)

    def _show(self, widget: Optional[tk.Misc]) -> None:
        if widget is None:
            widget = self._empty_widget
            if widget is not None and hasattr(widget, "refresh"):
                widget.refresh()
        if widget is self._shown:
            return
        if self._shown is not None:
            self._shown.pack_forget()
        self._shown = widget
        # The tab strip is pointless (and noisy) above the welcome screen
        bar_wanted = widget is not self._empty_widget or widget is None
        if bar_wanted and not self._bar_visible:
            self._bar.pack(side="top", fill="x")
            self._bar_visible = True
        elif not bar_wanted and self._bar_visible:
            self._bar.pack_forget()
            self._bar_visible = False
        if widget is not None:
            widget.pack(side="top", fill="both", expand=True)

    def is_empty_widget_visible(self) -> bool:
        return self._empty_widget is not None and self._shown is self._empty_widget

    @staticmethod
    def _key(filepath: str) -> str:
        """Identity of a file: symlinks, relative and ../ spellings collapse."""
        return os.path.realpath(filepath)

    def _forget_path(self, tab_id: str) -> None:
        # By value, not by recomputing realpath: a symlink may have been
        # retargeted since the tab was registered.
        for key in [k for k, v in self._tab_ids.items() if v == tab_id]:
            del self._tab_ids[key]

    def add_tab(self, frame: ttk.Frame, filepath: Optional[str] = None,
                title: Optional[str] = None) -> str:
        """Add a new tab.

        Args:
            frame: The content frame for the tab
            filepath: Optional file path (None for untitled)
            title: Optional custom title

        Returns:
            The tab ID
        """
        # Generate tab ID
        if filepath:
            if self._key(filepath) in self._tab_ids:
                # Tab already exists, select it
                tab_id = self._tab_ids[self._key(filepath)]
                self.select_tab(tab_id)
                return tab_id
            # Counter, not hash(filepath): a hash id collides with a tab that was
            # renamed via Save As and then had the old path reopened.
            self._id_counter += 1
            tab_id = f"tab_{self._id_counter}"
            self._tab_ids[self._key(filepath)] = tab_id
        else:
            self._untitled_counter += 1
            tab_id = f"untitled_{self._untitled_counter}"

        # Determine title
        if title is None:
            if filepath:
                title = Path(filepath).name
            else:
                title = f"Untitled-{self._untitled_counter}"

        # Store tab info
        self._tabs[tab_id] = frame
        self._filepaths[tab_id] = filepath
        self._modified[tab_id] = False
        self._titles[tab_id] = title

        self._order.append(tab_id)
        self._install_tab_keys(frame)
        self.select_tab(tab_id)
        return tab_id

    def remove_tab(self, tab_id: str) -> bool:
        """Remove a tab.

        Args:
            tab_id: The tab ID to remove

        Returns:
            True if tab was removed, False if cancelled
        """
        if tab_id not in self._tabs:
            return False

        # Call close request handler if set (handles save prompts)
        if self._on_tab_close_request:
            filepath = self._filepaths.get(tab_id)
            if not self._on_tab_close_request(tab_id, filepath):
                return False

        frame = self._tabs[tab_id]
        filepath = self._filepaths.get(tab_id)

        # Pick the neighbour that takes over if the closed tab was selected
        index = self._order.index(tab_id)
        was_selected = tab_id == self._selected
        self._order.remove(tab_id)

        # Destroy the editor so its timers stop
        if self._shown is frame:
            self._shown = None
        frame.destroy()

        # Clean up
        self._installed_keys.pop(str(getattr(self._tabs[tab_id], "text", "")), None)
        del self._tabs[tab_id]
        del self._modified[tab_id]
        self._titles.pop(tab_id, None)
        self._forget_path(tab_id)
        if tab_id in self._filepaths:
            del self._filepaths[tab_id]

        if was_selected:
            self._selected = None
            if self._order:
                self.select_tab(self._order[min(index, len(self._order) - 1)])
            else:
                self._show(None)
        self._refresh_bar()
        return True

    def get_current_tab_id(self) -> Optional[str]:
        """Get the currently selected tab ID."""
        return self._selected

    def get_tab_filepath(self, tab_id: str) -> Optional[str]:
        """Get the filepath for a tab."""
        return self._filepaths.get(tab_id)

    def set_tab_filepath(self, tab_id: str, filepath: str) -> None:
        """Update the filepath for a tab (e.g., after Save As)."""
        # Update filepath mappings
        self._forget_path(tab_id)

        self._filepaths[tab_id] = filepath
        self._tab_ids[self._key(filepath)] = tab_id

        # Update tab title
        self.set_tab_title(tab_id, Path(filepath).name)

    def get_tab_frame(self, tab_id: str) -> Optional[ttk.Frame]:
        """Get the frame widget for a tab."""
        return self._tabs.get(tab_id)

    def set_tab_title(self, tab_id: str, title: str) -> None:
        """Set the title of a tab."""
        if tab_id in self._tabs:
            self._titles[tab_id] = title
            self._render_title(tab_id)

    def _render_title(self, tab_id: str) -> None:
        self._refresh_bar()

    def tab(self, frame, option: Optional[str] = None):
        """ttk.Notebook-compatible read access: ``tab(frame, "text")``."""
        for tab_id, f in self._tabs.items():
            if f is frame or str(f) == str(frame):
                title = self._titles[tab_id]
                if self._modified.get(tab_id, False):
                    title = f"* {title}"
                info = {"text": title}
                return info if option is None else info[option.lstrip("-")]
        raise tk.TclError(f"unknown tab {frame!r}")

    def _refresh_bar(self) -> None:
        self._bar._compute_layout()
        self._bar.reveal(self._selected)
        self._bar.redraw()

    def _tooltip_text(self, tab_id: str) -> str:
        path = self._filepaths.get(tab_id)
        if path:
            return path
        title = self._titles.get(tab_id, "")
        return title if len(title) > MAX_TITLE_CHARS else ""

    def _focus_content(self, tab_id: str) -> None:
        frame = self._tabs.get(tab_id)
        if frame is not None:
            try:
                frame.focus()
            except tk.TclError:
                pass

    def _request_new_tab(self) -> None:
        if self._on_new_tab_request:
            self._on_new_tab_request()

    def _install_tab_keys(self, frame) -> None:
        """Ctrl+Tab / Ctrl+Shift+Tab must beat the editor's own <Tab> binding."""
        text = getattr(frame, "text", None)
        if text is None:
            return

        def cycle(step):
            def handler(_event):
                self.select_next(step)
                return "break"
            return handler
        for step, sequences in ((1, self._cycle_keys[0]), (-1, self._cycle_keys[1])):
            for seq in sequences:
                previous = text.bind(seq)
                text.bind(seq, yielding_handler(text, seq, cycle(step)))
                self._installed_keys.setdefault(str(text), []).append(
                    (seq, text.bind(seq), previous))

    def _remove_tab_keys(self, text) -> None:
        """Take back the bindings _install_tab_keys made, and nothing else.

        What the key did before comes back. A binding that someone else has
        since replaced is left alone, and one appended to ours stays.
        """
        for seq, ours, previous in reversed(self._installed_keys.pop(str(text), [])):
            current = text.bind(seq)
            if ours in current:
                text.bind(seq, current.replace(ours, previous))

    def set_cycle_keys(self, next_keys: List[str], previous_keys: List[str]) -> None:
        """Rebind next-tab and previous-tab to the Tk sequences given, in every open tab."""
        self._cycle_keys = (list(next_keys), list(previous_keys))
        for frame in self._tabs.values():
            text = getattr(frame, "text", None)
            if text is None:
                continue
            self._remove_tab_keys(text)
            self._install_tab_keys(frame)

    def select_next(self, step: int = 1) -> None:
        """Select the next (or previous, ``step=-1``) tab, wrapping around."""
        if len(self._order) < 2 or self._selected is None:
            return
        i = (self._order.index(self._selected) + step) % len(self._order)
        self.select_tab(self._order[i])
        self._focus_content(self._order[i])

    def _show_overflow_menu(self, x_root: int, y_root: int) -> None:
        menu = tk.Menu(self, tearoff=0)
        for tab_id in self._order:
            mark = "\u25cf  " if self._modified.get(tab_id) else "    "
            menu.add_command(label=f"{mark}{self._titles[tab_id]}",
                             command=lambda t=tab_id: self.select_tab(t))
        try:
            menu.tk_popup(x_root, y_root)
        finally:
            menu.grab_release()

    def _post_context_menu(self, tab_id: str, x_root: int, y_root: int) -> None:
        self._context_tab_id = tab_id
        self._context_menu.post(x_root, y_root)

    def set_modified(self, tab_id: str, modified: bool) -> None:
        """Set the modified state of a tab."""
        if tab_id not in self._tabs:
            return

        self._modified[tab_id] = modified
        self._refresh_bar()

    def is_modified(self, tab_id: str) -> bool:
        """Check if a tab is modified."""
        return self._modified.get(tab_id, False)

    def select_tab(self, tab_id: str) -> None:
        """Select a tab by ID."""
        if tab_id not in self._tabs:
            return
        changed = tab_id != self._selected
        self._selected = tab_id
        self._show(self._tabs[tab_id])
        self._refresh_bar()
        if changed:
            self.event_generate("<<NotebookTabChanged>>", when="tail")

    def select_by_filepath(self, filepath: str) -> bool:
        """Select a tab by filepath.

        Returns True if tab exists and was selected.
        """
        if self._key(filepath) in self._tab_ids:
            self.select_tab(self._tab_ids[self._key(filepath)])
            return True
        return False

    def get_all_tab_ids(self) -> list:
        """Get all tab IDs."""
        return list(self._tabs.keys())

    def get_modified_tabs(self) -> list:
        """Get list of modified tab IDs."""
        return [tid for tid, mod in self._modified.items() if mod]

    def _handle_tab_changed(self, event) -> None:
        """Handle tab selection change."""
        if self._on_tab_changed:
            tab_id = self.get_current_tab_id()
            if tab_id:
                self._on_tab_changed(tab_id)

    def _close_context_tab(self) -> None:
        """Close the tab that was right-clicked."""
        if self._context_tab_id:
            self.remove_tab(self._context_tab_id)

    def _close_other_tabs(self) -> None:
        """Close all tabs except the right-clicked one."""
        if not self._context_tab_id:
            return
        for tab_id in self.get_all_tab_ids():
            if tab_id != self._context_tab_id:
                if not self.remove_tab(tab_id):
                    break

    def _close_all_tabs(self) -> None:
        """Close all tabs."""
        for tab_id in self.get_all_tab_ids():
            if not self.remove_tab(tab_id):
                break  # user cancelled a save prompt: stop closing

    def _copy_path(self) -> None:
        """Copy the filepath of the right-clicked tab to clipboard."""
        if self._context_tab_id:
            filepath = self._filepaths.get(self._context_tab_id)
            if filepath:
                self.clipboard_clear()
                self.clipboard_append(filepath)

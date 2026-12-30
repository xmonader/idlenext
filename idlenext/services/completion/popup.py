"""Completion popup and calltip widgets (themed, code font)."""

import tkinter as tk
from tkinter import ttk
from typing import Callable, Dict, List, Optional

from idlenext.services.completion.completer import CallSignature, Completion
from idlenext.ui import design
from idlenext.ui.widgets import register_themed, tint

MAX_ROWS = 10
MAX_DOC_CHARS = 200

# Token used to colour each completion kind's glyph chip
KIND_COLORS: Dict[str, str] = {
    "function": "accent_text", "class": "warning", "module": "success",
    "variable": "info", "param": "info", "instance": "info", "property": "success",
    "keyword": "text_muted", "statement": "text_muted",
}


class CompletionPopup(tk.Toplevel):
    """Popup window for code completion suggestions."""

    def __init__(self, parent, on_select: Optional[Callable[[Completion], None]] = None,
                 on_need_details: Optional[Callable[[List[Completion]], None]] = None):
        """Initialize the completion popup.

        Args:
            parent: Parent widget
            on_select: Callback when a completion is selected
            on_need_details: Called with the selected and visible rows that
                still need a signature and docstring
        """
        super().__init__(parent)

        self.parent = parent
        self._on_select = on_select
        self._on_need_details = on_need_details
        self._asked: set = set()  # ids of the rows last passed to on_need_details
        self._details_after: Optional[str] = None
        self._anchor = (0, 0)
        self._chars = 0  # list width; only grows while one list is shown
        self._completions: List[Completion] = []
        self._selected_index = 0

        self.withdraw()  # Start hidden
        self.overrideredirect(True)  # No window decorations
        self.wm_attributes("-topmost", True)

        code = design.font(self, "code")
        self._row_h = code.metrics("linespace") + 2 * design.SP_1

        # 1px hairline frame around an elevated surface
        self._surface = ttk.Frame(self, style="Elevated.TFrame")
        self._surface.pack(fill="both", expand=True, padx=1, pady=1)

        self._list_frame = ttk.Frame(self._surface, style="Elevated.TFrame",
                                     height=self._row_h)
        self._list_frame.pack_propagate(False)
        self._list_frame.pack(side="top", fill="x", padx=design.SP_1, pady=design.SP_1)
        self.listbox = tk.Text(
            self._list_frame, wrap="none", cursor="arrow", takefocus=0, borderwidth=0,
            highlightthickness=0, insertwidth=0, exportselection=False, state="disabled",
            font=code, spacing1=design.SP_1, spacing3=design.SP_1, padx=0, pady=0,
            height=MAX_ROWS, width=40)
        self._scroll = ttk.Scrollbar(self._list_frame, orient="vertical",
                                     command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=self._on_scroll)
        self.listbox.pack(side="left", fill="both", expand=True)

        # Docstring pane: muted small text under a hairline, shown when there is a docstring
        self._doc_rule = ttk.Frame(self._surface, style="Hairline.TFrame", height=1)
        self.docstring_label = tk.Label(
            self._surface, text="", font=design.font(self, "ui_small"), anchor="w",
            justify="left", wraplength=380, borderwidth=0,
            padx=design.SP_3, pady=design.SP_2)

        self.listbox.bind("<Button-1>", self._on_click)
        self.listbox.bind("<Double-Button-1>", self._on_double_click)
        register_themed(self)
        self._apply_colors()

    def _apply_colors(self) -> None:
        t = design.current(self)
        self.configure(background=t["border"])
        self.listbox.configure(background=t["elevated_bg"], foreground=t["text"])
        self.docstring_label.configure(background=t["elevated_bg"], foreground=t["text_muted"])
        lb = self.listbox
        lb.tag_configure("name", foreground=t["text"])
        lb.tag_configure("sig", foreground=t["text_muted"])
        lb.tag_configure("selected", background=t["accent_subtle"])
        for kind, token in KIND_COLORS.items():
            lb.tag_configure(f"kind_{kind}", foreground=t[token],
                             background=tint(t[token], t["elevated_bg"], 0.14),
                             font=design.font(self, "code_small"))
        lb.tag_configure("kind_other", foreground=t["text_muted"],
                         background=tint(t["text_muted"], t["elevated_bg"], 0.14),
                         font=design.font(self, "code_small"))
        for kind in list(KIND_COLORS) + ["other"]:
            lb.tag_raise(f"kind_{kind}")

    def show(self, completions: List[Completion], x: int, y: int):
        """Show the popup with completions at the given position.

        Args:
            completions: List of completions to display
            x: Screen x coordinate
            y: Screen y coordinate
        """
        self._completions = completions
        self._selected_index = 0
        self._anchor = (x, y)
        self._chars = 28
        self._asked = set()

        if not completions:
            self.hide()
            return

        self._render()
        self._paint_selection()

        # Docstring preview changes the popup height, so update it before measuring
        self._update_docstring()

        self._place()
        self.deiconify()
        self.lift()

    def _place(self) -> None:
        """Put the popup at its anchor, kept on screen."""
        x, y = self._anchor
        screen_width = self.winfo_screenwidth()
        screen_height = self.winfo_screenheight()

        # Get popup size
        self.update_idletasks()
        popup_width = self.winfo_reqwidth()
        popup_height = self.winfo_reqheight()

        # Adjust position if would go off screen
        if x + popup_width > screen_width:
            x = screen_width - popup_width - 10
        if y + popup_height > screen_height:
            y = y - popup_height - 20  # Show above cursor
        x = max(0, x)
        y = max(0, y)

        self.geometry(f"+{x}+{y}")

    # -- details --------------------------------------------------------------

    def _on_scroll(self, first: str, last: str) -> None:
        self._scroll.set(first, last)
        self._schedule_details()

    def _schedule_details(self) -> None:
        if self._details_after is None and self._on_need_details is not None:
            self._details_after = self.after_idle(self._ask_for_details)

    def _ask_for_details(self) -> None:
        """Pass on the selected row and the visible ones that lack details."""
        self._details_after = None
        rows = self._completions
        if not rows:
            return
        top = int(self.listbox.index("@0,0").split(".")[0]) - 1
        wanted = [rows[self._selected_index]] + rows[top:top + MAX_ROWS]
        wanted = list({id(c): c for c in wanted if c.resolve is not None}.values())
        ids = {id(c) for c in wanted}
        if not ids <= self._asked:
            self._asked = ids
            self._on_need_details(wanted)

    def awaiting_details(self) -> bool:
        """True while a row passed to on_need_details has no answer yet."""
        return any(id(c) in self._asked and c.resolve is not None
                   for c in self._completions)

    def refresh_details(self) -> None:
        """Redraw after signatures or docstrings arrived, keeping the scroll position."""
        if not self._completions:
            return
        top = self.listbox.yview()[0]
        self._render()
        self.listbox.yview_moveto(top)
        self._paint_selection()
        self._update_docstring()
        self._place()

    def _render(self) -> None:
        """Fill the list: kind chip, name, muted signature; size the pane."""
        lb = self.listbox
        lb.configure(state="normal")
        lb.delete("1.0", "end")
        code = design.font(self, "code")
        widest = self._chars
        for i, comp in enumerate(self._completions):
            kind = comp.type if comp.type in KIND_COLORS else "other"
            lb.insert("end", f" {comp.icon} ", f"kind_{kind}")
            lb.insert("end", " ", "name")
            lb.insert("end", comp.name, "name")
            if comp.signature:
                lb.insert("end", comp.signature, "sig")
            lb.insert("end", "  ", "name")
            if i < len(self._completions) - 1:
                lb.insert("end", "\n")
            widest = max(widest, len(comp.display_text) + 6)
        self._chars = chars = min(widest, 70)
        lb.configure(state="disabled", width=chars)
        rows = min(len(self._completions), MAX_ROWS)
        self._list_frame.configure(height=rows * self._row_h,
                                   width=chars * code.measure("0"))
        if len(self._completions) > MAX_ROWS:
            self._scroll.pack(side="right", fill="y")
        else:
            self._scroll.pack_forget()

    def _paint_selection(self) -> None:
        lb = self.listbox
        lb.tag_remove("selected", "1.0", "end")
        if 0 <= self._selected_index < len(self._completions):
            line = self._selected_index + 1
            lb.tag_add("selected", f"{line}.0", f"{line}.end+1c")
            lb.see(f"{line}.0")
            self._schedule_details()

    def hide(self):
        """Hide the popup."""
        self.withdraw()
        self._doc_rule.pack_forget()
        self.docstring_label.pack_forget()
        self._completions = []

    def is_visible(self) -> bool:
        """Check if popup is visible."""
        return self.winfo_viewable()

    def move_selection(self, delta: int):
        """Move selection up or down.

        Args:
            delta: Number of items to move (negative = up, positive = down)
        """
        if not self._completions:
            return

        new_index = self._selected_index + delta
        new_index = max(0, min(len(self._completions) - 1, new_index))

        if new_index != self._selected_index:
            self._selected_index = new_index
            self._paint_selection()
            self._update_docstring()

    def select_current(self) -> Optional[Completion]:
        """Select the currently highlighted completion.

        Returns:
            The selected completion or None
        """
        if not self._completions:
            return None

        if 0 <= self._selected_index < len(self._completions):
            completion = self._completions[self._selected_index]
            if self._on_select:
                self._on_select(completion)
            self.hide()
            return completion

        return None

    def get_current_completion(self) -> Optional[Completion]:
        """Get the currently selected completion without selecting it."""
        if 0 <= self._selected_index < len(self._completions):
            return self._completions[self._selected_index]
        return None

    def filter(self, prefix: str):
        """Filter completions by prefix.

        Args:
            prefix: Prefix to filter by (case-insensitive)
        """
        if not prefix:
            return

        prefix_lower = prefix.lower()
        for i, comp in enumerate(self._completions):
            if comp.name.lower().startswith(prefix_lower):
                self._selected_index = i
                self._paint_selection()
                self._update_docstring()
                return

    def _row_at(self, event) -> Optional[int]:
        line = int(self.listbox.index(f"@{event.x},{event.y}").split(".")[0]) - 1
        return line if 0 <= line < len(self._completions) else None

    def _on_click(self, event) -> str:
        row = self._row_at(event)
        if row is not None:
            self._selected_index = row
            self._paint_selection()
            self._update_docstring()
        return "break"

    def _on_double_click(self, event) -> str:
        """Handle double-click on an item."""
        self._on_click(event)
        self.select_current()
        return "break"

    def _update_docstring(self):
        """Update the docstring preview."""
        if not self._completions:
            self._doc_rule.pack_forget()
            self.docstring_label.pack_forget()
            return

        if 0 <= self._selected_index < len(self._completions):
            completion = self._completions[self._selected_index]
            docstring = completion.docstring

            if docstring:
                # Truncate if too long
                if len(docstring) > MAX_DOC_CHARS:
                    docstring = docstring[:MAX_DOC_CHARS] + "…"
                self.docstring_label.configure(text=docstring)
                if not self.docstring_label.winfo_manager():
                    self._doc_rule.pack(fill="x", side="bottom")
                    self.docstring_label.pack(fill="x", side="bottom")
            else:
                self._doc_rule.pack_forget()
                self.docstring_label.pack_forget()


class CalltipPopup(tk.Toplevel):
    """Popup window for function signatures (calltips).

    The parameter at ``CallSignature.index`` is drawn bold in the accent colour.
    The window never takes keyboard focus.
    """

    def __init__(self, parent):
        """Initialize the calltip popup."""
        super().__init__(parent)

        self.parent = parent

        self.withdraw()
        self.overrideredirect(True)
        self.wm_attributes("-topmost", True)

        self.text = tk.Text(self, wrap="none", cursor="arrow", takefocus=0, borderwidth=0,
                            highlightthickness=0, insertwidth=0, state="disabled",
                            font=design.font(self, "code"), height=1, width=10,
                            padx=design.SP_3, pady=design.SP_2)
        self.text.pack(padx=1, pady=1)
        register_themed(self)
        self._apply_colors()

    def _apply_colors(self) -> None:
        t = design.current(self)
        self.configure(background=t["border"])
        self.text.configure(background=t["elevated_bg"], foreground=t["text"])
        code = design.font(self, "code")
        self.text.tag_configure("param", foreground=t["accent_text"],
                                font=(code.cget("family"), code.cget("size"), "bold"))

    def show(self, signatures: List[CallSignature], x: int, y: int,
             line_top: Optional[int] = None):
        """Show the call tip.

        Args:
            signatures: Signatures to list, one per line
            x: Screen x coordinate
            y: Screen y coordinate of the top edge when placed below
            line_top: Screen y of the top of the cursor line; when given the tip
                sits above that line so it never covers the completion popup
        """
        if not signatures:
            self.hide()
            return

        t = self.text
        t.configure(state="normal")
        t.delete("1.0", "end")
        widest = 0
        for n, sig in enumerate(signatures):
            if n:
                t.insert("end", "\n")
            t.insert("end", f"{sig.name}(")
            width = len(sig.name) + 1
            for i, param in enumerate(sig.params):
                if i:
                    t.insert("end", ", ")
                    width += 2
                t.insert("end", param, "param" if i == sig.index else "")
                width += len(param)
            t.insert("end", ")")
            widest = max(widest, width + 1)
        t.configure(state="disabled", width=min(max(widest, 10), 100), height=len(signatures))

        self.update_idletasks()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        if line_top is not None and line_top - self.winfo_reqheight() >= 0:
            y = line_top - self.winfo_reqheight() - 2
        x = max(0, min(x, sw - self.winfo_reqwidth()))
        y = max(0, min(y, sh - self.winfo_reqheight()))
        self.geometry(f"+{x}+{y}")
        self.deiconify()
        self.lift()

    def hide(self):
        """Hide the calltip."""
        self.withdraw()

    def is_visible(self) -> bool:
        """Check if calltip is visible."""
        return self.winfo_viewable()

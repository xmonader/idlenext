"""Completion popup widget."""

import tkinter as tk
from tkinter import ttk
from typing import List, Callable, Optional

from idlenext.services.completion.completer import Completion


class CompletionPopup(tk.Toplevel):
    """Popup window for code completion suggestions."""

    def __init__(self, parent, on_select: Optional[Callable[[Completion], None]] = None):
        """Initialize the completion popup.

        Args:
            parent: Parent widget
            on_select: Callback when a completion is selected
        """
        super().__init__(parent)

        self.parent = parent
        self._on_select = on_select
        self._completions: List[Completion] = []
        self._selected_index = 0

        # Configure window
        self.withdraw()  # Start hidden
        self.overrideredirect(True)  # No window decorations
        self.wm_attributes("-topmost", True)

        # Create listbox with scrollbar
        frame = ttk.Frame(self)
        frame.pack(fill="both", expand=True)

        self.listbox = tk.Listbox(
            frame,
            width=50,
            height=10,
            font=("Monospace", 10),
            activestyle="dotbox",
            selectmode="single",
            exportselection=False,
        )
        self.listbox.pack(side="left", fill="both", expand=True)

        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=self.listbox.yview)
        scrollbar.pack(side="right", fill="y")
        self.listbox.configure(yscrollcommand=scrollbar.set)

        # Docstring preview (optional, shown at bottom)
        self.docstring_label = tk.Label(
            self,
            text="",
            font=("Monospace", 9),
            anchor="w",
            justify="left",
            wraplength=400,
            bg="#ffffdd",
            relief="solid",
            borderwidth=1,
            padx=5,
            pady=3,
        )

        # Bindings
        self.listbox.bind("<Double-Button-1>", self._on_double_click)
        self.listbox.bind("<<ListboxSelect>>", self._on_selection_change)

        # Bind parent events
        self._bind_parent_events()

    def _bind_parent_events(self):
        """Bind events to intercept key presses from parent."""
        # These bindings will be set up when showing the popup
        pass

    def show(self, completions: List[Completion], x: int, y: int):
        """Show the popup with completions at the given position.

        Args:
            completions: List of completions to display
            x: Screen x coordinate
            y: Screen y coordinate
        """
        self._completions = completions
        self._selected_index = 0

        if not completions:
            self.hide()
            return

        # Clear and populate listbox
        self.listbox.delete(0, tk.END)
        for comp in completions:
            # Format: [type] name
            display = f"[{comp.icon}] {comp.display_text}"
            self.listbox.insert(tk.END, display)

        # Select first item
        self.listbox.selection_set(0)
        self.listbox.see(0)

        # Position popup
        # Ensure it stays on screen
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

        self.geometry(f"+{x}+{y}")
        self.deiconify()
        self.lift()

        # Update docstring
        self._update_docstring()

    def hide(self):
        """Hide the popup."""
        self.withdraw()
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
            self.listbox.selection_clear(0, tk.END)
            self.listbox.selection_set(new_index)
            self.listbox.see(new_index)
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
                self.listbox.selection_clear(0, tk.END)
                self.listbox.selection_set(i)
                self.listbox.see(i)
                self._update_docstring()
                return

    def _on_double_click(self, event):
        """Handle double-click on an item."""
        self.select_current()

    def _on_selection_change(self, event):
        """Handle listbox selection change."""
        selection = self.listbox.curselection()
        if selection:
            self._selected_index = selection[0]
            self._update_docstring()

    def _update_docstring(self):
        """Update the docstring preview."""
        if not self._completions:
            self.docstring_label.pack_forget()
            return

        if 0 <= self._selected_index < len(self._completions):
            completion = self._completions[self._selected_index]
            docstring = completion.docstring

            if docstring:
                # Truncate if too long
                if len(docstring) > 200:
                    docstring = docstring[:200] + "..."
                self.docstring_label.configure(text=docstring)
                self.docstring_label.pack(fill="x", side="bottom")
            else:
                self.docstring_label.pack_forget()


class CalltipPopup(tk.Toplevel):
    """Popup window for function signatures (calltips)."""

    def __init__(self, parent):
        """Initialize the calltip popup."""
        super().__init__(parent)

        self.parent = parent

        # Configure window
        self.withdraw()
        self.overrideredirect(True)
        self.wm_attributes("-topmost", True)

        # Create label
        self.label = tk.Label(
            self,
            text="",
            font=("Monospace", 10),
            anchor="w",
            justify="left",
            bg="#ffffdd",
            relief="solid",
            borderwidth=1,
            padx=5,
            pady=3,
        )
        self.label.pack()

    def show(self, signatures: List[str], x: int, y: int):
        """Show calltip with signatures.

        Args:
            signatures: List of signature strings
            x: Screen x coordinate
            y: Screen y coordinate
        """
        if not signatures:
            self.hide()
            return

        # Join signatures
        text = "\n".join(signatures)
        self.label.configure(text=text)

        # Position
        self.update_idletasks()
        self.geometry(f"+{x}+{y}")
        self.deiconify()
        self.lift()

    def hide(self):
        """Hide the calltip."""
        self.withdraw()

    def is_visible(self) -> bool:
        """Check if calltip is visible."""
        return self.winfo_viewable()

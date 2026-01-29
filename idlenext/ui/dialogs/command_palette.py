"""Command palette for quick access to all commands."""

import tkinter as tk
from tkinter import ttk
from typing import Optional, Callable, List
from dataclasses import dataclass


@dataclass
class Command:
    """Represents a command in the palette."""
    name: str
    description: str
    shortcut: str
    callback: Callable[[], None]
    category: str = "General"


class CommandPalette(tk.Toplevel):
    """Quick command search and execution dialog."""

    def __init__(self, parent, commands: List[Command]):
        """Initialize the command palette.

        Args:
            parent: Parent window
            commands: List of available commands
        """
        super().__init__(parent)

        self.title("")
        self.overrideredirect(True)  # No window decorations
        self.geometry("600x400")

        self._commands = commands
        self._filtered_commands: List[Command] = []

        self._create_widgets()
        self._bind_events()
        self._filter_commands("")

        # Center on parent
        self.update_idletasks()
        x = parent.winfo_x() + (parent.winfo_width() - 600) // 2
        y = parent.winfo_y() + 100  # Near top of window
        self.geometry(f"+{x}+{y}")

        # Focus and select all in search entry
        self.search_entry.focus_set()

        # Make modal-like
        self.transient(parent)
        self.grab_set()

    def _create_widgets(self) -> None:
        """Create palette widgets."""
        # Main frame with border
        main_frame = ttk.Frame(self, relief="solid", borderwidth=1)
        main_frame.pack(fill="both", expand=True)

        # Search entry
        search_frame = ttk.Frame(main_frame)
        search_frame.pack(fill="x", padx=2, pady=2)

        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(search_frame, textvariable=self.search_var,
                                       font=("Sans", 14))
        self.search_entry.pack(fill="x", padx=5, pady=5)

        # Results listbox
        list_frame = ttk.Frame(main_frame)
        list_frame.pack(fill="both", expand=True, padx=2, pady=(0, 2))

        self.listbox = tk.Listbox(
            list_frame,
            font=("Sans", 11),
            activestyle="none",
            selectmode="single",
            borderwidth=0,
            highlightthickness=0,
        )
        self.listbox.pack(side="left", fill="both", expand=True)

        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=self.listbox.yview)
        scrollbar.pack(side="right", fill="y")
        self.listbox.configure(yscrollcommand=scrollbar.set)

        # Style the listbox selection
        self.listbox.configure(
            selectbackground="#0078d4",
            selectforeground="white",
        )

    def _bind_events(self) -> None:
        """Bind events."""
        self.search_var.trace_add("write", lambda *args: self._filter_commands(self.search_var.get()))
        self.search_entry.bind("<Up>", self._move_selection_up)
        self.search_entry.bind("<Down>", self._move_selection_down)
        self.search_entry.bind("<Return>", self._execute_selected)
        self.search_entry.bind("<Escape>", lambda e: self.destroy())
        self.listbox.bind("<Double-1>", self._execute_selected)
        self.listbox.bind("<Return>", self._execute_selected)

        # Close on focus loss
        self.bind("<FocusOut>", self._on_focus_out)

    def _on_focus_out(self, event) -> None:
        """Handle focus loss."""
        # Check if focus went to a child widget
        focus_widget = self.focus_get()
        if focus_widget and str(focus_widget).startswith(str(self)):
            return
        # Small delay to allow click events to process
        self.after(100, self._check_focus)

    def _check_focus(self) -> None:
        """Check if we should close."""
        try:
            focus_widget = self.focus_get()
            if not focus_widget or not str(focus_widget).startswith(str(self)):
                self.destroy()
        except tk.TclError:
            pass  # Window already destroyed

    def _filter_commands(self, query: str) -> None:
        """Filter commands based on search query."""
        self.listbox.delete(0, tk.END)
        self._filtered_commands = []

        query_lower = query.lower()
        query_parts = query_lower.split()

        for cmd in self._commands:
            # Match if all query parts are found in name or description
            searchable = f"{cmd.name} {cmd.description} {cmd.category}".lower()

            if all(part in searchable for part in query_parts):
                self._filtered_commands.append(cmd)

                # Format display
                shortcut = f"  ({cmd.shortcut})" if cmd.shortcut else ""
                display = f"{cmd.name}{shortcut}"
                self.listbox.insert(tk.END, display)

        # Select first item
        if self._filtered_commands:
            self.listbox.selection_set(0)
            self.listbox.see(0)

    def _move_selection_up(self, event) -> str:
        """Move selection up."""
        selection = self.listbox.curselection()
        if selection:
            new_idx = max(0, selection[0] - 1)
            self.listbox.selection_clear(0, tk.END)
            self.listbox.selection_set(new_idx)
            self.listbox.see(new_idx)
        return "break"

    def _move_selection_down(self, event) -> str:
        """Move selection down."""
        selection = self.listbox.curselection()
        if selection:
            new_idx = min(len(self._filtered_commands) - 1, selection[0] + 1)
            self.listbox.selection_clear(0, tk.END)
            self.listbox.selection_set(new_idx)
            self.listbox.see(new_idx)
        elif self._filtered_commands:
            self.listbox.selection_set(0)
        return "break"

    def _execute_selected(self, event=None) -> None:
        """Execute the selected command."""
        selection = self.listbox.curselection()
        if not selection or not self._filtered_commands:
            self.destroy()
            return

        idx = selection[0]
        if 0 <= idx < len(self._filtered_commands):
            cmd = self._filtered_commands[idx]
            self.destroy()
            # Execute after destroying to avoid any UI issues
            self.after_idle(cmd.callback)

"""Tab management for multiple open files."""

import tkinter as tk
from tkinter import ttk
from typing import Callable, Dict, Optional
import os
from pathlib import Path


class TabManager(ttk.Notebook):
    """Manages multiple editor tabs."""

    def __init__(self, parent, on_tab_changed: Optional[Callable] = None,
                 on_tab_close_request: Optional[Callable] = None):
        super().__init__(parent)

        self._tabs: Dict[str, ttk.Frame] = {}  # tab_id -> frame
        self._tab_ids: Dict[str, str] = {}  # filepath -> tab_id
        self._modified: Dict[str, bool] = {}  # tab_id -> modified
        self._filepaths: Dict[str, Optional[str]] = {}  # tab_id -> filepath (None for untitled)
        self._titles: Dict[str, str] = {}  # tab_id -> base title (no modified marker)
        self._untitled_counter = 0
        self._id_counter = 0

        self._on_tab_changed = on_tab_changed
        self._on_tab_close_request = on_tab_close_request

        # Bind tab change event
        self.bind("<<NotebookTabChanged>>", self._handle_tab_changed)

        # Enable middle-click to close tabs
        self.bind("<Button-2>", self._handle_middle_click)
        # Right-click context menu
        self.bind("<Button-3>", self._handle_right_click)

        # Create context menu
        self._context_menu = tk.Menu(self, tearoff=0)
        self._context_menu.add_command(label="Close", command=self._close_context_tab)
        self._context_menu.add_command(label="Close Others", command=self._close_other_tabs)
        self._context_menu.add_command(label="Close All", command=self._close_all_tabs)
        self._context_menu.add_separator()
        self._context_menu.add_command(label="Copy Path", command=self._copy_path)

        self._context_tab_id = None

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
                self.select(self._tabs[tab_id])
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

        # Add to notebook
        self.add(frame, text=title)

        # Select the new tab
        self.select(frame)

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

        # Remove from notebook and destroy the editor so its timers stop
        self.forget(frame)
        frame.destroy()

        # Clean up
        del self._tabs[tab_id]
        del self._modified[tab_id]
        self._titles.pop(tab_id, None)
        self._forget_path(tab_id)
        if tab_id in self._filepaths:
            del self._filepaths[tab_id]

        return True

    def get_current_tab_id(self) -> Optional[str]:
        """Get the currently selected tab ID."""
        try:
            current = self.select()
            for tab_id, frame in self._tabs.items():
                if str(frame) == current:
                    return tab_id
        except tk.TclError:
            pass
        return None

    def get_tab_filepath(self, tab_id: str) -> Optional[str]:
        """Get the filepath for a tab."""
        return self._filepaths.get(tab_id)

    def set_tab_filepath(self, tab_id: str, filepath: str) -> None:
        """Update the filepath for a tab (e.g., after Save As)."""
        old_filepath = self._filepaths.get(tab_id)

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
        title = self._titles[tab_id]
        if self._modified.get(tab_id, False):
            title = f"* {title}"
        self.tab(self._tabs[tab_id], text=title)

    def set_modified(self, tab_id: str, modified: bool) -> None:
        """Set the modified state of a tab."""
        if tab_id not in self._tabs:
            return

        self._modified[tab_id] = modified
        self._render_title(tab_id)

    def is_modified(self, tab_id: str) -> bool:
        """Check if a tab is modified."""
        return self._modified.get(tab_id, False)

    def select_tab(self, tab_id: str) -> None:
        """Select a tab by ID."""
        if tab_id in self._tabs:
            self.select(self._tabs[tab_id])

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

    def _handle_middle_click(self, event) -> None:
        """Handle middle-click to close tab."""
        try:
            # Get tab at click position
            tab_index = self.index(f"@{event.x},{event.y}")
            tab_id = self.get_all_tab_ids()[tab_index]
            self.remove_tab(tab_id)
        except (tk.TclError, IndexError):
            pass

    def _handle_right_click(self, event) -> None:
        """Show context menu on right-click."""
        try:
            tab_index = self.index(f"@{event.x},{event.y}")
            tab_ids = self.get_all_tab_ids()
            self._context_tab_id = tab_ids[tab_index]
            self._context_menu.post(event.x_root, event.y_root)
        except (tk.TclError, IndexError):
            pass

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

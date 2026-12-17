"""Create, rename and trash files from the Explorer, keeping open editors right."""

import logging
import os
from tkinter import messagebox
from typing import Dict, Iterable, List, Optional

from idlenext.core import fileops, trash
from idlenext.core.fileops import FileOpError
from idlenext.core.filestamp import DELETED
from idlenext.ui.dialogs.name_prompt import ask_name

logger = logging.getLogger(__name__)

MAX_NAMED_UNSAVED = 5


def moved_paths(paths: Iterable[str], old: str, new: str) -> Dict[str, str]:
    """Map each path at or under ``old`` to where it lives once ``old`` becomes ``new``.

    A path is matched as spelled and also by its resolved location, so a tab
    opened through a symlinked folder is still found. ``old`` itself is not
    resolved when it is a symlink: the link moves, not its target.
    """
    old_real = os.path.join(os.path.realpath(os.path.dirname(old)), os.path.basename(old))
    moved: Dict[str, str] = {}
    for path in paths:
        if path == old or path.startswith(old + os.sep):
            moved[path] = new + path[len(old):]
            continue
        real = os.path.realpath(path)
        if real == old_real or real.startswith(old_real + os.sep):
            moved[path] = new + real[len(old_real):]
    return moved


class ExplorerOps:
    """The Explorer's file operations for one MainWindow."""

    def __init__(self, window) -> None:
        self._w = window
        self._tree = window.filetree
        self._tree.set_operations(self)
        self._tree.set_expansion_callback(self._remember_expansion)

    # --- expanded folders, saved per project ---------------------------------

    def _remember_expansion(self, path: str, expanded: bool) -> None:
        if self._w.project is not None:
            self._w.project.set_expanded(path, expanded)

    def saved_expanded(self) -> List[str]:
        """Expanded folders stored for the current project that still exist."""
        project = self._w.project
        if project is None:
            return []
        return [d for d in project.expanded_dirs() if os.path.isdir(d)]

    # --- shared helpers ------------------------------------------------------

    def _error(self, title: str, message: str) -> None:
        messagebox.showerror(title, message, parent=self._w)

    def _ask_name(self, title: str, label: str, directory: str, initial: str = "",
                  current: Optional[str] = None) -> Optional[str]:
        """Ask until the name is acceptable; None when the user gives up."""
        def problem(name: str) -> Optional[str]:
            return fileops.validate_name(name, directory, current).error

        while True:
            name = ask_name(self._w, title, label, initial, validate=problem)
            if name is None:
                return None
            check = fileops.validate_name(name, directory, current)
            if check.error:
                self._error(title, check.error)
            elif not check.warning or messagebox.askyesno(
                    title, f'{check.warning}\n\nUse "{name}" anyway?',
                    icon="warning", parent=self._w):
                return name
            initial = name

    def _refuse_outside_project(self, path: str, action: str) -> bool:
        """Show a message and return True when ``path`` may not be changed."""
        root = self._tree.root_path
        if not root:
            self._error(action, "No folder is open.")
            return True
        real_root = os.path.realpath(root)
        item = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
        if item == real_root:
            self._error(action, "The project folder itself cannot be changed from the Explorer.")
            return True
        if os.path.commonpath([real_root, item]) != real_root:
            self._error(action, "That item is outside the project folder.")
            return True
        return False

    def _open_tab_paths(self) -> Dict[str, str]:
        tabs = self._w.tab_manager
        return {tab_id: tabs.get_tab_filepath(tab_id) for tab_id in tabs.get_all_tab_ids()
                if tabs.get_tab_filepath(tab_id)}

    # --- new file / new folder -----------------------------------------------

    def new_file(self, directory: str) -> None:
        title = "New file"
        name = self._ask_name(title, f"Name of the new file in {os.path.basename(directory) or directory}",
                              directory)
        if name is None:
            return
        try:
            path = fileops.create_file(directory, name)
        except FileOpError as e:
            self._error(title, str(e))
            self._tree.refresh()
            return
        self._tree.refresh()
        self._tree.reveal(path)
        self._w._open_file(path)

    def new_folder(self, directory: str) -> None:
        title = "New folder"
        name = self._ask_name(title, f"Name of the new folder in {os.path.basename(directory) or directory}",
                              directory)
        if name is None:
            return
        try:
            path = fileops.create_folder(directory, name)
        except FileOpError as e:
            self._error(title, str(e))
            self._tree.refresh()
            return
        self._tree.refresh()
        self._tree.reveal(path)

    # --- rename ----------------------------------------------------------------

    def rename(self, path: str) -> None:
        title = "Rename"
        if self._refuse_outside_project(path, title):
            return
        directory, old_name = os.path.split(path)
        name = self._ask_name(title, f'New name for "{old_name}"', directory,
                              initial=old_name, current=path)
        if name is None or name == old_name:
            return
        new = os.path.join(directory, name)
        # Worked out before the move: afterwards the old path no longer resolves
        tab_moves = moved_paths(self._open_tab_paths().values(), path, new)
        bp_moves = moved_paths(self._w.breakpoint_manager.get_all(), path, new)
        recent_moves = moved_paths(self._w.settings.get_recent_files(), path, new)
        try:
            fileops.rename_path(path, name)
        except FileOpError as e:
            self._error(title, str(e))
            self._tree.refresh()
            return
        try:
            self._follow_rename(tab_moves, bp_moves, recent_moves)
        except Exception:
            logger.exception("Could not update open editors after renaming %s", path)
            self._error(title, "The file was renamed, but some open tabs could not be "
                               "updated. Close and reopen them.")
        self._tree.rename_paths(path, new)
        self._tree.refresh()
        self._tree.reveal(new)
        self._w.status_bar.set_message(f"Renamed {old_name} to {name}", 4000)

    def _follow_rename(self, tab_moves: Dict[str, str], bp_moves: Dict[str, str],
                       recent_moves: Dict[str, str]) -> None:
        """Point tabs, breakpoints, recent files and the session at the new path.

        The editor text, its modified flag and its on-disk stamp are left alone:
        a rename changes neither content nor modification time, so the file is
        still the one the editor tracks and nothing looks changed on disk.
        """
        w = self._w
        for tab_id, current in self._open_tab_paths().items():
            if current in tab_moves:
                editor = w._editors.get(tab_id)
                if editor is not None:
                    editor.filepath = tab_moves[current]
                w.tab_manager.set_tab_filepath(tab_id, tab_moves[current])
        for old_key, new_key in bp_moves.items():
            w._rekey_breakpoints(old_key, new_key)
        if recent_moves:
            recent = [recent_moves.get(p, p) for p in w.settings.get_recent_files()]
            w.settings.set("recent_files", list(dict.fromkeys(recent)))
            w._update_recent_menu()
        current_editor = w._get_current_editor()
        if current_editor is not None:
            w._refresh_file_info(current_editor)
        w._session.save()

    # --- move to trash ---------------------------------------------------------

    def trash(self, path: str) -> None:
        title = "Move to trash"
        if self._refuse_outside_project(path, title):
            return
        if not os.path.lexists(path):
            self._error(title, f'"{os.path.basename(path)}" no longer exists.')
            self._tree.refresh()
            return
        tab_paths = self._open_tab_paths()
        affected = moved_paths(tab_paths.values(), path, path)
        dirty = [p for tab_id, p in tab_paths.items()
                 if p in affected and self._w.tab_manager.is_modified(tab_id)]
        if not messagebox.askyesno(title, self._confirm_text(path, dirty),
                                   icon="warning", parent=self._w):
            return
        try:
            trash.trash(path)
        except trash.TrashError as e:
            self._error(title, str(e))
            self._tree.refresh()
            return
        try:
            self._follow_trash(path)
        except Exception:
            logger.exception("Could not update open editors after trashing %s", path)
            self._error(title, "The item was moved to the trash, but some open tabs "
                               "could not be updated.")
        self._tree.refresh()
        self._w.status_bar.set_message(f"Moved {os.path.basename(path)} to the trash", 4000)

    @staticmethod
    def _confirm_text(path: str, dirty: List[str]) -> str:
        name = os.path.basename(path)
        if os.path.islink(path):
            text = f'Move the link "{name}" to the trash? What it points to is not touched.'
        elif os.path.isdir(path):
            count = trash.count_items(path)
            if count is None:
                size = "a very large number of items"
            elif count == 1:
                size = "1 item"
            else:
                size = f"{count} items"
            text = f'Move the folder "{name}" and its contents ({size}) to the trash?'
        else:
            text = f'Move "{name}" to the trash?'
        if dirty:
            shown = [os.path.basename(p) for p in dirty[:MAX_NAMED_UNSAVED]]
            more = len(dirty) - len(shown)
            names = ", ".join(shown) + (f" and {more} more" if more else "")
            text += ("\n\nThese open files have unsaved edits: " + names +
                     ". Their tabs stay open and modified so nothing is lost.")
        return text

    def _follow_trash(self, path: str) -> None:
        """Close clean tabs of the trashed files; keep tabs with unsaved edits open."""
        w = self._w
        tabs = self._open_tab_paths()
        gone = moved_paths(tabs.values(), path, path)
        for tab_id, tab_path in tabs.items():
            if tab_path not in gone:
                continue
            if w.tab_manager.is_modified(tab_id):
                editor = w._editors.get(tab_id)
                if editor is not None:
                    # The user already knows: no "deleted on disk" notice for this tab
                    editor.ext_notice = (DELETED,)
            else:
                w.tab_manager.remove_tab(tab_id)
        for key in moved_paths(w.breakpoint_manager.get_all(), path, path):
            if w._find_tab_for_path(key) is None:
                w.breakpoint_manager.clear(key)
        w._on_breakpoints_changed()
        w._session.save()

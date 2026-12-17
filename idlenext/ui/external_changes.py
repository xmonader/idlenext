"""Detect files that were changed or deleted by another program."""

import logging
import os
import tkinter as tk
from tkinter import messagebox, ttk
from typing import List, Optional

from idlenext.core import filestamp
from idlenext.core.filestamp import CHANGED, DELETED, SAME

logger = logging.getLogger(__name__)

OVERWRITE = "overwrite"
RELOAD = "reload"
CANCEL = "cancel"


def ask_conflict(parent: tk.Misc, filename: str) -> str:
    """Ask what to do when saving over a file that changed on disk.

    Returns OVERWRITE, RELOAD or CANCEL (also when the dialog is closed).
    """
    result = {"value": CANCEL}
    dlg = tk.Toplevel(parent)
    dlg.title("File Changed on Disk")
    dlg.transient(parent.winfo_toplevel())
    dlg.resizable(False, False)
    body = ttk.Frame(dlg, padding=16)
    body.pack(fill="both", expand=True)
    ttk.Label(
        body, wraplength=380, justify="left",
        text=f"{filename} was changed by another program since you opened "
             "or last saved it.\n\nOverwrite replaces the file with your "
             "version. Reload discards your edits and shows the file on disk."
    ).pack(anchor="w")
    row = ttk.Frame(body)
    row.pack(anchor="e", pady=(14, 0))

    def choose(value: str) -> None:
        result["value"] = value
        dlg.destroy()

    for label, value in (("Overwrite", OVERWRITE), ("Reload from Disk", RELOAD),
                         ("Cancel", CANCEL)):
        ttk.Button(row, text=label, command=lambda v=value: choose(v)).pack(
            side="left", padx=(6, 0))
    dlg.protocol("WM_DELETE_WINDOW", lambda: choose(CANCEL))
    dlg.bind("<Escape>", lambda _e: choose(CANCEL))
    try:
        dlg.grab_set()
    except tk.TclError:
        pass  # window not viewable yet; the dialog is still modal enough via wait_window
    dlg.wait_window()
    return result["value"]


class ExternalChangeGuard:
    """Tracks the on-disk identity of every open file for one MainWindow.

    The identity lives on the editor as ``disk_stamp`` (None when unknown).
    ``ext_notice`` remembers which change the user was already told about, so
    regaining focus repeatedly does not repeat the message.
    """

    def __init__(self, window) -> None:
        self._w = window
        self._checking = False

    @staticmethod
    def adopt(editor, stamp: Optional[filestamp.FileStamp]) -> None:
        editor.disk_stamp = stamp
        editor.ext_notice = None

    def _same_file(self, editor, filepath: str) -> bool:
        return bool(editor.filepath) and (
            os.path.realpath(editor.filepath) == os.path.realpath(filepath))

    def confirm_save(self, tab_id: str, editor, filepath: str,
                     interactive: bool = True) -> bool:
        """True when writing ``filepath`` will not silently drop another program's edit."""
        if not self._same_file(editor, filepath):
            return True  # Save As: the file dialog already confirmed any overwrite
        stamp = getattr(editor, "disk_stamp", None)
        status, current = filestamp.compare(filepath, stamp)
        if status == SAME:
            if current is not stamp:
                editor.disk_stamp = current
            return True
        if status != CHANGED:
            return True  # deleted (the save recreates it) or not tracked
        if not interactive:
            logger.info("not auto-saving %s: changed on disk", filepath)
            return False
        choice = ask_conflict(self._w.parent, os.path.basename(filepath))
        if choice == OVERWRITE:
            return True
        if choice == RELOAD:
            self._w._reload_open_file(filepath, force=True)
        return False

    def check_all(self) -> None:
        """Reload clean editors whose file changed; report dirty and deleted ones once."""
        if self._checking:
            return
        self._checking = True
        try:
            notes: List[str] = []
            for tab_id, editor in list(self._w._editors.items()):
                path = editor.filepath
                if path:
                    self._check_editor(tab_id, editor, path, notes)
            if notes:
                messagebox.showwarning("Files Changed on Disk", "\n\n".join(notes))
        finally:
            self._checking = False

    def _check_editor(self, tab_id: str, editor, path: str, notes: List[str]) -> None:
        stamp = getattr(editor, "disk_stamp", None)
        status, current = filestamp.compare(path, stamp)
        name = os.path.basename(path)
        if status == SAME:
            if current is not stamp:
                editor.disk_stamp = current
            editor.ext_notice = None
        elif status == CHANGED:
            if not self._w.tab_manager.is_modified(tab_id):
                self._w._reload_open_file(path)
                self._w.status_bar.set_message(f"Reloaded {name} (changed on disk)", 5000)
            elif getattr(editor, "ext_notice", None) != (CHANGED, current.digest):
                editor.ext_notice = (CHANGED, current.digest)
                notes.append(f"{name} was changed on disk and you have unsaved edits "
                             "in it. Saving will ask whether to overwrite it.")
        elif status == DELETED:
            if getattr(editor, "ext_notice", None) != (DELETED,):
                editor.ext_notice = (DELETED,)
                notes.append(f"{name} was deleted on disk. The tab still holds "
                             "its content. Save to recreate the file.")
            if not self._w.tab_manager.is_modified(tab_id):
                # Never let a tab whose file is gone look safely saved
                editor.modified = True
                editor._saved_text = None

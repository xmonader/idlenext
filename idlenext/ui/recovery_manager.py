"""Periodic recovery copies, auto-save and restore-after-crash for a MainWindow."""

import logging
import os
import time
import tkinter as tk
from tkinter import messagebox
from typing import Dict, Optional

from idlenext.core import filestamp
from idlenext.core.filestamp import FileStamp, SAME
from idlenext.core.recovery import RecoveryStore

logger = logging.getLogger(__name__)

TICK_MS = 5000
OFFER_DELAY_MS = 200
MIN_AUTO_SAVE_SECONDS = 5


class RecoveryManager:
    """Keeps a recovery copy of every modified buffer and applies auto-save.

    Recovery copies never touch the user's own files. Auto-save (a setting,
    off by default) is the only thing here that writes them, and only for
    named files that are unchanged on disk since they were opened or saved.
    """

    def __init__(self, window, store: Optional[RecoveryStore] = None) -> None:
        self._w = window
        self.store = store or RecoveryStore()
        self._last: Dict[str, int] = {}  # tab_id -> signature of the copy on disk
        self._failing = False
        self._after_id: Optional[str] = None
        self._offer_id: Optional[str] = None
        self._last_auto_save = time.monotonic()

    # Scheduling

    def start(self) -> None:
        self._offer_id = self._w.after(OFFER_DELAY_MS, self._offer_after_idle)
        self._after_id = self._w.after(TICK_MS, self._on_timer)

    def stop(self) -> None:
        for attr in ("_after_id", "_offer_id"):
            after_id = getattr(self, attr)
            if after_id is not None:
                try:
                    self._w.after_cancel(after_id)
                except tk.TclError:
                    pass
                setattr(self, attr, None)

    def shutdown(self) -> None:
        """Clean exit: nothing unsaved is left, so no copy should survive."""
        self.stop()
        self.store.close()

    def abandon(self) -> None:
        """The window is going away without a clean exit: leave the copies for next start."""
        self.stop()
        self.store.release()

    def _on_timer(self) -> None:
        self._after_id = None
        try:
            self.tick()
        except Exception:
            logger.exception("recovery tick failed")
        try:
            self._after_id = self._w.after(TICK_MS, self._on_timer)
        except tk.TclError:
            self._after_id = None

    # Periodic work

    def tick(self) -> None:
        self.write_copies()
        self._auto_save_if_due()
        self._w._session.save_if_changed()

    def write_copies(self) -> None:
        for tab_id, editor in list(self._w._editors.items()):
            if not self._w.tab_manager.is_modified(tab_id):
                self.forget(tab_id)
                continue
            text = editor.get_text()
            path = editor.filepath
            signature = hash((text, path, getattr(editor, "file_encoding", None)))
            if self._last.get(tab_id) == signature:
                continue
            stamp = getattr(editor, "disk_stamp", None)
            record = {
                "path": path,
                "text": text,
                "encoding": getattr(editor, "file_encoding", "utf-8"),
                "newline": getattr(editor, "file_newline", "\n"),
                "cookie": getattr(editor, "coding_cookie", None),
                "base_digest": stamp.digest if stamp else None,
            }
            try:
                self.store.write(tab_id, record)
            except OSError as e:
                if not self._failing:
                    logger.error("cannot write recovery copy for %s: %s", path or tab_id, e)
                self._failing = True
                continue
            if self._failing:
                logger.info("recovery copies are being written again")
            self._failing = False
            self._last[tab_id] = signature

    def forget(self, tab_id: str) -> None:
        """Drop the copy of a buffer that was saved, discarded or is clean again."""
        self._last.pop(tab_id, None)
        try:
            self.store.remove(tab_id)
        except OSError as e:
            logger.warning("could not remove recovery copy %s: %s", tab_id, e)

    def _auto_save_if_due(self) -> None:
        if not self._w.settings.get("auto_save", False):
            self._last_auto_save = time.monotonic()
            return
        interval = max(MIN_AUTO_SAVE_SECONDS, int(self._w.settings.get("auto_save_interval", 60)))
        if time.monotonic() - self._last_auto_save < interval:
            return
        self._last_auto_save = time.monotonic()
        for tab_id in self._w.tab_manager.get_modified_tabs():
            editor = self._w._editors.get(tab_id)
            if editor is None or not editor.filepath:
                continue
            status, _ = filestamp.compare(editor.filepath, getattr(editor, "disk_stamp", None))
            if status != SAME:
                continue  # changed or deleted on disk, or not tracked: never overwrite
            self._w._do_save(tab_id, editor.filepath, interactive=False)

    # Startup restore

    def _offer_after_idle(self) -> None:
        self._offer_id = None
        try:
            self.offer_restore()
        except Exception:
            logger.exception("could not offer recovery of unsaved work")

    def offer_restore(self) -> int:
        """Offer leftover copies from earlier runs; returns how many tabs were restored."""
        try:
            orphans = self.store.claim_orphans()
        except OSError as e:
            logger.error("cannot scan recovery directory: %s", e)
            return 0
        entries = [(o, rec) for o in orphans for _, rec in o.files]
        if not entries:
            return 0
        names = "\n".join(f"  {os.path.basename(r['path']) if r.get('path') else 'Untitled'}"
                          for _, r in entries)
        restore = messagebox.askyesno(
            "Recover Unsaved Work",
            f"IdleNext did not close cleanly last time. Unsaved changes were "
            f"found in {len(entries)} file(s):\n\n{names}\n\n"
            "Restore them as modified tabs? Choosing No deletes the recovered copies.")
        restored = 0
        if restore:
            for _, record in entries:
                try:
                    self._restore(record)
                    restored += 1
                except Exception:
                    logger.exception("could not restore a recovery copy; keeping it")
                    return restored  # keep every copy: nothing is discarded after a failure
            self.write_copies()  # new copies exist before the old ones go away
        for orphan in orphans:
            orphan.discard()
        return restored

    def _restore(self, record: dict) -> None:
        w = self._w
        path = record.get("path")
        tab_id = w._find_tab_for_path(path) if path else None
        if tab_id is None and path and os.path.isfile(path):
            w._open_file(path, quiet=True)
            tab_id = w._find_tab_for_path(path)
        if tab_id is None:
            w._new_file()
            tab_id = w.tab_manager.get_current_tab_id()
            if path:
                w._editors[tab_id].filepath = path
                w.tab_manager.set_tab_filepath(tab_id, path)
        editor = w._editors[tab_id]
        disk_text = editor._saved_text if path and os.path.isfile(path) else ""
        editor.file_encoding = record.get("encoding") or "utf-8"
        editor.file_newline = record.get("newline") or "\n"
        editor.coding_cookie = record.get("cookie")
        editor.set_text(record["text"])
        editor._saved_text = disk_text  # undoing back to the disk text is clean
        base = record.get("base_digest")
        current = getattr(editor, "disk_stamp", None)
        if base and (current is None or current.digest != base):
            # The file changed after the copy was taken: saving must ask first
            editor.disk_stamp = FileStamp(0, -1, base)
        editor.modified = True
        w.tab_manager.select_tab(tab_id)

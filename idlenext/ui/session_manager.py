"""Remember open tabs, the active tab and breakpoints per project."""

import logging
import os
from typing import Optional

from idlenext.core.project import Project
from idlenext.core.utils import get_config_dir

logger = logging.getLogger(__name__)


class SessionManager:
    """Saves and restores the editing session of one MainWindow.

    With a project open the session lives in that project's metadata file.
    Without one it lives in ``session.json`` in the config directory.
    Nothing is saved until the startup restore finished, so a half-started
    window can never overwrite the last good session.
    """

    def __init__(self, window) -> None:
        self._w = window
        self._loose: Optional[Project] = None
        self.ready = False
        self._last_saved: Optional[tuple] = None

    def _store(self) -> Project:
        if self._w.project is not None:
            return self._w.project
        if self._loose is None:
            self._loose = Project(metadata_file=get_config_dir() / "session.json")
        return self._loose

    def _snapshot(self, active_tab: Optional[str]) -> tuple:
        w = self._w
        paths = []
        for tab_id in w.tab_manager.get_all_tab_ids():
            path = w.tab_manager.get_tab_filepath(tab_id)
            if path:
                paths.append(path)
        active_tab = active_tab or w.tab_manager.get_current_tab_id()
        active = w.tab_manager.get_tab_filepath(active_tab) if active_tab else None
        breakpoints = w.breakpoint_manager.to_dict()
        return paths, active, breakpoints

    def save(self, active_tab: Optional[str] = None) -> None:
        """Write the current tabs and breakpoints to the store; never raises."""
        if not self.ready:
            return
        paths, active, breakpoints = self._snapshot(active_tab)
        store = self._store()
        store.set_open_files(paths)
        store.active_file = active
        store.set_breakpoint_state(breakpoints)
        try:
            store.save_metadata()
        except OSError as e:
            logger.error("Could not save session: %s", e)

    def save_if_changed(self) -> None:
        """Cheap periodic save so a crash does not lose the layout."""
        if not self.ready:
            return
        snap = self._snapshot(None)
        key = (tuple(snap[0]), snap[1], repr(snap[2]))
        if key != self._last_saved:
            self.save()
            self._last_saved = key

    def close_clean_file_tabs(self) -> None:
        """Close saved, unmodified file tabs of the project being left."""
        w = self._w
        for tab_id in list(w.tab_manager.get_all_tab_ids()):
            if w.tab_manager.get_tab_filepath(tab_id) and not w.tab_manager.is_modified(tab_id):
                w.tab_manager.remove_tab(tab_id)

    def restore(self) -> None:
        """Reopen the store's tabs and breakpoints; missing files are skipped quietly."""
        w = self._w
        store = self._store()
        # Breakpoints of tabs that stay open (modified ones) are kept
        kept = {p: v for p, v in w.breakpoint_manager.to_dict().items()
                if w._find_tab_for_path(p) is not None}
        state = store.get_breakpoint_state()
        state.update(kept)
        w.breakpoint_manager.from_dict(state)
        w._on_breakpoints_changed()
        for path in store.get_open_files():
            if not os.path.isfile(path) or not os.access(path, os.R_OK):
                logger.info("Session file no longer available: %s", path)
                continue
            try:
                w._open_file(path, quiet=True)
            except Exception:
                logger.exception("Could not restore tab for %s", path)
        active = store.active_file
        if active:
            tab_id = w._find_tab_for_path(active)
            if tab_id:
                w.tab_manager.select_tab(tab_id)
        self.ready = True
        self._last_saved = None

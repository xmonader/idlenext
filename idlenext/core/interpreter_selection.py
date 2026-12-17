"""Where the interpreter choice is stored and who hears about changes.

The choice lives with the project (``Project.python_interpreter``). With no
project open, or a project that has not chosen yet, the global default in the
settings applies. Both start as ``"auto"``.
"""

import dataclasses
from typing import Callable, Dict, List, Optional

from idlenext.core import interpreters as ip


class InterpreterSelection:
    def __init__(self, settings, get_project: Callable[[], Optional[object]]):
        self._settings = settings
        self._get_project = get_project
        self._listeners: List[Callable[[], None]] = []
        self._known_versions: Dict[str, tuple] = {}

    @property
    def project_root(self) -> Optional[str]:
        project = self._get_project()
        root = getattr(project, "root_path", None)
        return str(root) if root else None

    @property
    def choice(self) -> str:
        project = self._get_project()
        own = getattr(project, "python_interpreter", None) if project else None
        return own or self._settings.get("python_interpreter") or ip.AUTO

    def set_choice(self, value: str) -> None:
        """Store ``value`` ("auto" or an interpreter path) and tell listeners."""
        project = self._get_project()
        if project is not None and project.root_path:
            project.python_interpreter = value
            project.save_metadata()
        else:
            self._settings.set("python_interpreter", value)
        self.changed()

    def resolve(self) -> ip.Interpreter:
        """The interpreter to run user code with. May raise InterpreterMissing."""
        interp = ip.resolve(self.choice, self.project_root)
        known = self._known_versions.get(interp.path)
        shown = interp.version or ()
        if known and known[:len(shown)] == shown and len(known) > len(shown):
            interp = dataclasses.replace(interp, version=known)
        return interp

    def remember_version(self, path: str, version: tuple) -> None:
        """Record a version learned by running ``path`` (picker check or worker)."""
        self._known_versions[path] = tuple(version)

    def add_listener(self, callback: Callable[[], None]) -> None:
        self._listeners.append(callback)

    def changed(self) -> None:
        """Tell listeners the effective interpreter may be different now."""
        for callback in list(self._listeners):
            callback()

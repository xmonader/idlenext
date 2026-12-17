"""Project/workspace management for IdleNext."""

import copy
import hashlib
import json
import logging
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from idlenext.core.recovery import _try_lock, _unlock_fd
from idlenext.core.utils import atomic_write_text, get_config_dir, is_python_file

logger = logging.getLogger(__name__)

# Saves run on the Tk thread and hold the lock for milliseconds: waiting longer
# would freeze the window behind one that is stuck
_LOCK_WAIT_SECONDS = 0.5
_LOCK_POLL_SECONDS = 0.02
_Breakpoints = Dict[str, Dict[int, Dict[str, Any]]]


class Project:
    """Represents an IdleNext project/workspace.

    A project is simply a folder that may contain Python files.
    Project metadata is stored in ~/.idlenext/projects/{project_hash}.json
    """

    def __init__(self, root_path: Optional[Path] = None,
                 metadata_file: Optional[Path] = None):
        """Initialize a project.

        Args:
            root_path: Root directory of the project, or None for no project
            metadata_file: Store metadata here instead of under the project
                hash. Used for the "last session" when no folder is open.
        """
        self.root_path = Path(root_path) if root_path else None
        self._metadata_file = Path(metadata_file) if metadata_file else None
        self._open_files: List[str] = []
        self.active_file: Optional[str] = None
        # filepath -> line -> {"enabled": bool, "condition": Optional[str]}
        self._breakpoints: Dict[str, Dict[int, Dict[str, Any]]] = {}
        self._expanded_dirs: Set[str] = set()
        # Interpreter for user code: "auto", an interpreter path, or None
        # when the project has not chosen (the global default applies).
        self.python_interpreter: Optional[str] = None

        self._base = self._snapshot()  # what the file held when this window last read or wrote it
        if self.root_path or self._metadata_file:
            self._load_metadata()

    @property
    def name(self) -> str:
        """Get the project name (folder name)."""
        if self.root_path:
            return self.root_path.name
        return "Untitled"

    @property
    def metadata_path(self) -> Optional[Path]:
        """Get the path to the project metadata file."""
        if self._metadata_file:
            return self._metadata_file
        if not self.root_path:
            return None
        # Use a hash of the path to create a unique filename
        # (built-in hash() is salted per process, so it cannot be used here)
        path_hash = hashlib.sha256(str(self.root_path.resolve()).encode('utf-8')).hexdigest()[:16]
        return get_config_dir() / "projects" / f"{path_hash}.json"

    def _snapshot(self) -> Dict[str, Any]:
        """The fields a save may write, copied so later edits do not alter it."""
        return {
            "open_files": list(self._open_files),
            "active_file": self.active_file,
            "expanded_dirs": set(self._expanded_dirs),
            "breakpoints": copy.deepcopy(self._breakpoints),
            "python_interpreter": self.python_interpreter,
        }

    def _read_fields(self) -> Optional[Dict[str, Any]]:
        """Parse the metadata file; None when it is missing or unreadable.

        Reads files written by older versions too: breakpoints may be a plain
        list of line numbers or a list of {line, enabled, condition} objects.
        """
        if not self.metadata_path or not self.metadata_path.exists():
            return None
        try:
            with open(self.metadata_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            active = data.get("active_file")
            interpreter = data.get("python_interpreter")
            return {
                "open_files": [str(f) for f in data.get("open_files", [])],
                "expanded_dirs": {str(d) for d in data.get("expanded_dirs", [])},
                "active_file": str(active) if isinstance(active, str) else None,
                "breakpoints": self._parse_breakpoints(data.get("breakpoints", {})),
                "python_interpreter": (interpreter if isinstance(interpreter, str) and interpreter
                                       else None),
            }
        except (ValueError, TypeError, AttributeError, OSError) as e:
            # Corrupt or malformed metadata: it is treated as empty
            logger.warning("Ignoring unreadable project metadata %s: %s", self.metadata_path, e)
            return None

    def _load_metadata(self) -> None:
        """Load project metadata from disk."""
        fields = self._read_fields()
        if fields is None:
            return
        self._open_files = fields["open_files"]
        self._expanded_dirs = fields["expanded_dirs"]
        self.active_file = fields["active_file"]
        self._breakpoints = fields["breakpoints"]
        self.python_interpreter = fields["python_interpreter"]
        self._base = self._snapshot()

    @staticmethod
    def _parse_breakpoints(raw: Dict[str, Any]) -> Dict[str, Dict[int, Dict[str, Any]]]:
        result: Dict[str, Dict[int, Dict[str, Any]]] = {}
        for filepath, entries in raw.items():
            lines: Dict[int, Dict[str, Any]] = {}
            for entry in entries:
                if isinstance(entry, dict):
                    line = entry.get("line")
                    enabled = entry.get("enabled", True) is not False
                    condition = entry.get("condition")
                    condition = condition if isinstance(condition, str) and condition else None
                else:
                    line, enabled, condition = entry, True, None
                if isinstance(line, int) and not isinstance(line, bool) and line >= 1:
                    lines[line] = {"enabled": enabled, "condition": condition}
            if lines:
                result[str(filepath)] = lines
        return result

    @contextmanager
    def _file_lock(self):
        """Hold an exclusive lock on the metadata file's sibling lock file.

        Waits for another window's save to finish. Without OS locking support
        this does nothing. The lock file itself is left in place on purpose:
        removing it would let two windows lock different files.
        """
        lock_path = self.metadata_path.with_name(self.metadata_path.name + ".lock")
        deadline = time.monotonic() + _LOCK_WAIT_SECONDS
        fd = _try_lock(lock_path)
        while fd is None:
            if time.monotonic() >= deadline:
                raise TimeoutError(f"project metadata is locked by another window: {lock_path}")
            time.sleep(_LOCK_POLL_SECONDS)
            fd = _try_lock(lock_path)
        try:
            yield
        finally:
            _unlock_fd(fd)

    @staticmethod
    def _merge_breakpoints(base: _Breakpoints, mine: _Breakpoints,
                           disk: _Breakpoints) -> _Breakpoints:
        """Per file and line: this window's changes applied on top of what is on disk."""
        merged: _Breakpoints = {}
        for path in set(base) | set(mine) | set(disk):
            b, m, d = base.get(path, {}), mine.get(path, {}), disk.get(path, {})
            if m == b:
                lines = dict(d)  # this window did not touch the file
            else:
                lines = {n: bp for n, bp in d.items() if n not in b or n in m}
                for n, bp in m.items():
                    if b.get(n) != bp:
                        lines[n] = bp  # added here, or its condition or enabled state changed
            if lines:
                merged[path] = lines
        return merged

    def _merged_with(self, disk: Dict[str, Any]) -> Dict[str, Any]:
        """The file's content after applying only the fields this window changed."""
        base, mine = self._base, self._snapshot()
        out = dict(disk)
        for field in ("open_files", "active_file", "python_interpreter"):
            if mine[field] != base[field]:
                out[field] = mine[field]
        added = mine["expanded_dirs"] - base["expanded_dirs"]
        removed = base["expanded_dirs"] - mine["expanded_dirs"]
        out["expanded_dirs"] = (disk["expanded_dirs"] | added) - removed
        out["breakpoints"] = self._merge_breakpoints(
            base["breakpoints"], mine["breakpoints"], disk["breakpoints"])
        return out

    def save_metadata(self) -> None:
        """Save project metadata to disk.

        Another window may have saved the same project since this one loaded
        it. Under a lock the file is read again and only what this window
        changed since it loaded or last saved is written; the rest of the
        file stays as the other window left it. Unreadable or missing
        metadata does not block the save: this window's state is written.
        """
        if not self.metadata_path:
            return

        self.metadata_path.parent.mkdir(parents=True, exist_ok=True)
        with self._file_lock():
            disk = self._read_fields()
            fields = self._snapshot() if disk is None else self._merged_with(disk)
            data = {
                "root_path": str(self.root_path) if self.root_path else None,
                "open_files": fields["open_files"],
                "active_file": fields["active_file"],
                "expanded_dirs": sorted(fields["expanded_dirs"]),
                "breakpoints": {
                    path: [{"line": n, "enabled": bp["enabled"], "condition": bp["condition"]}
                           for n, bp in sorted(lines.items())]
                    for path, lines in fields["breakpoints"].items()},
                "python_interpreter": fields["python_interpreter"],
            }
            atomic_write_text(self.metadata_path, json.dumps(data, indent=2))
        self._base = self._snapshot()

    # Session state (open tabs and breakpoints as they were left)
    def set_open_files(self, files: List[str]) -> None:
        """Replace the list of open files (in tab order)."""
        self._open_files = list(dict.fromkeys(files))

    def get_breakpoint_state(self) -> Dict[str, List[Dict[str, Any]]]:
        """Breakpoints in the BreakpointManager.to_dict format."""
        return {
            path: [{"line": line, "enabled": bp["enabled"], "condition": bp["condition"]}
                   for line, bp in sorted(lines.items())]
            for path, lines in self._breakpoints.items()
        }

    def set_breakpoint_state(self, state: Dict[str, List[Dict[str, Any]]]) -> None:
        """Replace all breakpoints from the BreakpointManager.to_dict format."""
        self._breakpoints = self._parse_breakpoints(state)

    def get_files(self, include_hidden: bool = False) -> List[Path]:
        """Get all Python files in the project.

        Args:
            include_hidden: Whether to include hidden files/directories

        Returns:
            List of Python file paths
        """
        if not self.root_path:
            return []

        files = []
        for path in self.root_path.rglob("*.py"):
            # Skip hidden files/directories
            if not include_hidden:
                parts = path.relative_to(self.root_path).parts
                if any(part.startswith('.') for part in parts):
                    continue
                # Skip common non-source directories
                if any(part in ('__pycache__', 'venv', '.venv', 'node_modules',
                               '.git', '.hg', '.svn', 'build', 'dist')
                       or part.endswith('.egg-info')
                       for part in parts):
                    continue
            files.append(path)

        return sorted(files)

    def get_directory_tree(self, include_hidden: bool = False) -> Dict:
        """Get the directory tree structure.

        Returns a nested dict representing the file tree.
        """
        if not self.root_path:
            return {}

        def build_tree(directory: Path) -> Dict:
            tree = {"name": directory.name, "path": str(directory), "children": []}

            try:
                items = sorted(directory.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
            except PermissionError:
                return tree

            for item in items:
                # Skip hidden items
                if not include_hidden and item.name.startswith('.'):
                    continue
                # Skip common non-source directories
                if item.is_dir() and item.name in ('__pycache__', 'venv', '.venv',
                                                     'node_modules', 'build', 'dist'):
                    continue

                if item.is_dir():
                    tree["children"].append(build_tree(item))
                elif is_python_file(str(item)) or item.suffix in ('.txt', '.md', '.json', '.yaml', '.yml', '.toml'):
                    tree["children"].append({
                        "name": item.name,
                        "path": str(item),
                        "children": None  # None indicates it's a file
                    })

            return tree

        return build_tree(self.root_path)

    # Open files management
    def add_open_file(self, filepath: str) -> None:
        """Add a file to the open files list."""
        if filepath not in self._open_files:
            self._open_files.append(filepath)

    def remove_open_file(self, filepath: str) -> None:
        """Remove a file from the open files list."""
        if filepath in self._open_files:
            self._open_files.remove(filepath)

    def get_open_files(self) -> List[str]:
        """Get the list of open files."""
        return self._open_files.copy()

    # Expanded directories management
    def set_expanded(self, dirpath: str, expanded: bool) -> None:
        """Set whether a directory is expanded in the file tree."""
        if expanded:
            self._expanded_dirs.add(dirpath)
        else:
            self._expanded_dirs.discard(dirpath)

    def expanded_dirs(self) -> List[str]:
        """Directories saved as expanded, sorted."""
        return sorted(self._expanded_dirs)

    def is_expanded(self, dirpath: str) -> bool:
        """Check if a directory is expanded."""
        return dirpath in self._expanded_dirs

    # Breakpoint management
    def add_breakpoint(self, filepath: str, line: int) -> None:
        """Add a breakpoint."""
        self._breakpoints.setdefault(filepath, {}).setdefault(
            line, {"enabled": True, "condition": None})

    def remove_breakpoint(self, filepath: str, line: int) -> None:
        """Remove a breakpoint."""
        if filepath in self._breakpoints:
            self._breakpoints[filepath].pop(line, None)
            if not self._breakpoints[filepath]:
                del self._breakpoints[filepath]

    def toggle_breakpoint(self, filepath: str, line: int) -> bool:
        """Toggle a breakpoint, returning True if now set."""
        if self.has_breakpoint(filepath, line):
            self.remove_breakpoint(filepath, line)
            return False
        else:
            self.add_breakpoint(filepath, line)
            return True

    def has_breakpoint(self, filepath: str, line: int) -> bool:
        """Check if a breakpoint exists."""
        return line in self._breakpoints.get(filepath, {})

    def get_breakpoints(self, filepath: Optional[str] = None) -> Dict[str, Set[int]]:
        """Get breakpoint line numbers, optionally for a specific file."""
        if filepath:
            return {filepath: set(self._breakpoints.get(filepath, {}))}
        return {k: set(v) for k, v in self._breakpoints.items()}

    def clear_breakpoints(self, filepath: Optional[str] = None) -> None:
        """Clear breakpoints, optionally for a specific file."""
        if filepath:
            self._breakpoints.pop(filepath, None)
        else:
            self._breakpoints.clear()

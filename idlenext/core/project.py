"""Project/workspace management for IdleNext."""

import hashlib
import json
import logging
from pathlib import Path
from typing import Dict, List, Optional, Set

from idlenext.core.utils import atomic_write_text, get_config_dir, is_python_file

logger = logging.getLogger(__name__)


class Project:
    """Represents an IdleNext project/workspace.

    A project is simply a folder that may contain Python files.
    Project metadata is stored in ~/.idlenext/projects/{project_hash}.json
    """

    def __init__(self, root_path: Optional[Path] = None):
        """Initialize a project.

        Args:
            root_path: Root directory of the project, or None for no project
        """
        self.root_path = Path(root_path) if root_path else None
        self._open_files: List[str] = []
        self._breakpoints: Dict[str, Set[int]] = {}  # filepath -> set of line numbers
        self._expanded_dirs: Set[str] = set()

        if self.root_path:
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
        if not self.root_path:
            return None
        # Use a hash of the path to create a unique filename
        # (built-in hash() is salted per process, so it cannot be used here)
        path_hash = hashlib.sha256(str(self.root_path.resolve()).encode('utf-8')).hexdigest()[:16]
        return get_config_dir() / "projects" / f"{path_hash}.json"

    def _load_metadata(self) -> None:
        """Load project metadata from disk."""
        if not self.metadata_path or not self.metadata_path.exists():
            return

        try:
            with open(self.metadata_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            open_files = [str(f) for f in data.get("open_files", [])]
            expanded = {str(d) for d in data.get("expanded_dirs", [])}
            bp_data = data.get("breakpoints", {})
            breakpoints = {}
            for k, v in bp_data.items():
                lines = {n for n in v if isinstance(n, int) and not isinstance(n, bool)}
                if lines:
                    breakpoints[k] = lines
        except (ValueError, TypeError, AttributeError, OSError) as e:
            # Corrupt or malformed metadata: start with a clean project
            logger.warning("Ignoring unreadable project metadata %s: %s", self.metadata_path, e)
            return
        self._open_files = open_files
        self._expanded_dirs = expanded
        self._breakpoints = breakpoints

    def save_metadata(self) -> None:
        """Save project metadata to disk."""
        if not self.metadata_path:
            return

        self.metadata_path.parent.mkdir(parents=True, exist_ok=True)

        data = {
            "root_path": str(self.root_path),
            "open_files": self._open_files,
            "expanded_dirs": list(self._expanded_dirs),
            "breakpoints": {k: list(v) for k, v in self._breakpoints.items()},
        }

        atomic_write_text(self.metadata_path, json.dumps(data, indent=2))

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

    def is_expanded(self, dirpath: str) -> bool:
        """Check if a directory is expanded."""
        return dirpath in self._expanded_dirs

    # Breakpoint management
    def add_breakpoint(self, filepath: str, line: int) -> None:
        """Add a breakpoint."""
        if filepath not in self._breakpoints:
            self._breakpoints[filepath] = set()
        self._breakpoints[filepath].add(line)

    def remove_breakpoint(self, filepath: str, line: int) -> None:
        """Remove a breakpoint."""
        if filepath in self._breakpoints:
            self._breakpoints[filepath].discard(line)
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
        return filepath in self._breakpoints and line in self._breakpoints[filepath]

    def get_breakpoints(self, filepath: Optional[str] = None) -> Dict[str, Set[int]]:
        """Get breakpoints, optionally for a specific file."""
        if filepath:
            return {filepath: set(self._breakpoints.get(filepath, set()))}
        return {k: set(v) for k, v in self._breakpoints.items()}

    def clear_breakpoints(self, filepath: Optional[str] = None) -> None:
        """Clear breakpoints, optionally for a specific file."""
        if filepath:
            self._breakpoints.pop(filepath, None)
        else:
            self._breakpoints.clear()

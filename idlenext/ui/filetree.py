"""File tree sidebar widget."""

import os
from tkinter import ttk
from pathlib import Path
from typing import Optional, Callable, Dict


class FileTree(ttk.Frame):
    """File tree browser using ttk.Treeview."""

    def __init__(self, parent, on_file_select: Optional[Callable[[str], None]] = None,
                 **kwargs):
        super().__init__(parent, **kwargs)

        self._root_path: Optional[Path] = None
        self._on_file_select = on_file_select
        self._node_paths: Dict[str, str] = {}  # node_id -> filepath

        self._create_widgets()
        self._bind_events()

    def _create_widgets(self) -> None:
        """Create file tree widgets."""
        # Header with project name
        self.header = ttk.Label(self, text="No folder open", anchor="w",
                                 font=("Sans", 10, "bold"))
        self.header.pack(fill="x", padx=5, pady=5)

        # Treeview with scrollbar
        container = ttk.Frame(self)
        container.pack(fill="both", expand=True)

        self.tree = ttk.Treeview(container, show="tree", selectmode="browse")
        self.tree.pack(side="left", fill="both", expand=True)

        scrollbar = ttk.Scrollbar(container, orient="vertical",
                                   command=self.tree.yview)
        scrollbar.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=scrollbar.set)

        # Configure tags for different file types
        self.tree.tag_configure("folder", foreground="#0066cc")
        self.tree.tag_configure("python", foreground="#306998")
        self.tree.tag_configure("file", foreground="#666666")

    def _bind_events(self) -> None:
        """Bind tree events."""
        self.tree.bind("<Double-1>", self._on_double_click)
        self.tree.bind("<Return>", self._on_return)
        self.tree.bind("<<TreeviewOpen>>", self._on_expand)

    def set_root(self, path: str) -> None:
        """Set the root directory to display.

        Args:
            path: Root directory path
        """
        self._root_path = Path(path)
        self.header.configure(text=self._root_path.name)

        # Clear existing items
        self.tree.delete(*self.tree.get_children())
        self._node_paths.clear()

        # Populate tree
        self._populate_node("", self._root_path)

    @staticmethod
    def _safe_is_dir(path: Path) -> bool:
        try:
            return path.is_dir()
        except OSError:
            return False

    def _populate_node(self, parent: str, path: Path) -> None:
        """Populate a tree node with its children.

        Args:
            parent: Parent node ID ("" for root)
            path: Directory path to populate
        """
        try:
            items = sorted(path.iterdir(), key=lambda x: (not self._safe_is_dir(x), x.name.lower()))
        except OSError:
            # Permission denied, directory deleted/renamed since listing, etc.
            return

        for item in items:
            # Skip hidden files and common non-source directories
            if item.name.startswith('.'):
                continue
            try:
                is_dir = item.is_dir()
            except OSError:
                continue
            if is_dir and item.name in ('__pycache__', 'venv', '.venv',
                                                  'node_modules', 'build', 'dist',
                                                  '.git', '.hg', '.svn'):
                continue

            # Determine icon/tag
            if is_dir:
                tag = "folder"
                # Add dummy child for lazy loading
                node_id = self.tree.insert(parent, "end", text=f"📁 {item.name}",
                                            tags=(tag,), open=False)
                self.tree.insert(node_id, "end", text="")  # Dummy for expand arrow
            else:
                # Filter to relevant files
                suffix = item.suffix.lower()
                if suffix in ('.py', '.pyw', '.pyi'):
                    tag = "python"
                    icon = "🐍"
                elif suffix in ('.txt', '.md', '.rst'):
                    tag = "file"
                    icon = "📄"
                elif suffix in ('.json', '.yaml', '.yml', '.toml', '.ini', '.cfg'):
                    tag = "file"
                    icon = "⚙️"
                else:
                    continue  # Skip other files

                node_id = self.tree.insert(parent, "end", text=f"{icon} {item.name}",
                                            tags=(tag,))

            self._node_paths[node_id] = str(item)

    def _on_expand(self, event) -> None:
        """Handle node expansion for lazy loading."""
        node_id = self.tree.focus()
        if node_id:
            self._load_children(node_id)

    def _load_children(self, node_id: str) -> None:
        """Replace the lazy-loading placeholder of a folder node with its contents."""
        children = self.tree.get_children(node_id)
        if len(children) == 1 and self.tree.item(children[0], "text") == "":
            self.tree.delete(children[0])
            path = self._node_paths.get(node_id)
            if path:
                self._populate_node(node_id, Path(path))

    def _on_double_click(self, event) -> None:
        """Handle double-click to open file."""
        node_id = self.tree.identify_row(event.y)
        if not node_id:
            return

        path = self._node_paths.get(node_id)
        if path and os.path.isfile(path):
            if self._on_file_select:
                self._on_file_select(path)

    def _on_return(self, event) -> None:
        """Handle return key to open file."""
        node_id = self.tree.focus()
        if not node_id:
            return

        path = self._node_paths.get(node_id)
        if path:
            if os.path.isfile(path):
                if self._on_file_select:
                    self._on_file_select(path)
            elif os.path.isdir(path):
                # Toggle expansion
                if self.tree.item(node_id, "open"):
                    self.tree.item(node_id, open=False)
                else:
                    self.tree.item(node_id, open=True)

    def refresh(self) -> None:
        """Refresh the file tree."""
        if not self._root_path:
            return
        open_paths = {self._node_paths[n] for n in self._node_paths
                      if self.tree.item(n, "open")}
        selected = self.get_selected_path()
        self.set_root(str(self._root_path))
        self._restore_open(self.tree.get_children(), open_paths)
        if selected:
            self.select_file(selected)

    def _restore_open(self, nodes, open_paths) -> None:
        """Re-expand previously open folders (loading lazily) after a refresh."""
        for node in nodes:
            if self._node_paths.get(node) in open_paths:
                self._load_children(node)
                self.tree.item(node, open=True)
                self._restore_open(self.tree.get_children(node), open_paths)

    def get_selected_path(self) -> Optional[str]:
        """Get the currently selected path."""
        node_id = self.tree.focus()
        if node_id:
            return self._node_paths.get(node_id)
        return None

    def select_file(self, filepath: str) -> bool:
        """Select a file in the tree.

        Args:
            filepath: Path to select

        Returns:
            True if file was found and selected
        """
        for node_id, path in self._node_paths.items():
            if path == filepath:
                self.tree.selection_set(node_id)
                self.tree.focus(node_id)
                self.tree.see(node_id)
                return True
        return False

    @property
    def root_path(self) -> Optional[str]:
        """Get the root path."""
        return str(self._root_path) if self._root_path else None

"""File tree sidebar widget (the "Explorer")."""

import os
import tkinter as tk
from tkinter import ttk
from pathlib import Path
from typing import Callable, Dict, List, Optional

from idlenext.ui import design
from idlenext.ui.icons import (
    arc, frame, render_png, rrect, triangle,
)

_PYTHON_EXT = ('.py', '.pyw', '.pyi')
_TEXT_EXT = ('.txt', '.md', '.rst')
_CONFIG_EXT = ('.json', '.yaml', '.yml', '.toml', '.ini', '.cfg')
_SKIP_DIRS = ('__pycache__', 'venv', '.venv', 'node_modules', 'build', 'dist',
              '.git', '.hg', '.svn')


def _folder_shapes():
    return [(rrect(1, 4, 15, 14, 1.6), 1.0), (rrect(1, 2.2, 7, 6.5, 1.1), 1.0)]


def _file_shapes():
    outer = rrect(3, 1, 13, 15, 1.6)
    return [(outer, 0.16), (frame(outer, rrect(4, 2, 12, 14, 0.8)), 1.0),
            (rrect(5.5, 6, 10.5, 7.2, 0.5), 0.9), (rrect(5.5, 8.6, 10.5, 9.8, 0.5), 0.9),
            (rrect(5.5, 11.2, 8.5, 12.4, 0.5), 0.9)]


# Header icons are drawn on whole-pixel geometry (2px strokes centred on pixel
# edges, 1px frames on pixel edges) so straight edges stay crisp at 16px.
def _plus_shapes():
    return [(rrect(7, 3, 9, 13, 0.4), 1.0), (rrect(3, 7, 13, 9, 0.4), 1.0)]


def _refresh_shapes():
    return [(arc(8, 8, 4.8, 1.8, (292, 352)), 1.0),
            (triangle((13.6, 1.8), (13.6, 8.0), (7.8, 5.8)), 1.0)]


def _collapse_shapes():
    box = rrect(2, 2, 14, 14, 2.4)
    return [(frame(box, rrect(3, 3, 13, 13, 1.4)), 1.0),
            (rrect(5, 7, 11, 9, 0.3), 1.0)]


def file_kind(name: str) -> Optional[str]:
    """Icon/tag kind of a file name, or None when the file is not shown."""
    suffix = os.path.splitext(name)[1].lower()
    if suffix in _PYTHON_EXT:
        return "python"
    if suffix in _TEXT_EXT:
        return "text"
    if suffix in _CONFIG_EXT:
        return "config"
    return None


class FileTree(ttk.Frame):
    """Explorer: header with actions, project row, folder/file tree, empty state."""

    ICON_SIZE = 16

    def __init__(self, parent, on_file_select: Optional[Callable[[str], None]] = None,
                 on_open_folder: Optional[Callable[[], None]] = None,
                 on_new_file: Optional[Callable[[], None]] = None,
                 on_open_recent: Optional[Callable[[str], None]] = None,
                 **kwargs):
        kwargs.setdefault("style", "Sidebar.TFrame")
        super().__init__(parent, **kwargs)

        self._root_path: Optional[Path] = None
        self._on_file_select = on_file_select
        self._on_open_folder = on_open_folder
        self._on_new_file = on_new_file
        self._on_open_recent = on_open_recent
        self._recent: List[str] = []
        self._node_paths: Dict[str, str] = {}  # node_id -> filepath
        self._node_kind: Dict[str, str] = {}   # node_id -> folder|python|text|config
        self._icons: Dict[str, tk.PhotoImage] = {}
        self._hover: Optional[str] = None

        self._create_widgets()
        self._bind_events()
        self._apply_colors()
        self._toplevel = self.winfo_toplevel()
        self._appearance_bind = self._toplevel.bind(
            design.APPEARANCE_EVENT, self._on_appearance_changed, add="+")
        self.bind("<Destroy>", self._on_destroy, add="+")

    # --- construction -------------------------------------------------------

    def _create_widgets(self) -> None:
        sp = design.SP_2
        # Header: "Explorer" + right-aligned ghost icon buttons
        self.header_row = ttk.Frame(self, style="Sidebar.TFrame")
        self.header_row.configure(height=design.header_height(self))
        self.header_row.pack_propagate(False)
        self.header_row.pack(fill="x", padx=(design.SP_3, design.SP_1))
        self.title = ttk.Label(self.header_row, text="Explorer", style="SidebarHeading.TLabel")
        self.title.pack(side="left")
        self.actions = ttk.Frame(self.header_row, style="Sidebar.TFrame")
        self.actions.pack(side="right")
        self.btn_collapse = self._icon_button("collapse", self.collapse_all)
        self.btn_refresh = self._icon_button("refresh", self.refresh)
        self.btn_new = self._icon_button("plus", self._new_file_clicked)

        # Project name: subtle bold row
        self.header = ttk.Label(self, text="", anchor="w", style="ExplorerProject.TLabel")
        self.header.pack(fill="x", padx=design.SP_3, pady=(0, design.SP_1))

        # Tree
        self.container = ttk.Frame(self, style="Sidebar.TFrame")
        self.tree = ttk.Treeview(self.container, show="tree", selectmode="browse")
        self.tree.pack(side="left", fill="both", expand=True, padx=(sp // 2, 0))
        self.scrollbar = ttk.Scrollbar(self.container, orient="vertical",
                                       command=self.tree.yview)
        self.scrollbar.pack(side="right", fill="y", before=self.tree)
        self.tree.configure(yscrollcommand=self._on_yscroll)

        # Empty state (shown until a folder is set)
        self.empty = ttk.Frame(self, style="Sidebar.TFrame")
        inner = ttk.Frame(self.empty, style="Sidebar.TFrame")
        inner.place(relx=0.5, rely=0.4, anchor="center")
        self.empty_title = ttk.Label(inner, text="No folder open", style="ExplorerEmpty.TLabel")
        self.empty_title.pack(pady=(0, design.SP_2))
        self.open_button = ttk.Button(inner, text="Open folder\u2026", style="Accent.TButton",
                                      cursor="hand2", command=self._open_folder_clicked)
        self.open_button.pack(pady=(0, design.SP_2))
        self.empty_hint = ttk.Label(inner, text="Open a folder to browse its files.",
                                    style="ExplorerHint.TLabel", wraplength=170,
                                    justify="center")
        self.empty_hint.pack()
        self.empty.bind("<Configure>", self._fit_empty_hint)
        self.recent_frame = ttk.Frame(inner, style="Sidebar.TFrame")
        self.recent_frame.pack(pady=(design.SP_3, 0))
        self._show_empty(True)

    def _fit_empty_hint(self, event) -> None:
        """Keep the hint's wrap width tied to the sidebar width."""
        self.empty_hint.configure(wraplength=max(event.width - 2 * design.SP_4, 80))

    def _on_yscroll(self, lo: str, hi: str) -> None:
        """Drive the scrollbar and hide it while the whole tree fits."""
        self.scrollbar.set(lo, hi)
        if float(lo) <= 0.0 and float(hi) >= 1.0:
            self.scrollbar.pack_forget()
        elif not self.scrollbar.winfo_manager():
            self.scrollbar.pack(side="right", fill="y", before=self.tree)

    def _icon_button(self, kind: str, command: Callable[[], None]) -> ttk.Button:
        btn = ttk.Button(self.actions, style="SidebarGhost.TButton", cursor="hand2",
                         takefocus=False, command=command, padding=(4, 4), width=0)
        btn._icon_kind = kind  # type: ignore[attr-defined]
        btn.pack(side="left", padx=(0, 2))
        return btn

    def _bind_events(self) -> None:
        """Bind tree events."""
        self.tree.bind("<Double-1>", self._on_double_click)
        self.tree.bind("<Return>", self._on_return)
        self.tree.bind("<<TreeviewOpen>>", self._on_expand)
        self.tree.bind("<Motion>", self._on_motion)
        self.tree.bind("<Leave>", lambda e: self._set_hover(None))
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._set_hover(None))

    # --- theming ------------------------------------------------------------

    def _apply_colors(self) -> None:
        t = design.current(self)
        style = ttk.Style(self)
        style.configure("ExplorerProject.TLabel", background=t["sidebar_bg"],
                        foreground=t["text"], font=design.font(self, "ui_medium"))
        style.configure("ExplorerEmpty.TLabel", background=t["sidebar_bg"],
                        foreground=t["text_muted"], font=design.font(self, "ui"))
        style.configure("ExplorerHint.TLabel", background=t["sidebar_bg"],
                        foreground=t["text_muted"], font=design.font(self, "ui_small"))
        style.configure("ExplorerLink.TLabel", background=t["sidebar_bg"],
                        foreground=t["accent_text"], font=design.font(self, "ui_small"))

        colors = {"folder": t["warning"], "python": t["info"],
                  "text": t["text_muted"], "config": t["symbol_variable"]}
        shapes = {"folder": _folder_shapes(), "python": _file_shapes(),
                  "text": _file_shapes(), "config": _file_shapes()}
        self._icons = {k: render_png(self, shapes[k], self.ICON_SIZE, colors[k]) for k in colors}
        for node, kind in self._node_kind.items():
            if self.tree.exists(node):
                self.tree.item(node, image=self._icons[kind])
        glyphs = {"plus": _plus_shapes(), "refresh": _refresh_shapes(),
                  "collapse": _collapse_shapes()}
        self._action_icons = {k: render_png(self, v, 16, t["text_muted"]) for k, v in glyphs.items()}
        for btn in (self.btn_collapse, self.btn_refresh, self.btn_new):
            btn.configure(image=self._action_icons[btn._icon_kind])
        self.tree.tag_configure("hover", background=t["hover_bg"])
        self._rebuild_recent()

    def _on_appearance_changed(self, event=None) -> None:
        try:
            if self.winfo_exists():
                self._apply_colors()
        except tk.TclError:
            pass

    def _on_destroy(self, event) -> None:
        if event.widget is self:
            try:
                self._toplevel.unbind(design.APPEARANCE_EVENT, self._appearance_bind)
            except (tk.TclError, AttributeError):
                pass

    # --- hover --------------------------------------------------------------

    def _on_motion(self, event) -> None:
        self._set_hover(self.tree.identify_row(event.y) or None)

    def _set_hover(self, node: Optional[str]) -> None:
        if node == self._hover:
            return
        if self._hover and self.tree.exists(self._hover):
            tags = tuple(t for t in self.tree.item(self._hover, "tags") if t != "hover")
            self.tree.item(self._hover, tags=tags)
        self._hover = None
        if node and node not in self.tree.selection():
            self.tree.item(node, tags=tuple(self.tree.item(node, "tags")) + ("hover",))
            self._hover = node

    # --- empty state --------------------------------------------------------

    def _show_empty(self, empty: bool) -> None:
        if empty:
            self.container.pack_forget()
            self.header.pack_forget()
            self.empty.pack(fill="both", expand=True)
        else:
            self.empty.pack_forget()
            self.header.pack(fill="x", padx=design.SP_3, pady=(0, design.SP_1))
            self.container.pack(fill="both", expand=True)
        state = "disabled" if empty else "normal"
        self.btn_collapse.configure(state=state)
        self.btn_refresh.configure(state=state)

    @property
    def is_empty(self) -> bool:
        return self._root_path is None

    def set_recent_folders(self, folders: List[str]) -> None:
        """Folders offered as links in the empty state (existing directories only)."""
        self._recent = [f for f in folders if f and os.path.isdir(f)][:3]
        self._rebuild_recent()

    def _rebuild_recent(self) -> None:
        for child in self.recent_frame.winfo_children():
            child.destroy()
        for folder in getattr(self, "_recent", []):
            link = ttk.Label(self.recent_frame, text=os.path.basename(folder.rstrip(os.sep)) or folder,
                             style="ExplorerLink.TLabel", cursor="hand2")
            link.pack()
            link.bind("<Button-1>", lambda e, f=folder: self._open_recent_clicked(f))

    def _open_folder_clicked(self) -> None:
        if self._on_open_folder:
            self._on_open_folder()

    def _open_recent_clicked(self, folder: str) -> None:
        if self._on_open_recent:
            self._on_open_recent(folder)

    def _new_file_clicked(self) -> None:
        if self._on_new_file:
            self._on_new_file()

    # --- tree content -------------------------------------------------------

    def collapse_all(self) -> None:
        """Close every expanded folder."""
        def close(nodes):
            for n in nodes:
                if self.tree.item(n, "open"):
                    self.tree.item(n, open=False)
                close(self.tree.get_children(n))
        close(self.tree.get_children())

    def set_root(self, path: str) -> None:
        """Set the root directory to display.

        Args:
            path: Root directory path
        """
        self._root_path = Path(path)
        self.header.configure(text=self._root_path.name or str(self._root_path))
        self._show_empty(False)

        # Clear existing items
        self._hover = None
        self.tree.delete(*self.tree.get_children())
        self._node_paths.clear()
        self._node_kind.clear()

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
            if is_dir and item.name in _SKIP_DIRS:
                continue

            if is_dir:
                kind = "folder"
                node_id = self.tree.insert(parent, "end", text=f" {item.name}",
                                           image=self._icons[kind], open=False)
                self.tree.insert(node_id, "end", text="")  # Dummy for expand arrow
            else:
                kind = file_kind(item.name)
                if kind is None:
                    continue  # Skip other files
                node_id = self.tree.insert(parent, "end", text=f" {item.name}",
                                           image=self._icons[kind])

            self._node_paths[node_id] = str(item)
            self._node_kind[node_id] = kind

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

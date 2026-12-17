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
        self._dir_stamps: Dict[str, Optional[int]] = {}  # loaded dir -> mtime_ns when listed
        self._ops = None  # file operations behind the context menu (see set_operations)
        self._expansion_cb: Optional[Callable[[str, bool], None]] = None
        self._context_menu: Optional[tk.Menu] = None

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
        self.tree.bind("<<TreeviewClose>>", self._on_close)
        self.tree.bind("<Button-3>", self._on_right_click)
        self.tree.bind("<Menu>", self._on_menu_key)
        self.tree.bind("<Shift-F10>", self._on_menu_key)
        self.tree.bind("<F2>", self._on_f2)
        self.tree.bind("<Delete>", self._on_delete)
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
                    self._notify_expansion(self._node_paths.get(n), False)
                close(self.tree.get_children(n))
        close(self.tree.get_children())

    def set_expansion_callback(self, callback: Optional[Callable[[str, bool], None]]) -> None:
        """Call ``callback(path, expanded)`` when the user opens or closes a folder."""
        self._expansion_cb = callback

    def _notify_expansion(self, path: Optional[str], expanded: bool) -> None:
        if path and self._expansion_cb:
            self._expansion_cb(path, expanded)

    def set_root(self, path: str, expanded=None) -> None:
        """Set the root directory to display.

        Args:
            path: Root directory path
            expanded: Folder paths to show expanded (those that no longer exist are ignored)
        """
        self._root_path = Path(path)
        self.header.configure(text=self._root_path.name or str(self._root_path))
        self._show_empty(False)

        # Clear existing items
        self._hover = None
        self.tree.delete(*self.tree.get_children())
        self._node_paths.clear()
        self._node_kind.clear()
        self._dir_stamps.clear()

        # Populate tree
        self._populate_node("", self._root_path)
        if expanded:
            self._restore_open(self.tree.get_children(), set(expanded))

    @staticmethod
    def _safe_is_dir(path: Path) -> bool:
        try:
            return path.is_dir()
        except OSError:
            return False

    @staticmethod
    def _stamp(path) -> Optional[int]:
        """Modification time of a directory, which changes when entries are added or removed."""
        try:
            return os.stat(path).st_mtime_ns
        except OSError:
            return None

    def _populate_node(self, parent: str, path: Path) -> None:
        """Populate a tree node with its children.

        Args:
            parent: Parent node ID ("" for root)
            path: Directory path to populate
        """
        # Stamp before listing: a change made while listing shows up as a change later
        self._dir_stamps[str(path)] = self._stamp(path)
        entries = []
        try:
            with os.scandir(path) as it:
                for entry in it:
                    # Skip hidden files and common non-source directories
                    if entry.name.startswith('.'):
                        continue
                    try:
                        is_dir = entry.is_dir()
                    except OSError:
                        continue
                    if is_dir and entry.name in _SKIP_DIRS:
                        continue
                    entries.append((entry.name, entry.path, is_dir))
        except OSError:
            # Permission denied, directory deleted/renamed since listing, etc.
            return
        entries.sort(key=lambda e: (not e[2], e[0].lower()))

        for name, full, is_dir in entries:
            if is_dir:
                kind = "folder"
                node_id = self.tree.insert(parent, "end", text=f" {name}",
                                           image=self._icons[kind], open=False)
                self.tree.insert(node_id, "end", text="")  # Dummy for expand arrow
            else:
                kind = file_kind(name)
                if kind is None:
                    continue  # Skip other files
                node_id = self.tree.insert(parent, "end", text=f" {name}",
                                           image=self._icons[kind])

            self._node_paths[node_id] = full
            self._node_kind[node_id] = kind

    def _on_expand(self, event) -> None:
        """Handle node expansion for lazy loading."""
        node_id = self.tree.focus()
        if node_id:
            self._load_children(node_id)
            self._reload_if_stale(node_id)
            self._notify_expansion(self._node_paths.get(node_id), True)

    def _on_close(self, event) -> None:
        node_id = self.tree.focus()
        if node_id:
            self._notify_expansion(self._node_paths.get(node_id), False)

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
        """Re-list every loaded folder, keeping expanded folders, selection and scroll."""
        if self._root_path:
            self._reload_node("")

    def refresh_if_changed(self) -> bool:
        """Re-list only the visible folders whose modification time changed.

        One ``stat`` per open folder, so it is cheap enough to run whenever
        the window regains focus. Returns True when something was re-listed.
        """
        if not self._root_path:
            return False
        stale: List[str] = []
        self._collect_stale("", str(self._root_path), stale)
        for node in stale:
            self._reload_node(node)
        return bool(stale)

    def _collect_stale(self, node: str, path: str, stale: List[str]) -> None:
        if self._stamp(path) != self._dir_stamps.get(path):
            stale.append(node)
            return  # reloading it re-lists its open subfolders as well
        for child in self.tree.get_children(node):
            child_path = self._node_paths.get(child)
            if (child_path and self._node_kind.get(child) == "folder"
                    and self.tree.item(child, "open") and child_path in self._dir_stamps):
                self._collect_stale(child, child_path, stale)

    def _reload_if_stale(self, node: str) -> None:
        path = self._node_paths.get(node)
        if path in self._dir_stamps and self._stamp(path) != self._dir_stamps[path]:
            self._reload_node(node)

    def _reload_node(self, node: str) -> None:
        """Re-list ``node`` ("" for the root), keeping open folders, selection and scroll."""
        path = self._node_paths[node] if node else str(self._root_path)
        was_open = self._open_dirs_under(node)
        selected, top = self.selected_path(), self._top_path()
        self._hover = None
        children = self.tree.get_children(node)
        for child in children:
            self._forget_subtree(child)
        if children:
            self.tree.delete(*children)
        self._populate_node(node, Path(path))
        self._restore_open(self.tree.get_children(node), was_open)
        now_open = self._open_dirs_under(node)
        for gone in sorted(was_open - now_open):
            self._notify_expansion(gone, False)
        self._restore_view(selected, top)

    def _forget_subtree(self, node: str) -> None:
        for child in self.tree.get_children(node):
            self._forget_subtree(child)
        path = self._node_paths.pop(node, None)
        self._node_kind.pop(node, None)
        if path:
            self._dir_stamps.pop(path, None)

    def _open_dirs_under(self, node: str) -> set:
        found = set()
        for child in self.tree.get_children(node):
            if child in self._node_paths and self.tree.item(child, "open"):
                found.add(self._node_paths[child])
                found |= self._open_dirs_under(child)
        return found

    def _restore_open(self, nodes, open_paths) -> None:
        """Re-expand previously open folders (loading lazily) after a refresh."""
        for node in nodes:
            if self._node_paths.get(node) in open_paths:
                self._load_children(node)
                self.tree.item(node, open=True)
                self._restore_open(self.tree.get_children(node), open_paths)

    def _visible_nodes(self, parent: str = "") -> List[str]:
        rows: List[str] = []
        for child in self.tree.get_children(parent):
            rows.append(child)
            if self.tree.item(child, "open"):
                rows.extend(self._visible_nodes(child))
        return rows

    def _top_path(self) -> Optional[str]:
        """Path of the first row in view (the row at the top of the scrolled tree)."""
        rows = self._visible_nodes()
        if not rows:
            return None
        index = min(len(rows) - 1, round(self.tree.yview()[0] * len(rows)))
        return self._node_paths.get(rows[index])

    def _restore_view(self, selected: Optional[str], top: Optional[str]) -> None:
        """Put selection and scroll position back after the rows were rebuilt."""
        by_path = {p: n for n, p in self._node_paths.items()}
        if selected in by_path:
            self.tree.selection_set(by_path[selected])
            self.tree.focus(by_path[selected])
        rows = self._visible_nodes()
        if top in by_path and by_path[top] in rows:
            self.tree.update_idletasks()
            self.tree.yview_moveto(rows.index(by_path[top]) / len(rows))

    # --- context menu and file operations -----------------------------------

    def set_operations(self, ops) -> None:
        """Attach the object that creates, renames and trashes entries.

        It needs ``new_file(dir)``, ``new_folder(dir)``, ``rename(path)`` and
        ``trash(path)``. Without it those menu entries are disabled.
        """
        self._ops = ops

    def rename_paths(self, old: str, new: str) -> None:
        """Re-point rows at ``old`` (and below) to ``new`` before a refresh.

        Keeps renamed folders expanded and tells the expansion callback.
        """
        prefix = old + os.sep
        for node, path in list(self._node_paths.items()):
            if path == old or path.startswith(prefix):
                moved = new + path[len(old):]
                self._node_paths[node] = moved
                if path in self._dir_stamps:
                    self._dir_stamps[moved] = self._dir_stamps.pop(path)
                if self._node_kind.get(node) == "folder" and self.tree.item(node, "open"):
                    self._notify_expansion(path, False)
                    self._notify_expansion(moved, True)

    def selected_path(self) -> Optional[str]:
        selection = self.tree.selection()
        return self._node_paths.get(selection[0]) if selection else None

    def target_dir(self) -> Optional[str]:
        """Folder a new entry goes into: the selected folder, a file's folder, or the root."""
        path = self.selected_path()
        if path is None:
            return str(self._root_path) if self._root_path else None
        return path if os.path.isdir(path) else os.path.dirname(path)

    def copy_path(self, path: str) -> None:
        self.tree.clipboard_clear()
        self.tree.clipboard_append(path)

    def copy_relative_path(self, path: str) -> None:
        self.copy_path(os.path.relpath(path, str(self._root_path)))

    def reveal(self, path: str) -> bool:
        """Expand the folders above ``path`` and select it. False if it is not shown."""
        if not self._root_path:
            return False
        root = str(self._root_path)
        parts = os.path.relpath(os.path.dirname(path), root).split(os.sep)
        current = root
        for part in ([] if parts == ["."] else parts):
            current = os.path.join(current, part)
            node = next((n for n, p in self._node_paths.items() if p == current), None)
            if node is None:
                return False
            self._load_children(node)
            if not self.tree.item(node, "open"):
                self.tree.item(node, open=True)
                self._notify_expansion(current, True)
        return self.select_file(path)

    def _on_right_click(self, event) -> str:
        node = self.tree.identify_row(event.y)
        if node:
            self.tree.selection_set(node)
            self.tree.focus(node)
        else:
            self.tree.selection_set(())
        self.tree.focus_set()
        self.show_context_menu(event.x_root, event.y_root)
        return "break"

    def _on_menu_key(self, event) -> str:
        selection = self.tree.selection()
        box = self.tree.bbox(selection[0]) if selection else None
        x, y = (box[0] + 20, box[1] + box[3]) if box else (10, 10)
        self.show_context_menu(self.tree.winfo_rootx() + x, self.tree.winfo_rooty() + y)
        return "break"

    def _on_f2(self, event) -> str:
        path = self.selected_path()
        if path and self._ops:
            self._ops.rename(path)
        return "break"

    def _on_delete(self, event) -> str:
        path = self.selected_path()
        if path and self._ops:
            self._ops.trash(path)
        return "break"

    def show_context_menu(self, x_root: int, y_root: int) -> None:
        """Build the menu for the current selection and post it."""
        if self._context_menu is not None:
            self._context_menu.destroy()
        path, folder = self.selected_path(), self.target_dir()
        ops = self._ops
        can_create = "normal" if ops and folder else "disabled"
        can_modify = "normal" if ops and path else "disabled"
        can_copy = "normal" if path else "disabled"
        menu = tk.Menu(self.tree, tearoff=0)
        menu.add_command(label="New file", state=can_create,
                         command=lambda: ops.new_file(folder))
        menu.add_command(label="New folder", state=can_create,
                         command=lambda: ops.new_folder(folder))
        menu.add_separator()
        menu.add_command(label="Rename", accelerator="F2", state=can_modify,
                         command=lambda: ops.rename(path))
        menu.add_command(label="Move to trash", accelerator="Del", state=can_modify,
                         command=lambda: ops.trash(path))
        menu.add_separator()
        menu.add_command(label="Copy path", state=can_copy,
                         command=lambda: self.copy_path(path))
        menu.add_command(label="Copy relative path", state=can_copy,
                         command=lambda: self.copy_relative_path(path))
        menu.add_separator()
        menu.add_command(label="Refresh", command=self.refresh)
        self._context_menu = menu
        self._post_menu(menu, x_root, y_root)

    def _post_menu(self, menu: tk.Menu, x_root: int, y_root: int) -> None:
        try:
            menu.tk_popup(x_root, y_root)
        finally:
            menu.grab_release()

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

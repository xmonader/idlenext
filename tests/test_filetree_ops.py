"""Explorer tree: context menu, keys, state kept across refreshes, change detection."""

import os
import tkinter as tk
from types import SimpleNamespace

import pytest

from idlenext.ui.filetree import FileTree


@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    r.geometry("320x260+0+0")
    yield r
    r.destroy()


class FakeOps:
    """Records what the tree asks for; the real operations are tested elsewhere."""

    def __init__(self):
        self.calls = []

    def new_file(self, d):
        self.calls.append(("new_file", d))

    def new_folder(self, d):
        self.calls.append(("new_folder", d))

    def rename(self, p):
        self.calls.append(("rename", p))

    def trash(self, p):
        self.calls.append(("trash", p))


def make_tree(root, tmp_path, **kw):
    ft = FileTree(root, **kw)
    ft.pack(fill="both", expand=True)
    ft.set_root(str(tmp_path))
    root.update()
    return ft


def node_for(ft, path):
    return next(n for n, p in ft._node_paths.items() if p == str(path))


def click_at(ft, node):
    x, y, w, h = ft.tree.bbox(node)
    return SimpleNamespace(x=x + 5, y=y + h // 2, x_root=x + 5, y_root=y + h // 2)


@pytest.fixture
def posted(monkeypatch):
    """Capture context menus instead of grabbing the pointer."""
    seen = []
    monkeypatch.setattr(FileTree, "_post_menu",
                        lambda self, menu, x, y: seen.append(menu))
    return seen


def labels(menu):
    return [menu.entrycget(i, "label") for i in range(menu.index("end") + 1)
            if menu.type(i) == "command"]


def states(menu):
    return {menu.entrycget(i, "label"): str(menu.entrycget(i, "state"))
            for i in range(menu.index("end") + 1) if menu.type(i) == "command"}


@pytest.fixture
def project(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "m.py").write_text("")
    (tmp_path / "a.py").write_text("")
    return tmp_path


def test_right_click_on_file_selects_it_and_offers_all_actions(root, project, posted):
    ft = make_tree(root, project)
    ft.set_operations(FakeOps())
    node = node_for(ft, project / "a.py")
    ft._on_right_click(click_at(ft, node))
    assert ft.tree.selection() == (node,)
    assert labels(posted[-1]) == [
        "New file", "New folder", "Rename", "Move to trash",
        "Copy path", "Copy relative path", "Refresh"]
    assert set(states(posted[-1]).values()) == {"normal"}


def test_right_click_on_empty_space_clears_selection_and_targets_root(root, project, posted):
    ft = make_tree(root, project)
    ops = FakeOps()
    ft.set_operations(ops)
    ft.select_file(str(project / "a.py"))
    ft._on_right_click(SimpleNamespace(x=5, y=240, x_root=5, y_root=240))
    assert ft.tree.selection() == ()
    st = states(posted[-1])
    assert st["Rename"] == "disabled" and st["Move to trash"] == "disabled"
    assert st["Copy path"] == "disabled"
    assert st["New file"] == "normal" and st["Refresh"] == "normal"
    posted[-1].invoke(0)
    assert ops.calls == [("new_file", str(project))]


def test_new_file_target_is_the_folder_itself_or_the_files_folder(root, project, posted):
    ft = make_tree(root, project)
    ops = FakeOps()
    ft.set_operations(ops)
    ft._on_right_click(click_at(ft, node_for(ft, project / "pkg")))
    posted[-1].invoke(0)
    ft._load_children(node_for(ft, project / "pkg"))
    ft.tree.item(node_for(ft, project / "pkg"), open=True)
    root.update()
    ft._on_right_click(click_at(ft, node_for(ft, project / "pkg" / "m.py")))
    posted[-1].invoke(1)
    assert ops.calls == [("new_file", str(project / "pkg")),
                         ("new_folder", str(project / "pkg"))]


def test_menu_without_operations_only_offers_copy_and_refresh(root, project, posted):
    ft = make_tree(root, project)
    ft._on_right_click(click_at(ft, node_for(ft, project / "a.py")))
    st = states(posted[-1])
    assert st["New file"] == st["Rename"] == st["Move to trash"] == "disabled"
    assert st["Copy path"] == "normal"


def test_keyboard_menu_opens_at_the_selected_row(root, project, posted):
    ft = make_tree(root, project)
    ft.set_operations(FakeOps())
    ft.select_file(str(project / "a.py"))
    assert ft._on_menu_key(None) == "break"
    assert len(posted) == 1 and "Rename" in labels(posted[0])


def test_f2_and_delete_act_on_the_selection(root, project):
    ft = make_tree(root, project)
    ops = FakeOps()
    ft.set_operations(ops)
    assert ft._on_f2(None) == "break" and ft._on_delete(None) == "break"
    assert ops.calls == []  # nothing selected
    ft.select_file(str(project / "a.py"))
    ft._on_f2(None)
    ft._on_delete(None)
    assert ops.calls == [("rename", str(project / "a.py")), ("trash", str(project / "a.py"))]


def test_keys_are_bound_on_the_tree(root, project):
    ft = make_tree(root, project)
    for seq in ("<F2>", "<Delete>", "<Menu>", "<Shift-F10>", "<Button-3>"):
        assert ft.tree.bind(seq), seq


def test_copy_path_and_relative_path_use_the_clipboard(root, project):
    ft = make_tree(root, project)
    p = project / "pkg" / "m.py"
    ft.copy_path(str(p))
    assert root.clipboard_get() == str(p)
    ft.copy_relative_path(str(p))
    assert root.clipboard_get() == os.path.join("pkg", "m.py")


def many(tmp_path, n=60):
    (tmp_path / "sub").mkdir()
    for i in range(n):
        (tmp_path / f"f{i:03d}.py").write_text("")
        (tmp_path / "sub" / f"s{i:03d}.py").write_text("")


def test_refresh_keeps_expanded_selection_and_scroll(root, tmp_path):
    many(tmp_path)
    ft = make_tree(root, tmp_path)
    sub = node_for(ft, tmp_path / "sub")
    ft._load_children(sub)
    ft.tree.item(sub, open=True)
    root.update()
    ft.select_file(str(tmp_path / "sub" / "s010.py"))
    ft.tree.yview_moveto(0.5)
    root.update()
    top_before = ft._top_path()
    assert top_before is not None
    (tmp_path / "a_new.py").write_text("")  # shifts every row below it
    ft.refresh()
    root.update()
    assert ft._top_path() == top_before
    assert ft.tree.item(node_for(ft, tmp_path / "sub"), "open")
    assert ft.get_selected_path() == str(tmp_path / "sub" / "s010.py")
    assert ft.tree.selection() == (node_for(ft, tmp_path / "sub" / "s010.py"),)


def test_expansion_callback_reports_open_close_and_collapse_all(root, project):
    events = []
    ft = make_tree(root, project)
    ft.set_expansion_callback(lambda p, e: events.append((p, e)))
    pkg = node_for(ft, project / "pkg")
    ft.tree.focus(pkg)
    ft.tree.item(pkg, open=True)
    ft.tree.event_generate("<<TreeviewOpen>>")
    ft.tree.item(pkg, open=False)
    ft.tree.event_generate("<<TreeviewClose>>")
    ft.tree.item(pkg, open=True)
    ft.collapse_all()
    assert events == [(str(project / "pkg"), True), (str(project / "pkg"), False),
                      (str(project / "pkg"), False)]


def test_set_root_restores_given_expanded_folders(root, tmp_path):
    (tmp_path / "a" / "b").mkdir(parents=True)
    (tmp_path / "a" / "b" / "x.py").write_text("")
    (tmp_path / "c").mkdir()
    ft = FileTree(root)
    ft.set_root(str(tmp_path), expanded=[str(tmp_path / "a"), str(tmp_path / "a" / "b"),
                                         str(tmp_path / "gone")])
    assert ft.tree.item(node_for(ft, tmp_path / "a"), "open")
    assert ft.tree.item(node_for(ft, tmp_path / "a" / "b"), "open")
    assert not ft.tree.item(node_for(ft, tmp_path / "c"), "open")
    assert any(p.endswith("x.py") for p in ft._node_paths.values())


def test_refresh_if_changed_ignores_unchanged_folders(root, project, monkeypatch):
    ft = make_tree(root, project)
    calls = []
    real = ft._populate_node
    monkeypatch.setattr(ft, "_populate_node", lambda *a: calls.append(a) or real(*a))
    assert ft.refresh_if_changed() is False
    assert calls == []


def test_refresh_if_changed_picks_up_new_file_in_root_and_open_subfolder(root, project):
    ft = make_tree(root, project)
    pkg = node_for(ft, project / "pkg")
    ft._load_children(pkg)
    ft.tree.item(pkg, open=True)
    ft.select_file(str(project / "a.py"))
    ft.refresh_if_changed()  # record stamps after the user's own expand
    (project / "new_root.py").write_text("")
    (project / "pkg" / "new_sub.py").write_text("")
    os.utime(project, ns=(0, os.stat(project).st_mtime_ns + 5_000_000_000))
    os.utime(project / "pkg", ns=(0, os.stat(project / "pkg").st_mtime_ns + 5_000_000_000))
    assert ft.refresh_if_changed() is True
    paths = set(ft._node_paths.values())
    assert str(project / "new_root.py") in paths
    assert str(project / "pkg" / "new_sub.py") in paths
    assert ft.tree.item(node_for(ft, project / "pkg"), "open")
    assert ft.get_selected_path() == str(project / "a.py")
    assert ft.refresh_if_changed() is False


def test_refresh_if_changed_only_rebuilds_the_changed_folder(root, tmp_path, monkeypatch):
    (tmp_path / "x").mkdir()
    (tmp_path / "y").mkdir()
    (tmp_path / "x" / "a.py").write_text("")
    (tmp_path / "y" / "b.py").write_text("")
    ft = make_tree(root, tmp_path)
    for name in ("x", "y"):
        n = node_for(ft, tmp_path / name)
        ft._load_children(n)
        ft.tree.item(n, open=True)
    (tmp_path / "x" / "new.py").write_text("")
    os.utime(tmp_path / "x", ns=(0, os.stat(tmp_path / "x").st_mtime_ns + 5_000_000_000))
    listed = []
    real = ft._populate_node
    monkeypatch.setattr(ft, "_populate_node", lambda p, path: listed.append(str(path)) or real(p, path))
    assert ft.refresh_if_changed() is True
    assert listed == [str(tmp_path / "x")]


def test_collapsed_loaded_folder_is_reloaded_when_opened_after_a_change(root, project):
    ft = make_tree(root, project)
    pkg = node_for(ft, project / "pkg")
    ft._load_children(pkg)  # loaded, then collapsed
    (project / "pkg" / "later.py").write_text("")
    os.utime(project / "pkg", ns=(0, os.stat(project / "pkg").st_mtime_ns + 5_000_000_000))
    ft.tree.focus(pkg)
    ft.tree.item(pkg, open=True)
    ft.tree.event_generate("<<TreeviewOpen>>")
    assert str(project / "pkg" / "later.py") in ft._node_paths.values()


def test_vanished_selection_does_not_break_refresh(root, project):
    ft = make_tree(root, project)
    ft.select_file(str(project / "a.py"))
    os.remove(project / "a.py")
    ft.refresh()
    assert ft.get_selected_path() is None

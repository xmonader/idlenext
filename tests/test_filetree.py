import os
import shutil

import pytest


@pytest.fixture
def root():
    import tkinter as tk
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    r.withdraw()
    yield r
    r.destroy()


def names(ft, parent=""):
    return [ft.tree.item(n, "text") for n in ft.tree.get_children(parent)]


def test_missing_root_and_deleted_subdir_do_not_crash(root, tmp_path):
    from idlenext.ui.filetree import FileTree
    ft = FileTree(root)
    ft.set_root(str(tmp_path / "nope"))
    assert names(ft) == []
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "a.py").write_text("")
    ft.set_root(str(tmp_path))
    sub = ft.tree.get_children()[0]
    shutil.rmtree(tmp_path / "sub")
    ft._load_children(sub)  # lazy expand of vanished directory
    assert names(ft, sub) == []


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")
def test_unreadable_dir_ok(root, tmp_path):
    from idlenext.ui.filetree import FileTree
    d = tmp_path / "locked"
    d.mkdir()
    (d / "a.py").write_text("")
    d.chmod(0)
    try:
        ft = FileTree(root)
        ft.set_root(str(tmp_path))
        ft._load_children(ft.tree.get_children()[0])
    finally:
        d.chmod(0o755)


def test_refresh_keeps_expansion_and_picks_up_new_files(root, tmp_path):
    from idlenext.ui.filetree import FileTree
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "a.py").write_text("")
    ft = FileTree(root)
    ft.set_root(str(tmp_path))
    sub = ft.tree.get_children()[0]
    ft._load_children(sub)
    ft.tree.item(sub, open=True)
    (tmp_path / "sub" / "b.py").write_text("")
    ft.refresh()
    sub = ft.tree.get_children()[0]
    assert ft.tree.item(sub, "open")
    assert len(names(ft, sub)) == 2


def test_broken_symlink_ignored(root, tmp_path):
    from idlenext.ui.filetree import FileTree
    os.symlink(tmp_path / "gone", tmp_path / "x.py")
    (tmp_path / "ok.py").write_text("")
    ft = FileTree(root)
    ft.set_root(str(tmp_path))
    assert len(names(ft)) >= 1


# --- explorer UI --------------------------------------------------------------

@pytest.fixture
def themed(root):
    from idlenext.ui import design
    design.apply_appearance(root, "light")
    return root


def make_project(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "a.py").write_text("")
    (tmp_path / ".git").mkdir()
    (tmp_path / "notes.txt").write_text("")
    (tmp_path / "cfg.toml").write_text("")
    (tmp_path / "image.png").write_text("")
    return tmp_path


def test_empty_state_then_root_hides_it(themed, tmp_path):
    from idlenext.ui.filetree import FileTree
    opened = []
    ft = FileTree(themed, on_open_folder=lambda: opened.append(1))
    assert ft.is_empty and ft.empty.winfo_manager() == "pack"
    assert ft.empty_title.cget("text") == "No folder open"
    assert ft.open_button.cget("text") == "Open folder…"
    ft.open_button.invoke()
    assert opened == [1]
    ft.set_root(str(make_project(tmp_path)))
    assert not ft.is_empty
    assert ft.empty.winfo_manager() == "" and ft.container.winfo_manager() == "pack"
    assert ft.header.cget("text") == tmp_path.name


def test_recent_folders_link_opens_folder_and_skips_missing(themed, tmp_path):
    from idlenext.ui.filetree import FileTree
    got = []
    ft = FileTree(themed, on_open_recent=got.append)
    ft.set_recent_folders([str(tmp_path), str(tmp_path / "gone")])
    links = ft.recent_frame.winfo_children()
    assert len(links) == 1
    links[0].event_generate("<Button-1>")
    assert got == [str(tmp_path)]


def test_icons_by_type_and_noise_filtered(themed, tmp_path):
    from idlenext.ui.filetree import FileTree
    ft = FileTree(themed)
    ft.set_root(str(make_project(tmp_path)))
    kinds = {ft.tree.item(n, "text").strip(): ft._node_kind[n] for n in ft.tree.get_children()}
    assert kinds == {"pkg": "folder", "cfg.toml": "config", "notes.txt": "text"}
    imgs = {ft._node_kind[n]: str(ft.tree.item(n, "image")[0]) for n in ft.tree.get_children()}
    assert len(set(imgs.values())) == 3
    assert all(imgs.values())


def test_hover_tag_follows_pointer_but_not_selection(themed, tmp_path):
    from idlenext.ui.filetree import FileTree
    ft = FileTree(themed)
    ft.set_root(str(make_project(tmp_path)))
    a, b = ft.tree.get_children()[:2]
    ft._set_hover(a)
    assert "hover" in ft.tree.item(a, "tags")
    ft._set_hover(b)
    assert "hover" not in ft.tree.item(a, "tags") and "hover" in ft.tree.item(b, "tags")
    ft._set_hover(None)
    assert "hover" not in ft.tree.item(b, "tags")
    ft.tree.selection_set(a)
    ft._set_hover(a)
    assert "hover" not in ft.tree.item(a, "tags")


def test_collapse_all_closes_nested_folders(themed, tmp_path):
    from idlenext.ui.filetree import FileTree
    (tmp_path / "x" / "y").mkdir(parents=True)
    (tmp_path / "x" / "y" / "z.py").write_text("")
    ft = FileTree(themed)
    ft.set_root(str(tmp_path))
    x = ft.tree.get_children()[0]
    ft._load_children(x)
    ft.tree.item(x, open=True)
    y = ft.tree.get_children(x)[0]
    ft._load_children(y)
    ft.tree.item(y, open=True)
    ft.collapse_all()
    assert not ft.tree.item(x, "open") and not ft.tree.item(y, "open")


def test_action_buttons_call_back_and_refresh_disabled_when_empty(themed, tmp_path):
    from idlenext.ui.filetree import FileTree
    calls = []
    ft = FileTree(themed, on_new_file=lambda: calls.append("new"))
    assert "disabled" in ft.btn_refresh.state()
    ft.btn_new.invoke()
    ft.set_root(str(make_project(tmp_path)))
    assert "disabled" not in ft.btn_refresh.state()
    assert calls == ["new"]


def test_theme_switch_recolours_icons_and_tags(themed, tmp_path):
    from idlenext.ui import design
    from idlenext.ui.filetree import FileTree
    ft = FileTree(themed)
    ft.set_root(str(make_project(tmp_path)))
    node = ft.tree.get_children()[0]
    before = str(ft.tree.item(node, "image")[0])
    hover_before = ft.tree.tag_configure("hover", "background")
    design.apply_appearance(themed, "dark")
    themed.update()
    assert str(ft.tree.item(node, "image")[0]) != before
    assert ft.tree.tag_configure("hover", "background") != hover_before
    assert str(ft.tree.tag_configure("hover", "background")) == design.current(ft)["hover_bg"]


def test_empty_hint_is_short_and_wraps_to_sidebar_width(themed):
    from idlenext.ui.filetree import FileTree
    ft = FileTree(themed)
    themed.geometry("300x300")
    themed.deiconify()
    ft.pack(fill="both", expand=True)
    themed.update()
    assert ft.empty_hint.cget("text") == "Open a folder to browse its files."
    assert int(str(ft.empty_hint.cget("wraplength"))) == ft.empty.winfo_width() - 2 * 16

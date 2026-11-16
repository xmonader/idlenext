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

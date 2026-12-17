"""Explorer file operations driven through a real MainWindow and real files."""

import os
import tkinter as tk
from tkinter import messagebox
from types import SimpleNamespace

import pytest

from idlenext.core import trash
from idlenext.core.settings import Settings
from idlenext.ui import explorer_ops
from idlenext.ui.main_window import MainWindow


@pytest.fixture
def env(tmp_path, monkeypatch):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.geometry("900x600+0+0")
    project = tmp_path / "proj"
    project.mkdir()
    win = MainWindow(root, Settings(tmp_path / "settings.json"))
    msgs = []
    monkeypatch.setattr(messagebox, "showwarning", lambda *a, **k: msgs.append(("warn", a[1])))
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **k: msgs.append(("error", a[1])))
    win.msgs = msgs
    win.project_dir = project
    win.asked = []  # (title, text) of confirmations
    win.answer = True
    monkeypatch.setattr(messagebox, "askyesno",
                        lambda title, text, **k: win.asked.append((title, text)) or win.answer)
    win.names = []

    def scripted(parent, title, label, initial="", validate=None, error=""):
        win.last_prompt = (title, label, initial)
        return win.names.pop(0) if win.names else None

    monkeypatch.setattr(explorer_ops, "ask_name", scripted)
    yield root, win
    try:
        win.shell.shutdown()
        root.destroy()
    except tk.TclError:
        pass


def open_project(win, files=None):
    for rel, text in (files or {}).items():
        p = win.project_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    win._set_project(str(win.project_dir))
    win.update()


def open_tab(win, rel):
    win._open_file(str(win.project_dir / rel))
    tab_id = win.tab_manager.get_current_tab_id()
    return tab_id, win._editors[tab_id]


def type_into(win, tab_id, editor, text):
    editor.text.insert("end", text)
    editor.modified = True
    win.tab_manager.set_modified(tab_id, True)


def errors(win):
    return [m for kind, m in win.msgs if kind == "error"]


def tree_paths(win):
    return set(win.filetree._node_paths.values())


# --- safety net for every test in this module ---------------------------------

def test_trash_used_by_these_tests_is_under_the_temporary_home():
    assert os.path.realpath(trash.home_trash_dir()).startswith(
        os.path.realpath(os.environ["HOME"]) + os.sep)
    assert os.environ["XDG_DATA_HOME"].startswith(os.environ["HOME"])


# --- wiring -----------------------------------------------------------------------

def test_menu_operations_are_wired_to_the_window(env):
    _, win = env
    assert win.filetree._ops is win.explorer_ops


# --- new file / new folder ------------------------------------------------------------

def test_new_file_is_created_selected_and_opened(env):
    _, win = env
    open_project(win, {"a.py": ""})
    win.names = ["fresh.py"]
    win.explorer_ops.new_file(str(win.project_dir))
    path = win.project_dir / "fresh.py"
    assert path.exists() and path.read_text() == ""
    assert win.tab_manager.get_tab_filepath(win.tab_manager.get_current_tab_id()) == str(path)
    assert win.filetree.selected_path() == str(path)


def test_new_file_in_collapsed_folder_expands_it(env):
    _, win = env
    open_project(win, {"pkg/m.py": ""})
    win.names = ["n.py"]
    win.explorer_ops.new_file(str(win.project_dir / "pkg"))
    assert win.filetree.selected_path() == str(win.project_dir / "pkg" / "n.py")
    assert win.project.is_expanded(str(win.project_dir / "pkg"))


def test_new_file_never_overwrites_and_asks_again(env):
    _, win = env
    open_project(win, {"a.py": "keep"})
    win.names = ["a.py", "b.py"]
    win.explorer_ops.new_file(str(win.project_dir))
    assert (win.project_dir / "a.py").read_text() == "keep"
    assert (win.project_dir / "b.py").exists()
    assert any("already exists" in m for m in errors(win))


@pytest.mark.parametrize("bad", ["", ".", "..", "x/y", "x\0y"])
def test_new_file_rejects_bad_names_then_accepts_good_one(env, bad):
    _, win = env
    open_project(win)
    win.names = [bad, "ok.py"]
    win.explorer_ops.new_file(str(win.project_dir))
    assert errors(win) and (win.project_dir / "ok.py").exists()
    assert sorted(os.listdir(win.project_dir)) == ["ok.py"]


def test_name_with_trailing_dot_asks_for_confirmation(env):
    _, win = env
    open_project(win)
    win.answer = False
    win.names = ["x.", "y.py"]
    win.explorer_ops.new_file(str(win.project_dir))
    assert "ends in a space or a dot" in win.asked[0][1] or "space or a dot" in win.asked[0][1]
    assert sorted(os.listdir(win.project_dir)) == ["y.py"]
    win.answer = True
    win.names = ["z."]
    win.explorer_ops.new_folder(str(win.project_dir))
    assert (win.project_dir / "z.").is_dir()


def test_new_file_cancel_changes_nothing(env):
    _, win = env
    open_project(win)
    win.explorer_ops.new_file(str(win.project_dir))
    assert os.listdir(win.project_dir) == []


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")
def test_new_file_in_readonly_folder_shows_permission_message(env):
    _, win = env
    open_project(win, {"ro/a.py": ""})
    ro = win.project_dir / "ro"
    ro.chmod(0o555)
    try:
        win.names = ["b.py"]
        win.explorer_ops.new_file(str(ro))
    finally:
        ro.chmod(0o755)
    assert any("Permission denied" in m for m in errors(win))


def test_new_folder_is_created_and_selected(env):
    _, win = env
    open_project(win, {"a.py": ""})
    win.names = ["sub"]
    win.explorer_ops.new_folder(str(win.project_dir))
    assert (win.project_dir / "sub").is_dir()
    assert win.filetree.selected_path() == str(win.project_dir / "sub")


# --- rename ---------------------------------------------------------------------------

def test_rename_clean_open_file_updates_tab_title_and_tree(env):
    _, win = env
    open_project(win, {"a.py": "x = 1\n"})
    tab_id, editor = open_tab(win, "a.py")
    win.names = ["b.py"]
    win.explorer_ops.rename(str(win.project_dir / "a.py"))
    new = str(win.project_dir / "b.py")
    assert not (win.project_dir / "a.py").exists() and os.path.exists(new)
    assert editor.filepath == new
    assert win.tab_manager.get_tab_filepath(tab_id) == new
    assert win.tab_manager._titles[tab_id] == "b.py"
    assert new in tree_paths(win) and str(win.project_dir / "a.py") not in tree_paths(win)
    assert win.filetree.selected_path() == new
    assert win._find_tab_for_path(new) == tab_id


def test_rename_keeps_unsaved_edits_and_does_not_prompt_changed_on_disk(env):
    _, win = env
    open_project(win, {"a.py": "x = 1\n"})
    tab_id, editor = open_tab(win, "a.py")
    type_into(win, tab_id, editor, "y = 2\n")
    win.names = ["b.py"]
    win.explorer_ops.rename(str(win.project_dir / "a.py"))
    win._guard.check_all()
    win.update()
    assert win.msgs == []
    assert win.tab_manager.is_modified(tab_id)
    assert editor.get_text().endswith("y = 2\n")
    assert (win.project_dir / "b.py").read_text() == "x = 1\n"  # disk untouched
    assert win._do_save(tab_id, editor.filepath)  # saves to the new name, no conflict prompt
    assert (win.project_dir / "b.py").read_text().endswith("y = 2\n")
    assert not (win.project_dir / "a.py").exists()
    assert win.msgs == []


def test_rename_clean_tab_is_not_reloaded_or_marked_changed(env):
    _, win = env
    open_project(win, {"a.py": "x = 1\n"})
    tab_id, editor = open_tab(win, "a.py")
    stamp = editor.disk_stamp
    win.names = ["b.py"]
    win.explorer_ops.rename(str(win.project_dir / "a.py"))
    win._guard.check_all()
    assert win.msgs == [] and not win.tab_manager.is_modified(tab_id)
    assert editor.disk_stamp == stamp


def test_rename_folder_updates_every_tab_breakpoint_recent_and_session(env):
    _, win = env
    open_project(win, {"pkg/a.py": "1\n", "pkg/sub/b.py": "2\n", "other.py": "3\n"})
    ta, ea = open_tab(win, "pkg/a.py")
    tb, eb = open_tab(win, "pkg/sub/b.py")
    to, eo = open_tab(win, "other.py")
    old_a = str(win.project_dir / "pkg" / "a.py")
    win.breakpoint_manager.add(old_a, 1)
    win.names = ["lib"]
    win.explorer_ops.rename(str(win.project_dir / "pkg"))
    lib = win.project_dir / "lib"
    assert ea.filepath == str(lib / "a.py") and eb.filepath == str(lib / "sub" / "b.py")
    assert eo.filepath == str(win.project_dir / "other.py")
    assert win.tab_manager._titles[ta] == "a.py"
    assert win.breakpoint_manager.has(str(lib / "a.py"), 1)
    assert not win.breakpoint_manager.has(old_a, 1)
    recent = win.settings.get_recent_files()
    assert str(lib / "a.py") in recent and old_a not in recent
    win._session.save()
    assert str(lib / "sub" / "b.py") in win.project.get_open_files()
    win._guard.check_all()
    assert win.msgs == []


def test_rename_expanded_folder_stays_expanded_in_tree_and_project(env):
    _, win = env
    open_project(win, {"pkg/a.py": ""})
    win.filetree.reveal(str(win.project_dir / "pkg" / "a.py"))
    assert win.project.is_expanded(str(win.project_dir / "pkg"))
    win.names = ["lib"]
    win.explorer_ops.rename(str(win.project_dir / "pkg"))
    lib = str(win.project_dir / "lib")
    assert win.project.is_expanded(lib) and not win.project.is_expanded(
        str(win.project_dir / "pkg"))
    node = next(n for n, p in win.filetree._node_paths.items() if p == lib)
    assert win.filetree.tree.item(node, "open")


def test_rename_refuses_existing_target_and_keeps_both(env):
    _, win = env
    open_project(win, {"a.py": "A", "b.py": "B"})
    win.names = ["b.py", None]
    win.explorer_ops.rename(str(win.project_dir / "a.py"))
    assert (win.project_dir / "a.py").read_text() == "A"
    assert (win.project_dir / "b.py").read_text() == "B"
    assert any("already exists" in m for m in errors(win))


def test_rename_same_name_or_cancel_is_a_no_op(env):
    _, win = env
    open_project(win, {"a.py": "A"})
    win.names = ["a.py"]
    win.explorer_ops.rename(str(win.project_dir / "a.py"))
    win.explorer_ops.rename(str(win.project_dir / "a.py"))
    assert (win.project_dir / "a.py").read_text() == "A" and win.msgs == []
    assert win.last_prompt[2] == "a.py"


def test_rename_refuses_project_root_and_outside_items(env, tmp_path):
    _, win = env
    open_project(win, {"a.py": ""})
    outside = tmp_path / "outside.py"
    outside.write_text("")
    win.names = ["zzz"]
    win.explorer_ops.rename(str(win.project_dir))
    win.explorer_ops.rename(str(outside))
    assert outside.exists() and win.project_dir.exists()
    assert len(errors(win)) == 2


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")
def test_rename_in_readonly_folder_shows_permission_message(env):
    _, win = env
    open_project(win, {"ro/a.py": ""})
    ro = win.project_dir / "ro"
    ro.chmod(0o555)
    try:
        win.names = ["b.py"]
        win.explorer_ops.rename(str(ro / "a.py"))
    finally:
        ro.chmod(0o755)
    assert any("Permission denied" in m for m in errors(win))
    assert (ro / "a.py").exists()


# --- move to trash ----------------------------------------------------------------------

def trashed(name):
    return os.path.join(trash.home_trash_dir(), "files", name)


def test_trash_asks_naming_the_item_and_declining_changes_nothing(env):
    _, win = env
    open_project(win, {"a.py": "A"})
    win.answer = False
    win.explorer_ops.trash(str(win.project_dir / "a.py"))
    assert win.asked and '"a.py"' in win.asked[0][1]
    assert (win.project_dir / "a.py").exists()


def test_trash_file_goes_to_trash_and_closes_clean_tab(env):
    _, win = env
    open_project(win, {"a.py": "A", "b.py": "B"})
    tab_id, _editor = open_tab(win, "a.py")
    win.explorer_ops.trash(str(win.project_dir / "a.py"))
    assert not (win.project_dir / "a.py").exists()
    assert open(trashed("a.py")).read() == "A"
    assert tab_id not in win.tab_manager.get_all_tab_ids()
    assert str(win.project_dir / "a.py") not in tree_paths(win)
    win._guard.check_all()
    assert win.msgs == []


def test_trash_folder_confirmation_counts_items(env):
    _, win = env
    open_project(win, {"pkg/a.py": "", "pkg/sub/b.py": ""})
    win.explorer_ops.trash(str(win.project_dir / "pkg"))
    assert "3 items" in win.asked[0][1] and '"pkg"' in win.asked[0][1]
    assert os.path.isdir(trashed("pkg"))


def test_trash_keeps_tab_with_unsaved_edits_open_and_says_so(env):
    _, win = env
    open_project(win, {"a.py": "A\n"})
    tab_id, editor = open_tab(win, "a.py")
    type_into(win, tab_id, editor, "more\n")
    win.explorer_ops.trash(str(win.project_dir / "a.py"))
    assert "unsaved edits" in win.asked[0][1] and "a.py" in win.asked[0][1]
    assert tab_id in win.tab_manager.get_all_tab_ids()
    assert win.tab_manager.is_modified(tab_id)
    assert editor.get_text().endswith("more\n")
    assert not (win.project_dir / "a.py").exists()
    win._guard.check_all()
    win.update()
    assert win.msgs == []  # no "deleted on disk" notice for a tab the user was told about
    assert win.tab_manager.is_modified(tab_id)


def test_trash_folder_closes_clean_tabs_and_keeps_dirty_ones(env):
    _, win = env
    open_project(win, {"pkg/a.py": "A\n", "pkg/b.py": "B\n"})
    ta, _ea = open_tab(win, "pkg/a.py")
    tb, eb = open_tab(win, "pkg/b.py")
    type_into(win, tb, eb, "edit\n")
    win.breakpoint_manager.add(str(win.project_dir / "pkg" / "a.py"), 1)
    win.explorer_ops.trash(str(win.project_dir / "pkg"))
    ids = win.tab_manager.get_all_tab_ids()
    assert ta not in ids and tb in ids
    assert not win.breakpoint_manager.get_all().get(str(win.project_dir / "pkg" / "a.py"))


def test_trash_symlink_moves_the_link_and_not_its_target(env, tmp_path):
    _, win = env
    open_project(win, {"real/keep.py": "keep"})
    os.symlink(win.project_dir / "real", win.project_dir / "lnk")
    win.explorer_ops.trash(str(win.project_dir / "lnk"))
    assert "link" in win.asked[0][1]
    assert os.path.islink(trashed("lnk"))
    assert (win.project_dir / "real" / "keep.py").read_text() == "keep"


def test_trash_refuses_project_root_and_outside_items(env, tmp_path):
    _, win = env
    open_project(win, {"a.py": ""})
    outside = tmp_path / "outside.py"
    outside.write_text("")
    win.explorer_ops.trash(str(win.project_dir))
    win.explorer_ops.trash(str(outside))
    win.explorer_ops.trash(str(win.project_dir / ".." / "outside.py"))
    assert outside.exists() and win.project_dir.exists()
    assert win.asked == [] and len(errors(win)) == 3


def test_trash_refuses_when_not_a_freedesktop_platform_and_deletes_nothing(env, monkeypatch):
    _, win = env
    open_project(win, {"a.py": "A"})
    monkeypatch.setattr(trash, "supported", lambda: False)
    tab_id, _e = open_tab(win, "a.py")
    win.explorer_ops.trash(str(win.project_dir / "a.py"))
    assert (win.project_dir / "a.py").read_text() == "A"
    assert any("not supported" in m for m in errors(win))
    assert tab_id in win.tab_manager.get_all_tab_ids()


def test_trash_failure_leaves_file_and_tab(env, monkeypatch):
    _, win = env
    open_project(win, {"a.py": "A"})
    tab_id, _e = open_tab(win, "a.py")

    def fail(path):
        raise trash.TrashError("Permission denied: cannot move \"a.py\" to the trash.")

    monkeypatch.setattr(trash, "trash", fail)
    win.explorer_ops.trash(str(win.project_dir / "a.py"))
    assert (win.project_dir / "a.py").exists()
    assert tab_id in win.tab_manager.get_all_tab_ids()
    assert any("Permission denied" in m for m in errors(win))


# --- expanded folders per project and focus refresh --------------------------------------

def test_expanded_folders_are_saved_per_project_and_restored(env):
    _, win = env
    open_project(win, {"pkg/a.py": "", "other/b.py": ""})
    pkg = str(win.project_dir / "pkg")
    node = next(n for n, p in win.filetree._node_paths.items() if p == pkg)
    win.filetree.tree.focus(node)
    win.filetree.tree.item(node, open=True)
    win.filetree.tree.event_generate("<<TreeviewOpen>>")
    assert win.project.is_expanded(pkg)
    win.project.save_metadata()
    win._set_project(str(win.project_dir))  # same project again: state comes from disk
    node = next(n for n, p in win.filetree._node_paths.items() if p == pkg)
    assert win.filetree.tree.item(node, "open")
    other = next(n for n, p in win.filetree._node_paths.items()
                 if p == str(win.project_dir / "other"))
    assert not win.filetree.tree.item(other, "open")


def test_vanished_expanded_folder_is_ignored_when_restoring(env):
    _, win = env
    open_project(win, {"pkg/a.py": ""})
    win.project.set_expanded(str(win.project_dir / "gone"), True)
    win._set_project(str(win.project_dir))
    assert win.explorer_ops.saved_expanded() == []
    assert all(not p.endswith("gone") for p in tree_paths(win))


def test_window_focus_picks_up_files_added_by_another_program(env):
    root, win = env
    open_project(win, {"a.py": ""})
    (win.project_dir / "outside_change.py").write_text("")
    st = os.stat(win.project_dir)
    os.utime(win.project_dir, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    win._on_app_focus(SimpleNamespace(widget=win.parent))
    win.update()
    assert str(win.project_dir / "outside_change.py") in tree_paths(win)


# --- the real dialog and the real menu -------------------------------------------------------

def test_name_dialog_blocks_invalid_names_inline_and_returns_valid_one(root):
    from idlenext.ui.dialogs.name_prompt import NamePromptDialog
    seen = []
    dlg = NamePromptDialog(root, "t", "label", "start",
                           validate=lambda n: "bad" if "!" in n else None)
    dlg.name_var.set("a!")
    dlg._accept()
    assert dlg.winfo_exists() and dlg.error_var.get() == "bad" and dlg.result is None
    dlg.name_var.set("good")
    dlg._accept()
    seen.append(dlg.result)
    assert seen == ["good"]


def test_name_dialog_cancel_gives_none(root):
    from idlenext.ui.dialogs.name_prompt import NamePromptDialog
    dlg = NamePromptDialog(root, "t", "label")
    dlg.destroy()
    assert dlg.result is None


def test_context_menu_rename_and_trash_reach_the_operations(env, monkeypatch):
    root, win = env
    open_project(win, {"a.py": "A"})
    win.update()
    menus = []
    monkeypatch.setattr(type(win.filetree), "_post_menu", lambda self, m, x, y: menus.append(m))
    node = next(n for n, p in win.filetree._node_paths.items()
                if p == str(win.project_dir / "a.py"))
    x, y, w, h = win.filetree.tree.bbox(node)
    win.filetree._on_right_click(SimpleNamespace(x=x + 4, y=y + h // 2, x_root=0, y_root=0))
    win.names = ["renamed.py"]
    menus[-1].invoke(menus[-1].index("Rename"))
    assert (win.project_dir / "renamed.py").exists()
    win.filetree._on_delete(None)
    assert not (win.project_dir / "renamed.py").exists()
    assert os.path.exists(trashed("renamed.py"))

import tkinter as tk

import pytest

from idlenext.core.settings import Settings
from idlenext.ui.main_window import MainWindow
from idlenext.ui.welcome import MAX_RECENT, display_dir


@pytest.fixture
def env(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    settings = Settings(tmp_path / "settings.json")
    win = MainWindow(root, settings, start_empty=True)
    yield root, win, tmp_path
    try:
        win.shell.shutdown()
        root.destroy()
    except tk.TclError:
        pass


def test_start_empty_shows_welcome(env):
    _, win, _ = env
    assert win.tab_manager.get_all_tab_ids() == []
    assert win.tab_manager.is_empty_widget_visible()


def test_default_start_keeps_untitled_tab(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    win = MainWindow(root, Settings(tmp_path / "s.json"))
    try:
        assert len(win.tab_manager.get_all_tab_ids()) == 1
        assert not win.tab_manager.is_empty_widget_visible()
    finally:
        win.shell.shutdown()
        root.destroy()


def test_welcome_hides_on_open_and_returns_when_last_tab_closed(env):
    _, win, tmp = env
    f = tmp / "a.py"
    f.write_text("x = 1\n")
    win._open_file(str(f))
    assert not win.tab_manager.is_empty_widget_visible()
    win._close_tab()
    assert win.tab_manager.is_empty_widget_visible()
    win._new_file()
    assert not win.tab_manager.is_empty_widget_visible()


def test_recent_files_listed_clickable_and_capped(env):
    root, win, tmp = env
    paths = []
    for i in range(MAX_RECENT + 3):
        f = tmp / f"f{i}.py"
        f.write_text(f"v = {i}\n")
        paths.append(str(f))
        win.settings.add_recent_file(str(f))
    win.welcome.refresh()
    rows = win.welcome.recent_rows
    assert len(rows) == MAX_RECENT
    assert rows[0].path == paths[-1]  # most recent first
    rows[0].invoke()
    tid = win.tab_manager.get_current_tab_id()
    assert win.tab_manager.get_tab_filepath(tid) == paths[-1]
    assert not win.tab_manager.is_empty_widget_visible()


def test_recent_hidden_when_empty_and_skips_missing(env):
    _, win, tmp = env
    win.settings.add_recent_file(str(tmp / "gone.py"))
    win.welcome.refresh()
    assert win.welcome.recent_rows == []
    assert win.welcome._recent_box.winfo_manager() == ""


def test_primary_buttons_invoke_callbacks(env, monkeypatch):
    _, win, _ = env
    win.welcome.new_button.invoke()
    assert len(win.tab_manager.get_all_tab_ids()) == 1


def test_display_dir_home_and_truncation():
    assert display_dir("/home/u/p/a.py", home="/home/u") == "~/p"
    long = "/" + "/".join(["segment"] * 20) + "/a.py"
    out = display_dir(long, home="/nonexistent")
    assert "…" in out and len(out) <= 48
    assert display_dir("/a.py", home="/") == "/"


def test_tab_bar_hidden_on_welcome_and_back_with_tabs(env):
    root, win, _ = env
    root.update()
    assert win.tab_manager._bar.winfo_manager() == ""
    win._new_file()
    root.update()
    assert win.tab_manager._bar.winfo_manager() == "pack"
    win._close_tab()
    root.update()
    assert win.tab_manager._bar.winfo_manager() == ""


def test_ctrl_tab_cycles_even_from_editor_text(env):
    root, win, _ = env
    win._new_file()
    win._new_file()
    ids = win.tab_manager.get_all_tab_ids()
    root.deiconify()
    root.update()
    ed = win._editors[ids[-1]]
    before = ed.get_text()
    ed.text.focus_force()
    root.update()
    ed.text.event_generate("<Control-Tab>")
    root.update()
    assert win.tab_manager.get_current_tab_id() == ids[0]
    assert ed.get_text() == before  # no tab character inserted
    win._editors[ids[0]].text.focus_force()
    root.update()
    win._editors[ids[0]].text.event_generate("<Control-Shift-Tab>")
    root.update()
    assert win.tab_manager.get_current_tab_id() == ids[-1]


def test_ctrl_a_selects_all_in_editor(env):
    root, win, _ = env
    win._new_file()
    ed = win._get_current_editor()
    ed.set_text("abc\ndef\n")
    root.deiconify()
    root.update()
    ed.text.focus_force()
    root.update()
    ed.text.event_generate("<Control-a>")
    root.update()
    assert ed.text.tag_ranges("sel")
    assert ed.text.get("sel.first", "sel.last").startswith("abc\ndef\n")

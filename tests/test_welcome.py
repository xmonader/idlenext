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


def _submenus(menubar):
    return [menubar.nametowidget(menubar.entrycget(i, "menu"))
            for i in range(menubar.index("end") + 1) if menubar.type(i) == "cascade"]


def _menu_entries(menu):
    out = []
    for i in range(menu.index("end") + 1):
        if menu.type(i) in ("command", "checkbutton", "radiobutton", "cascade"):
            out.append((menu.entrycget(i, "label"), menu.entrycget(i, "accelerator")
                        if menu.type(i) != "cascade" else ""))
    return out


def test_menu_copy_ellipsis_and_no_duplicates(env):
    _, win, _ = env
    menubar = win.menubar
    dialog_items = {"Open file…", "Open folder…", "Save as…", "Find…", "Replace…",
                    "Find in files…", "Go to line…", "Go to symbol…",
                    "Command palette…", "Preferences…", "Regex tester…",
                    "About IdleNext…"}
    seen = set()
    for sub in _submenus(menubar):
        entries = _menu_entries(sub)
        labels = [label for label, _ in entries]
        assert len(labels) == len(set(labels)), labels
        seen.update(labels)
        for label in labels:
            assert "..." not in label, label
            words = label.split()
            if len(words) > 1:  # sentence case: only the first word capitalised
                assert all(w[0].islower() or not w[0].isalpha() or w in ("IdleNext…", "IdleNext")
                           for w in words[1:]), label
    assert dialog_items <= seen


def test_menu_accelerators_match_real_bindings(env):
    _, win, _ = env
    expected = {
        "Ctrl+N": "<Control-n>", "Ctrl+O": "<Control-o>", "Ctrl+S": "<Control-s>",
        "Ctrl+Shift+S": "<Control-Shift-S>", "Ctrl+W": "<Control-w>", "Ctrl+Q": "<Control-q>",
        "Ctrl+F": "<Control-f>", "Ctrl+H": "<Control-h>", "Ctrl+G": "<Control-g>",
        "Ctrl+Shift+F": "<Control-Shift-F>", "Ctrl+Shift+O": "<Control-Shift-O>",
        "Ctrl+Shift+P": "<Control-Shift-P>", "Ctrl+Shift+R": "<Control-Shift-R>",
        "Ctrl+Tab": "<Control-Tab>", "Ctrl+Shift+Tab": "<Control-Shift-Tab>",
        "Ctrl+A": "<Control-a>", "Ctrl+Y": "<Control-y>", "Ctrl+/": "<Control-slash>", "Ctrl+=": "<Control-equal>",
        "Ctrl+-": "<Control-minus>", "Ctrl+0": "<Control-0>", "F1": "<F1>", "F5": "<F5>", "F6": "<F6>", "F9": "<F9>", "F10": "<F10>",
        "F11": "<F11>", "F12": "<F12>", "Shift+F5": "<Shift-F5>", "Shift+F11": "<Shift-F11>",
        "Shift+F12": "<Shift-F12>",
    }
    menubar = win.menubar
    native = {"Ctrl+Z", "Ctrl+Shift+Z", "Ctrl+X", "Ctrl+C", "Ctrl+V", "Tab", "Shift+Tab"}  # Tk Text class bindings
    for sub in _submenus(menubar):
        for label, accel in _menu_entries(sub):
            if not accel or accel in native:
                continue
            assert accel in expected, f"{label}: unknown accelerator {accel}"
            assert win.parent.bind(expected[accel]), f"{label}: {accel} has no binding"


def test_welcome_buttons_equal_width_and_hints_share_a_column(env):
    root, win, _ = env
    root.deiconify()
    root.update()
    w = win.welcome
    buttons = (w.new_button, w.open_button, w.folder_button)
    assert len({b.winfo_width() for b in buttons}) == 1
    hint_x = {lbl.winfo_x() for lbl in w.new_button.master.grid_slaves(column=1)}
    assert len(hint_x) == 1

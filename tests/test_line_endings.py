"""Line endings: paste routes, mixed endings, lone carriage returns, save."""

import tkinter as tk
from tkinter import messagebox

import pytest

from idlenext.core import textio
from idlenext.core.settings import Settings
from idlenext.ui.main_window import MainWindow


@pytest.fixture
def env(tmp_path, monkeypatch):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    win = MainWindow(root, Settings(tmp_path / "settings.json"))
    monkeypatch.setattr(messagebox, "showwarning", lambda *a, **k: None)
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **k: None)
    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: True)
    yield root, win
    try:
        win.shell.shutdown()
        root.destroy()
    except tk.TclError:
        pass


def open_bytes(win, path, raw):
    path.write_bytes(raw)
    win._open_file(str(path))
    tab_id = win.tab_manager.get_current_tab_id()
    return tab_id, win._editors[tab_id]


def save_after_edit(win, tab, ed, path):
    ed.modified = True
    win.tab_manager.set_modified(tab, True)
    assert win._do_save(tab, str(path))
    return path.read_bytes()


def paste_clipboard(root, ed, data):
    root.clipboard_clear()
    root.clipboard_append(data)
    ed.text.mark_set("insert", "end-1c")
    ed.text.focus_force()
    root.update()
    ed.paste()
    root.update()


@pytest.mark.parametrize("name,raw,expected", [
    ("lf.py", b"x = 1\n", b"x = 1\na = 1\nb = 2\n"),
    ("crlf.py", b"x = 1\r\n", b"x = 1\r\na = 1\r\nb = 2\r\n"),
])
def test_pasting_crlf_text_saves_clean_endings(env, tmp_path, name, raw, expected):
    root, win = env
    f = tmp_path / name
    tab, ed = open_bytes(win, f, raw)
    paste_clipboard(root, ed, "a = 1\r\nb = 2\r\n")
    assert "\r" not in ed.get_text()
    assert save_after_edit(win, tab, ed, f) == expected


def test_menu_paste_and_middle_click_paste_are_normalised(env, tmp_path):
    root, win = env
    f = tmp_path / "m.py"
    tab, ed = open_bytes(win, f, b"x = 1\n")
    root.clipboard_clear()
    root.clipboard_append("c = 3\r\nd = 4\r\n")
    ed.text.mark_set("insert", "end-1c")
    ed.text.focus_force()
    root.update()
    win._paste()  # the Edit menu entry
    root.update()
    assert ed.get_text() == "x = 1\nc = 3\nd = 4\n"


def test_middle_click_selection_paste_is_normalised(env, tmp_path):
    root, win = env
    f = tmp_path / "p.py"
    tab, ed = open_bytes(win, f, b"x = 1\n")
    source = tk.Text(root)  # a plain widget keeps carriage returns, like another application
    source.pack()
    source.insert("1.0", "p = 1\r\nq = 2\r\n")
    source.tag_add("sel", "1.0", "end-1c")
    root.update()
    ed.text.focus_force()
    ed.text.event_generate("<<PasteSelection>>", x=1, y=1)
    root.update()
    assert "p = 1" in ed.get_text() and "q = 2" in ed.get_text()
    assert "\r" not in ed.get_text()


def test_pasted_lone_carriage_returns_become_newlines(env, tmp_path):
    root, win = env
    f = tmp_path / "cr.py"
    tab, ed = open_bytes(win, f, b"x = 1\n")
    paste_clipboard(root, ed, "a = 1\rb = 2\r")
    assert ed.get_text() == "x = 1\na = 1\nb = 2\n"


def test_save_defensively_removes_crlf_from_the_buffer(env, tmp_path):
    root, win = env
    f = tmp_path / "d.py"
    tab, ed = open_bytes(win, f, b"x = 1\r\n")
    # bypass the insert proxy as a future code path might
    ed.text.tk.call(ed._text_orig, "insert", "end-1c", "y = 2\r\n")
    assert "\r\n" in ed.get_text()
    assert save_after_edit(win, tab, ed, f) == b"x = 1\r\ny = 2\r\n"


def test_lone_carriage_return_survives_a_round_trip(env, tmp_path):
    root, win = env
    f = tmp_path / "lone.py"
    raw = b"a = 'x\ry'\nb = 2\n"
    tab, ed = open_bytes(win, f, raw)
    assert ed.file_newline == "\n"
    assert "x\ry" in ed.get_text()
    assert save_after_edit(win, tab, ed, f) == raw
    f = tmp_path / "lone_crlf.py"
    raw = b"a = 'x\ry'\r\nb = 2\r\n"
    tab, ed = open_bytes(win, f, raw)
    assert ed.file_newline == "\r\n"
    assert save_after_edit(win, tab, ed, f) == raw


def test_whole_file_cr_endings_still_work(env, tmp_path):
    root, win = env
    f = tmp_path / "mac.py"
    raw = b"a = 1\rb = 2\r"
    tab, ed = open_bytes(win, f, raw)
    assert ed.file_newline == "\r" and ed.get_text() == "a = 1\nb = 2\n"
    assert save_after_edit(win, tab, ed, f) == raw


def test_mixed_endings_are_announced_once_and_saved_in_the_dominant_style(env, tmp_path):
    root, win = env
    f = tmp_path / "mixed.py"
    raw = b"a = 1\r\nb = 2\r\nc = 3\nd = 4\r\n"
    messages = []
    orig = win.status_bar.set_message
    win.status_bar.set_message = lambda m, *a, **k: (messages.append(m), orig(m, *a, **k))[1]
    tab, ed = open_bytes(win, f, raw)
    assert ed.file_newline == "\r\n"
    assert len([m for m in messages if "mixed line endings" in m]) == 1
    assert f.read_bytes() == raw  # opening writes nothing
    assert not win.tab_manager.is_modified(tab)
    assert save_after_edit(win, tab, ed, f) == b"a = 1\r\nb = 2\r\nc = 3\r\nd = 4\r\n"


def test_read_text_file_reports_mixed_and_leaves_consistent_text(tmp_path):
    f = tmp_path / "x.py"
    f.write_bytes(b"a\nb\nc\r\n")
    loaded = textio.read_text_file(str(f))
    assert (loaded.newline, loaded.mixed_newlines, loaded.text) == ("\n", True, "a\nb\nc\n")
    f.write_bytes(b"a\r\nb\r\n")
    assert textio.read_text_file(str(f)).mixed_newlines is False
    f.write_bytes(b"a\rb\nc\n")  # a lone CR is content, not an ending
    loaded = textio.read_text_file(str(f))
    assert (loaded.newline, loaded.mixed_newlines, loaded.text) == ("\n", False, "a\rb\nc\n")


def test_recovery_and_change_detection_agree_with_the_buffer(env, tmp_path):
    root, win = env
    f = tmp_path / "r.py"
    tab, ed = open_bytes(win, f, b"a = 'x\ry'\r\nb\n")  # lone CR plus a mixed ending
    assert ed.get_text() == "a = 'x\ry'\nb\n"
    assert ed._saved_text == ed.get_text()
    win._reload_open_file(str(f), force=True)
    assert ed.get_text() == "a = 'x\ry'\nb\n"
    assert not win.tab_manager.is_modified(tab)

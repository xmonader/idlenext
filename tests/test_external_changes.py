"""External file changes: save conflicts, focus reload, deletion notices."""

import os
import tkinter as tk
from tkinter import messagebox

import pytest

from idlenext.core.settings import Settings
from idlenext.ui import external_changes
from idlenext.ui.main_window import MainWindow


@pytest.fixture
def env(tmp_path, monkeypatch):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    win = MainWindow(root, Settings(tmp_path / "settings.json"))
    warnings = []
    monkeypatch.setattr(messagebox, "showwarning", lambda *a, **k: warnings.append(a[1]))
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **k: warnings.append(a[1]))
    win.warnings = warnings
    yield root, win
    try:
        win.shell.shutdown()
        root.destroy()
    except tk.TclError:
        pass


def open_file(win, path, text):
    path.write_text(text, encoding="utf-8")
    win._open_file(str(path))
    tab_id = win.tab_manager.get_current_tab_id()
    return tab_id, win._editors[tab_id]


def external_write(path, text, bump=2_000_000_000):
    """Write from 'another program' and make sure the mtime visibly moves."""
    path.write_text(text, encoding="utf-8")
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + bump))


def type_into(editor, tab_id, win, text):
    editor.text.insert("end", text)
    editor.modified = True
    win.tab_manager.set_modified(tab_id, True)


def test_save_over_external_change_overwrite(env, tmp_path, monkeypatch):
    root, win = env
    f = tmp_path / "a.py"
    tab, ed = open_file(win, f, "x = 1\n")
    type_into(ed, tab, win, "mine = 1\n")
    external_write(f, "theirs = 1\n")
    asked = []
    monkeypatch.setattr(external_changes, "ask_conflict",
                        lambda parent, name: asked.append(name) or external_changes.OVERWRITE)

    assert win._do_save(tab, str(f)) is True

    assert asked == ["a.py"]
    assert f.read_text(encoding="utf-8") == "x = 1\nmine = 1\n"


def test_save_over_external_change_cancel_keeps_both(env, tmp_path, monkeypatch):
    root, win = env
    f = tmp_path / "a.py"
    tab, ed = open_file(win, f, "x = 1\n")
    type_into(ed, tab, win, "mine = 1\n")
    external_write(f, "theirs = 1\n")
    monkeypatch.setattr(external_changes, "ask_conflict",
                        lambda parent, name: external_changes.CANCEL)

    assert win._do_save(tab, str(f)) is False

    assert f.read_text(encoding="utf-8") == "theirs = 1\n"
    assert win.tab_manager.is_modified(tab)
    assert ed.get_text() == "x = 1\nmine = 1\n"


def test_save_over_external_change_reload_discards_edits(env, tmp_path, monkeypatch):
    root, win = env
    f = tmp_path / "a.py"
    tab, ed = open_file(win, f, "x = 1\n")
    type_into(ed, tab, win, "mine = 1\n")
    external_write(f, "theirs = 1\n")
    monkeypatch.setattr(external_changes, "ask_conflict",
                        lambda parent, name: external_changes.RELOAD)

    assert win._do_save(tab, str(f)) is False

    assert ed.get_text() == "theirs = 1\n"
    assert not win.tab_manager.is_modified(tab)
    assert f.read_text(encoding="utf-8") == "theirs = 1\n"


def test_touch_only_does_not_prompt(env, tmp_path, monkeypatch):
    root, win = env
    f = tmp_path / "a.py"
    tab, ed = open_file(win, f, "x = 1\n")
    type_into(ed, tab, win, "y = 2\n")
    external_write(f, "x = 1\n")  # same content, newer mtime
    monkeypatch.setattr(external_changes, "ask_conflict",
                        lambda *a: pytest.fail("a touch must not prompt"))

    assert win._do_save(tab, str(f)) is True
    assert f.read_text(encoding="utf-8") == "x = 1\ny = 2\n"


def test_second_save_after_save_does_not_prompt(env, tmp_path, monkeypatch):
    root, win = env
    f = tmp_path / "a.py"
    tab, ed = open_file(win, f, "x = 1\n")
    type_into(ed, tab, win, "a\n")
    assert win._do_save(tab, str(f))
    type_into(ed, tab, win, "b\n")
    monkeypatch.setattr(external_changes, "ask_conflict",
                        lambda *a: pytest.fail("own save must not look external"))
    assert win._do_save(tab, str(f))


def test_focus_reloads_clean_editor(env, tmp_path):
    root, win = env
    f = tmp_path / "a.py"
    tab, ed = open_file(win, f, "x = 1\n")
    external_write(f, "x = 2\n")

    win._guard.check_all()

    assert ed.get_text() == "x = 2\n"
    assert not win.tab_manager.is_modified(tab)
    assert win.warnings == []


def test_focus_event_triggers_check(env, tmp_path):
    root, win = env
    f = tmp_path / "a.py"
    tab, ed = open_file(win, f, "x = 1\n")
    external_write(f, "x = 3\n")

    root.event_generate("<FocusIn>")
    root.update()

    assert ed.get_text() == "x = 3\n"


def test_focus_notifies_dirty_editor_once_per_change(env, tmp_path):
    root, win = env
    f = tmp_path / "a.py"
    tab, ed = open_file(win, f, "x = 1\n")
    type_into(ed, tab, win, "mine\n")
    external_write(f, "theirs\n")

    win._guard.check_all()
    win._guard.check_all()

    assert len(win.warnings) == 1 and "a.py" in win.warnings[0]
    assert ed.get_text() == "x = 1\nmine\n"
    external_write(f, "theirs again\n")
    win._guard.check_all()
    assert len(win.warnings) == 2


def test_deleted_file_notified_once_and_tab_not_clean(env, tmp_path):
    root, win = env
    f = tmp_path / "a.py"
    tab, ed = open_file(win, f, "x = 1\n")
    f.unlink()

    win._guard.check_all()
    win._guard.check_all()

    assert len(win.warnings) == 1 and "deleted" in win.warnings[0]
    assert win.tab_manager.is_modified(tab)
    # Saving recreates the file without a conflict prompt
    assert win._do_save(tab, str(f))
    assert f.read_text(encoding="utf-8") == "x = 1\n"
    assert not win.tab_manager.is_modified(tab)


def test_find_in_files_reload_does_not_cause_prompts(env, tmp_path, monkeypatch):
    root, win = env
    f = tmp_path / "a.py"
    tab, ed = open_file(win, f, "x = 1\n")
    external_write(f, "x = 9\n")  # what Find in Files does to a clean open file
    win._reload_open_file(str(f))

    win._guard.check_all()
    assert win.warnings == []
    type_into(ed, tab, win, "z\n")
    monkeypatch.setattr(external_changes, "ask_conflict",
                        lambda *a: pytest.fail("false conflict after reload"))
    assert win._do_save(tab, str(f))


def test_conflict_dialog_returns_button_choice(root):
    root.after(100, lambda: _click(root, "Reload from Disk"))
    assert external_changes.ask_conflict(root, "a.py") == external_changes.RELOAD
    root.after(100, lambda: _click(root, "Cancel"))
    assert external_changes.ask_conflict(root, "a.py") == external_changes.CANCEL


def _click(root, label):
    from tkinter import ttk

    def walk(w):
        for c in w.winfo_children():
            if isinstance(c, ttk.Button) and c.cget("text") == label:
                c.invoke()
                return True
            if walk(c):
                return True
        return False
    walk(root)


def outline_names(win):
    for _ in range(20):
        win.parent.update()
    return [s.name for s in win.symbol_browser._symbols]


def test_reload_refreshes_the_outline(env, tmp_path):
    root, win = env
    path = tmp_path / "a.py"
    open_file(win, path, "def small():\n    pass\n")
    assert "small" in outline_names(win)
    path.write_text("def other():\n    pass\n", encoding="utf-8")
    win._reload_open_file(str(path), force=True)
    assert outline_names(win) == ["other"]


def test_reload_into_a_large_file_turns_the_outline_off(env, tmp_path):
    root, win = env
    path = tmp_path / "a.py"
    open_file(win, path, "def small():\n    pass\n")
    outline_names(win)
    path.write_text("".join(f"def f{i}(a):\n    return a\n" for i in range(20000)),
                    encoding="utf-8")
    win._reload_open_file(str(path), force=True)
    assert outline_names(win) == []
    assert "large" in win.symbol_browser._empty_message

"""Session restore: open tabs, active tab and breakpoints per project."""

import json
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

import pytest

from idlenext.core.project import Project
from idlenext.core.settings import Settings
from idlenext.ui.main_window import MainWindow


@pytest.fixture
def make_window(tmp_path, monkeypatch):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    errors = []
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **k: errors.append(a[1]))
    monkeypatch.setattr(messagebox, "showwarning", lambda *a, **k: None)
    made = []

    def make(project=None, name="settings.json"):
        s = Settings(tmp_path / name)
        if project is not None:
            s.set("last_project", str(project), save=False)
        win = MainWindow(root, s, start_empty=True)
        win.errors = errors
        made.append(win)
        return win

    yield root, make
    for win in made:
        try:
            win.shell.shutdown()
        except Exception:
            pass
    try:
        root.destroy()
    except tk.TclError:
        pass


def quit_window(win, monkeypatch):
    monkeypatch.setattr(win.parent, "destroy", lambda: None)
    win._exit()
    win.destroy()


def paths(win):
    return [win.tab_manager.get_tab_filepath(t) for t in win.tab_manager.get_all_tab_ids()]


def active_path(win):
    return win.tab_manager.get_tab_filepath(win.tab_manager.get_current_tab_id())


def metadata_file():
    (f,) = (Path.home() / ".idlenext" / "projects").glob("*.json")
    return f


@pytest.fixture
def proj(tmp_path):
    p = tmp_path / "proj"
    p.mkdir()
    (p / "a.py").write_text("a = 1\nb = 2\nc = 3\n")
    (p / "b.py").write_text("x = 1\n")
    return p


def test_tabs_active_and_breakpoints_round_trip(make_window, proj, monkeypatch):
    root, make = make_window
    a, b = str(proj / "a.py"), str(proj / "b.py")
    w1 = make(proj)
    w1._open_file(a)
    w1._open_file(b)
    w1.breakpoint_manager.add(a, 2, condition="b > 1")
    w1.breakpoint_manager.add(a, 3)
    w1.breakpoint_manager.enable(a, 3, False)
    w1.tab_manager.select_by_filepath(a)
    quit_window(w1, monkeypatch)

    data = json.loads(metadata_file().read_text())
    assert data["open_files"] == [a, b]
    assert data["active_file"] == a
    assert {bp["line"]: (bp["enabled"], bp["condition"]) for bp in data["breakpoints"][a]} == {
        2: (True, "b > 1"), 3: (False, None)}

    w2 = make(proj)
    assert paths(w2) == [a, b]
    assert active_path(w2) == a
    bps = w2.breakpoint_manager.get_for_file(a)
    assert bps[2].condition == "b > 1" and bps[2].enabled
    assert not bps[3].enabled
    ed = w2._editors[w2._find_tab_for_path(a)]
    assert 2 in w2.breakpoint_manager.get_lines_for_file(a)
    assert ed.filepath == a


def test_missing_files_are_skipped_quietly(make_window, proj, monkeypatch):
    root, make = make_window
    a, b = str(proj / "a.py"), str(proj / "b.py")
    w1 = make(proj)
    w1._open_file(a)
    w1._open_file(b)
    quit_window(w1, monkeypatch)
    (proj / "b.py").unlink()

    w2 = make(proj)

    assert paths(w2) == [a]
    assert w2.errors == []


def test_existing_metadata_without_new_fields_still_loads(make_window, proj, tmp_path):
    root, make = make_window
    meta = Project(proj).metadata_path
    meta.parent.mkdir(parents=True, exist_ok=True)
    a = str(proj / "a.py")
    meta.write_text(json.dumps({
        "root_path": str(proj), "open_files": [a], "expanded_dirs": ["x"],
        "breakpoints": {a: [2, 3]}}))

    w = make(proj)

    assert paths(w) == [a]
    assert sorted(w.breakpoint_manager.get_for_file(a)) == [2, 3]
    assert w.project.is_expanded("x")


def test_switching_projects_saves_and_restores_each(make_window, proj, tmp_path, monkeypatch):
    root, make = make_window
    other = tmp_path / "other"
    other.mkdir()
    (other / "o.py").write_text("o = 1\n")
    a, o = str(proj / "a.py"), str(other / "o.py")
    w = make(proj)
    w._open_file(a)
    w.breakpoint_manager.add(a, 1)

    w._set_project(str(other))
    assert paths(w) == []
    assert w.breakpoint_manager.get_for_file(a) == {}
    w._open_file(o)
    w._set_project(str(proj))

    assert paths(w) == [a]
    assert sorted(w.breakpoint_manager.get_for_file(a)) == [1]
    w._set_project(str(other))
    assert paths(w) == [o]


def test_switching_keeps_modified_tabs(make_window, proj, tmp_path):
    root, make = make_window
    other = tmp_path / "other"
    other.mkdir()
    a = str(proj / "a.py")
    w = make(proj)
    w._open_file(a)
    tab = w._find_tab_for_path(a)
    w._editors[tab].text.insert("end", "dirty\n")
    w._editors[tab].modified = True
    w._set_project(str(other))
    assert paths(w) == [a]
    assert w.tab_manager.is_modified(tab)


def test_session_without_project(make_window, proj, monkeypatch):
    root, make = make_window
    a, b = str(proj / "a.py"), str(proj / "b.py")
    w1 = make()
    w1._open_file(a)
    w1._open_file(b)
    w1.breakpoint_manager.add(b, 1, condition="x")
    w1.tab_manager.select_by_filepath(a)
    quit_window(w1, monkeypatch)

    w2 = make()
    assert paths(w2) == [a, b]
    assert active_path(w2) == a
    assert w2.breakpoint_manager.get_for_file(b)[1].condition == "x"


def test_command_line_file_stays_active_and_is_remembered(make_window, proj, tmp_path, monkeypatch):
    root, make = make_window
    a, b = str(proj / "a.py"), str(proj / "b.py")
    w1 = make(proj)
    w1._open_file(a)
    quit_window(w1, monkeypatch)

    cli = tmp_path / "cli.py"
    cli.write_text("cli = 1\n")
    w2 = make(proj)
    w2.open_file(str(cli))  # what __main__ does after the window exists
    assert paths(w2) == [a, str(cli)]
    assert active_path(w2) == str(cli)
    quit_window(w2, monkeypatch)

    w3 = make(proj)
    assert paths(w3) == [a, str(cli)]
    assert active_path(w3) == str(cli)
    assert b not in paths(w3)


def test_cancelled_quit_does_not_touch_saved_session(make_window, proj, tmp_path, monkeypatch):
    root, make = make_window
    a, b = str(proj / "a.py"), str(proj / "b.py")
    w1 = make(proj)
    w1._open_file(a)
    quit_window(w1, monkeypatch)
    before = metadata_file().read_text()

    w2 = make(proj)
    w2._open_file(b)
    tab = w2._find_tab_for_path(b)
    w2._editors[tab].text.insert("end", "dirty\n")
    w2._editors[tab].modified = True
    monkeypatch.setattr(messagebox, "askyesnocancel", lambda *x, **k: None)
    w2._exit()

    assert metadata_file().read_text() == before
    assert paths(w2) == [a, b]
    assert w2.tab_manager.is_modified(tab)


def test_active_tab_survives_quit_with_unsaved_prompt(make_window, proj, monkeypatch):
    root, make = make_window
    a, b = str(proj / "a.py"), str(proj / "b.py")
    w1 = make(proj)
    w1._open_file(a)
    w1._open_file(b)
    ta = w1._find_tab_for_path(a)
    w1._editors[ta].text.insert("end", "dirty\n")
    w1._editors[ta].modified = True
    w1.tab_manager.select_by_filepath(b)
    monkeypatch.setattr(messagebox, "askyesnocancel", lambda *x, **k: False)  # discard
    quit_window(w1, monkeypatch)
    w2 = make(proj)
    assert active_path(w2) == b


def test_restore_is_quiet_about_encoding_and_keeps_recent_order(make_window, proj, tmp_path, monkeypatch):
    root, make = make_window
    latin = proj / "l.py"
    latin.write_bytes("name = 'caf\xe9'\n".encode("latin-1"))
    a, l1 = str(proj / "a.py"), str(latin)
    w1 = make(proj)
    w1._open_file(a)
    w1._open_file(l1)
    w1._open_file(a)  # most recently used: a, then l
    recent_before = w1.settings.get_recent_files()
    quit_window(w1, monkeypatch)

    w2 = make(proj)
    for t in w2.tab_manager.get_all_tab_ids():
        w2.tab_manager.remove_tab(t)
    w2.settings.set("recent_files", list(recent_before), save=False)
    warned = []
    monkeypatch.setattr(messagebox, "showwarning", lambda *x, **k: warned.append(x[1]))
    w2._session.restore()  # reopens a.py and l.py from the saved session
    assert warned == []
    assert w2.settings.get_recent_files() == recent_before
    assert l1 in paths(w2)
    # opening it by hand still warns
    w2.tab_manager.remove_tab(w2._find_tab_for_path(l1))
    w2._open_file(l1)
    assert len(warned) == 1 and "not valid UTF-8" in warned[0]


def _saved_session(proj):
    p = Project(str(proj))
    return p.get_open_files(), p.get_breakpoints()


def test_failed_startup_restore_never_overwrites_saved_session(make_window, proj, monkeypatch, caplog):
    root, make = make_window
    a, b = str(proj / "a.py"), str(proj / "b.py")
    pr = Project(str(proj))
    pr.set_open_files([a, b])
    pr.add_breakpoint(a, 1)
    pr.save_metadata()
    before = _saved_session(proj)

    def broken_save(self):
        raise OSError(30, "Read-only file system")

    with monkeypatch.context() as m:
        m.setattr(Settings, "save", broken_save)
        with caplog.at_level("ERROR"):
            w = make(proj)
    assert any("Could not open project" in r.getMessage() for r in caplog.records)
    assert "Could not open project" in w.status_bar.message_var.get()
    assert not w._session.ready
    w._recovery.tick()
    w._session.save()
    assert _saved_session(proj) == before


def test_failed_project_switch_does_not_write_old_tabs_into_new_project(make_window, proj, tmp_path, monkeypatch):
    root, make = make_window
    other = tmp_path / "other"
    other.mkdir()
    a = str(proj / "a.py")
    w = make(proj)
    w._open_file(a)
    w.breakpoint_manager.add(a, 1)

    def broken(self, *a, **k):
        raise RuntimeError("explorer failed")

    monkeypatch.setattr(type(w.filetree), "set_root", broken)
    w._set_project(str(other))
    assert "Could not open project" in w.status_bar.message_var.get()
    w._session.save()
    assert _saved_session(other) == ([], {})

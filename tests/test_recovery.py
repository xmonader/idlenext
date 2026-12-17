"""Crash recovery copies and auto-save, driven through the real MainWindow."""

import errno
import json
import logging
import os
import stat
import subprocess
import sys
import textwrap
import tkinter as tk
from pathlib import Path
from tkinter import messagebox

import pytest

from idlenext.core.recovery import RecoveryStore
from idlenext.core.settings import Settings
from idlenext.ui import recovery_manager
from idlenext.ui.main_window import MainWindow


def recovery_dir() -> Path:
    return Path.home() / ".idlenext" / "recovery"


def copies():
    d = recovery_dir()
    return sorted(d.glob("*.json")) if d.is_dir() else []


@pytest.fixture
def make_window(tmp_path, monkeypatch):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    monkeypatch.setattr(recovery_manager, "TICK_MS", 40)
    monkeypatch.setattr(recovery_manager, "OFFER_DELAY_MS", 40)
    monkeypatch.setattr(recovery_manager, "MIN_AUTO_SAVE_SECONDS", 0, raising=False)
    monkeypatch.setattr(messagebox, "showwarning", lambda *a, **k: None)
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **k: None)
    made = []

    def make(name="settings.json", **settings):
        s = Settings(tmp_path / name)
        for k, v in settings.items():
            s.set(k, v, save=False)
        win = MainWindow(root, s, start_empty=True)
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


def pump(root, seconds=0.4):
    import time
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        root.update()
        time.sleep(0.01)


def open_dirty(win, path, disk="old = 1\n", typed="new = 2\n"):
    if path is not None:
        path.write_text(disk, encoding="utf-8")
        win._open_file(str(path))
    else:
        win._new_file()
    tab = win.tab_manager.get_current_tab_id()
    ed = win._editors[tab]
    ed.text.insert("end", typed)
    ed.modified = True
    win.tab_manager.set_modified(tab, True)
    return tab, ed


def test_dirty_named_and_untitled_buffers_get_private_copies(make_window, tmp_path):
    root, make = make_window
    win = make()
    f = tmp_path / "a.py"
    open_dirty(win, f)
    open_dirty(win, None, typed="scratch = 1\n")

    pump(root)

    files = copies()
    assert len(files) == 2
    texts = {json.loads(p.read_text())["text"] for p in files}
    assert texts == {"old = 1\nnew = 2\n", "scratch = 1\n"}
    assert f.read_text() == "old = 1\n"  # the user's file is never touched
    assert stat.S_IMODE(recovery_dir().stat().st_mode) == 0o700
    assert all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in files)


def test_save_discard_and_clean_exit_remove_copies(make_window, tmp_path, monkeypatch):
    root, make = make_window
    win = make()
    t1, _ = open_dirty(win, tmp_path / "a.py")
    t2, _ = open_dirty(win, tmp_path / "b.py")
    t3, _ = open_dirty(win, None)
    pump(root)
    assert len(copies()) == 3

    assert win._do_save(t1, str(tmp_path / "a.py"))
    assert len(copies()) == 2

    monkeypatch.setattr(messagebox, "askyesnocancel", lambda *a, **k: False)  # discard
    win.tab_manager.remove_tab(t2)
    assert len(copies()) == 1

    monkeypatch.setattr(win.parent, "destroy", lambda: None)
    win._exit()
    assert copies() == []
    assert not list(recovery_dir().glob("*.lock"))


def test_cancelled_quit_keeps_copies(make_window, tmp_path, monkeypatch):
    root, make = make_window
    win = make()
    open_dirty(win, tmp_path / "a.py")
    pump(root)
    monkeypatch.setattr(messagebox, "askyesnocancel", lambda *a, **k: None)
    win._exit()
    assert len(copies()) == 1


def test_undo_back_to_clean_removes_copy(make_window, tmp_path):
    root, make = make_window
    win = make()
    tab, ed = open_dirty(win, tmp_path / "a.py")
    pump(root)
    assert len(copies()) == 1
    win.tab_manager.set_modified(tab, False)
    ed.modified = False
    pump(root)
    assert copies() == []


def test_restore_after_window_dies_without_clean_exit(make_window, tmp_path, monkeypatch):
    root, make = make_window
    a = make("a.json")
    f = tmp_path / "a.py"
    open_dirty(a, f)
    open_dirty(a, None, typed="scratch = 1\n")
    pump(root)
    a.destroy()  # no clean exit: copies must survive

    asked = []
    monkeypatch.setattr(messagebox, "askyesno", lambda *args, **k: asked.append(args[1]) or True)
    b = make("b.json")
    pump(root)

    assert len(asked) == 1 and "a.py" in asked[0]
    modified = b.tab_manager.get_modified_tabs()
    assert len(modified) == 2
    by_path = {b.tab_manager.get_tab_filepath(t): b._editors[t] for t in modified}
    assert by_path[str(f)].get_text() == "old = 1\nnew = 2\n"
    assert by_path[None].get_text() == "scratch = 1\n"
    assert f.read_text() == "old = 1\n"
    # b now owns fresh copies; none of a's leftovers remain
    assert all(p.name.startswith(b._recovery.store.instance) for p in copies())
    assert len(copies()) == 2


def test_declining_restore_deletes_copies(make_window, tmp_path, monkeypatch):
    root, make = make_window
    a = make("a.json")
    open_dirty(a, tmp_path / "a.py")
    pump(root)
    a.destroy()
    monkeypatch.setattr(messagebox, "askyesno", lambda *args, **k: False)
    b = make("b.json")
    pump(root)
    assert b.tab_manager.get_modified_tabs() == []
    assert copies() == []


def test_live_instance_files_are_not_offered_or_deleted(make_window, tmp_path, monkeypatch):
    root, make = make_window
    a = make("a.json")
    open_dirty(a, tmp_path / "a.py")
    pump(root)
    before = copies()
    assert len(before) == 1
    monkeypatch.setattr(messagebox, "askyesno",
                        lambda *a, **k: pytest.fail("a live instance's copy was offered"))
    b = make("b.json")
    pump(root)
    assert copies() == before
    assert b.tab_manager.get_modified_tabs() == []


def test_failed_write_is_logged_once_and_editing_continues(make_window, tmp_path, caplog):
    root, make = make_window
    win = make()
    open_dirty(win, tmp_path / "a.py")

    def full(*a, **k):
        raise OSError(errno.ENOSPC, "No space left on device")
    real = win._recovery.store.write
    win._recovery.store.write = full
    with caplog.at_level(logging.ERROR):
        pump(root)
    assert sum("cannot write recovery copy" in r.message for r in caplog.records) == 1
    # typing still works and recovery resumes when the disk has room again
    win._editors[win.tab_manager.get_current_tab_id()].text.insert("end", "more\n")
    win._recovery.store.write = real
    pump(root)
    assert len(copies()) == 1


def test_auto_save_off_by_default(make_window, tmp_path):
    root, make = make_window
    win = make()
    f = tmp_path / "a.py"
    open_dirty(win, f)
    pump(root)
    assert f.read_text() == "old = 1\n"


def test_auto_save_saves_named_modified_files(make_window, tmp_path):
    root, make = make_window
    win = make(auto_save=True, auto_save_interval=0)
    f = tmp_path / "a.py"
    tab, _ = open_dirty(win, f)
    open_dirty(win, None, typed="scratch\n")  # untitled is never auto-saved
    pump(root)
    assert f.read_text() == "old = 1\nnew = 2\n"
    assert not win.tab_manager.is_modified(tab)


def test_auto_save_never_overwrites_file_changed_on_disk(make_window, tmp_path):
    root, make = make_window
    win = make(auto_save=True, auto_save_interval=0)
    f = tmp_path / "a.py"
    tab, _ = open_dirty(win, f)
    f.write_text("theirs\n")
    st = f.stat()
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
    pump(root)
    assert f.read_text() == "theirs\n"
    assert win.tab_manager.is_modified(tab)


def test_crashed_process_leaves_recoverable_copy(make_window, tmp_path, monkeypatch):
    root, make = make_window
    script = textwrap.dedent("""
        import os, sys, time, tkinter as tk
        from idlenext.core.settings import Settings
        from idlenext.ui import recovery_manager
        from idlenext.ui.main_window import MainWindow
        recovery_manager.TICK_MS = 40
        root = tk.Tk(); root.withdraw()
        win = MainWindow(root, Settings(__import__('pathlib').Path(sys.argv[1])), start_empty=True)
        win._new_file()
        tab = win.tab_manager.get_current_tab_id()
        ed = win._editors[tab]
        ed.text.insert("end", "typed before crash\\n")
        ed.modified = True
        win.tab_manager.set_modified(tab, True)
        end = time.monotonic() + 0.5
        while time.monotonic() < end:
            root.update(); time.sleep(0.01)
        os._exit(7)
    """)
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]))
    r = subprocess.run([sys.executable, "-c", script, str(tmp_path / "child.json")],
                       env=env, timeout=60, capture_output=True)
    assert r.returncode == 7, r.stderr.decode()
    assert len(copies()) == 1
    asked = []
    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: asked.append(1) or True)
    win = make()
    pump(root)
    assert asked
    (tab,) = win.tab_manager.get_modified_tabs()
    assert win._editors[tab].get_text() == "typed before crash\n"


class TestRecoveryStore:
    def test_claim_skips_live_and_takes_dead(self, tmp_path):
        live = RecoveryStore(tmp_path / "r")
        live.write("tab_1", {"path": None, "text": "live"})
        other = RecoveryStore(tmp_path / "r")
        assert other.claim_orphans() == []
        live.release()  # as if the process died
        orphans = other.claim_orphans()
        assert [r["text"] for o in orphans for _, r in o.files] == ["live"]
        third = RecoveryStore(tmp_path / "r")
        assert third.claim_orphans() == []  # already claimed by `other`
        for o in orphans:
            o.discard()
        assert list((tmp_path / "r").iterdir()) == []

    def test_corrupt_copy_is_set_aside_not_offered(self, tmp_path):
        s = RecoveryStore(tmp_path / "r")
        s.write("tab_1", {"path": None, "text": "ok"})
        bad = s.directory / f"{s.instance}.tab_2.json"
        bad.write_text("{not json")
        s.release()
        orphans = RecoveryStore(tmp_path / "r").claim_orphans()
        assert [r["text"] for o in orphans for _, r in o.files] == ["ok"]
        assert (s.directory / f"{s.instance}.tab_2.corrupt").exists()

    def test_close_removes_everything(self, tmp_path):
        s = RecoveryStore(tmp_path / "r")
        s.write("tab_1", {"path": None, "text": "x"})
        s.close()
        assert list((tmp_path / "r").iterdir()) == []


class TestPlatformsWithoutFcntl:
    def test_app_imports_when_fcntl_is_missing(self):
        code = ("import sys; sys.modules['fcntl'] = None; "
                "import idlenext.app, idlenext.core.recovery as r; print(r._BACKEND)")
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]))
        r = subprocess.run([sys.executable, "-c", code], env=env,
                           capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr[-400:]
        assert r.stdout.strip() in ("msvcrt", "None")

    def test_without_any_lock_module_copies_are_written_but_others_untouched(
            self, tmp_path, monkeypatch):
        from idlenext.core import recovery
        monkeypatch.setattr(recovery, "_BACKEND", None)
        theirs = tmp_path / "r" / "999-aaaa.tab_1.json"
        theirs.parent.mkdir()
        theirs.write_text(json.dumps({"text": "other instance"}))
        s = RecoveryStore(tmp_path / "r")
        s.write("tab_1", {"path": None, "text": "mine"})
        assert s.claim_orphans() == []
        s.close()
        assert theirs.exists()
        assert not any(p.name.startswith(s.instance) for p in (tmp_path / "r").iterdir())

    def test_msvcrt_backend_locks_first_byte_and_releases_before_unlinking(
            self, tmp_path, monkeypatch):
        from idlenext.core import recovery
        events = []

        class FakeMsvcrt:
            LK_NBLCK, LK_UNLCK = 2, 0

            @staticmethod
            def locking(fd, mode, nbytes):
                events.append(("lock" if mode == 2 else "unlock", nbytes))

        monkeypatch.setattr(recovery, "_BACKEND", "msvcrt")
        monkeypatch.setattr(recovery, "msvcrt", FakeMsvcrt, raising=False)
        real_unlink = recovery._unlink
        monkeypatch.setattr(recovery, "_unlink",
                            lambda p: (events.append(("unlink", p.suffix)), real_unlink(p)))
        s = RecoveryStore(tmp_path / "r")
        s.write("tab_1", {"path": None, "text": "x"})
        s.close()
        assert events[0] == ("lock", 1)
        assert events.index(("unlock", 1)) < events.index(("unlink", ".lock"))


# Restoring several crashed windows that held the same file

def leave_copy(path, text, key="tab_1"):
    """Write a recovery copy as a crashed window would have, then drop its lock."""
    store = RecoveryStore(recovery_dir())
    store.write(key, {"path": str(path) if path else None, "text": text, "encoding": "utf-8",
                      "newline": "\n", "cookie": None, "base_digest": None})
    store.release()


def tab_texts(win):
    return {t: win._editors[t].get_text() for t in win.tab_manager.get_all_tab_ids()}


@pytest.fixture
def restoring(make_window, tmp_path, monkeypatch):
    root, make = make_window
    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: True)
    f = tmp_path / "shared.py"
    f.write_text("base\n")
    win = make("w.json")
    return win, f


def test_two_crashed_windows_of_one_file_keep_both_texts(restoring):
    win, f = restoring
    leave_copy(f, "base\nedit one\n")
    leave_copy(f, "base\nedit two\n")
    assert win._recovery.offer_restore() == 2
    texts = tab_texts(win)
    assert sorted(texts.values()) == ["base\nedit one\n", "base\nedit two\n"]
    own = win._find_tab_for_path(str(f))
    assert texts[own] == "base\nedit two\n"  # the newest copy takes the file's own tab
    (other,) = [t for t in texts if t != own]
    assert win.tab_manager.get_tab_filepath(other) is None  # cannot overwrite the file
    assert "recovered" in win.tab_manager._titles[other].lower()
    assert win.tab_manager.is_modified(own) and win.tab_manager.is_modified(other)
    assert f.read_text() == "base\n"
    assert all(p.name.startswith(win._recovery.store.instance) for p in copies())


def test_identical_crashed_copies_are_merged(restoring):
    win, f = restoring
    leave_copy(f, "base\nsame\n")
    leave_copy(f, "base\nsame\n")
    leave_copy(None, "scratch\n")
    leave_copy(None, "scratch\n")
    win._recovery.offer_restore()
    assert sorted(tab_texts(win).values()) == ["base\nsame\n", "scratch\n"]


def test_restore_keeps_the_users_own_unsaved_edits(restoring):
    win, f = restoring
    tab, ed = open_dirty(win, f, disk="base\n", typed="mine\n")
    leave_copy(f, "base\ntheirs one\n")
    leave_copy(f, "base\ntheirs two\n")
    win._recovery.offer_restore()
    texts = tab_texts(win)
    assert texts[tab] == "base\nmine\n"
    assert sorted(v for t, v in texts.items() if t != tab) == ["base\ntheirs one\n", "base\ntheirs two\n"]
    assert all(win.tab_manager.get_tab_filepath(t) is None for t in texts if t != tab)


def test_a_copy_that_fails_to_restore_stays_on_disk(restoring, monkeypatch):
    win, f = restoring
    leave_copy(f, "base\ngood\n")
    leave_copy(None, "boom\n")
    real = win._recovery._restore

    def flaky(record, *a, **k):
        if record["text"] == "boom\n":
            raise RuntimeError("cannot build tab")
        return real(record, *a, **k)

    monkeypatch.setattr(win._recovery, "_restore", flaky)
    assert win._recovery.offer_restore() == 1
    assert "base\ngood\n" in tab_texts(win).values()
    left = RecoveryStore(recovery_dir()).claim_orphans()
    assert [r["text"] for o in left for _, r in o.files] == ["boom\n"]

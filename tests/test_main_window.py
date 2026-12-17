"""Tests for MainWindow quit/save/callback-error handling."""

import os
import tkinter as tk
from tkinter import messagebox

import pytest

from idlenext.core.settings import Settings
from idlenext.ui.main_window import MainWindow


@pytest.fixture
def env(tmp_path, monkeypatch):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    settings = Settings(tmp_path / "settings.json")
    win = MainWindow(root, settings)
    yield root, win
    try:
        win.shell.shutdown()
        root.destroy()
    except tk.TclError:
        pass


def open_modified(win, path, text="x = 1\n"):
    path.write_text("old\n", encoding="utf-8")
    win._open_file(str(path))
    tab_id = win.tab_manager.get_current_tab_id()
    editor = win._editors[tab_id]
    editor.set_text(text)
    win.tab_manager.set_modified(tab_id, True)
    return tab_id, editor


def test_exit_cancel_aborts_quit_and_keeps_tabs_usable(env, tmp_path, monkeypatch):
    root, win = env
    t1, e1 = open_modified(win, tmp_path / "a.py", "a = 1\n")
    t2, e2 = open_modified(win, tmp_path / "b.py", "b = 2\n")
    answers = iter([True, None])  # save first tab, cancel on second
    monkeypatch.setattr(messagebox, "askyesnocancel", lambda *a, **k: next(answers))
    destroyed = []
    monkeypatch.setattr(win.parent, "destroy", lambda: destroyed.append(1))

    win._exit()

    assert not destroyed
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == "a = 1\n"
    # Both editors still registered: the cancelled quit must not orphan tab 1
    assert t1 in win._editors and t2 in win._editors


def test_exit_saves_and_destroys_and_kills_children(env, tmp_path, monkeypatch):
    root, win = env
    open_modified(win, tmp_path / "a.py", "a = 1\n")
    monkeypatch.setattr(messagebox, "askyesnocancel", lambda *a, **k: True)
    win.shell.run_selection("1")
    root.update()
    worker = win.shell._worker
    destroyed = []
    monkeypatch.setattr(win.parent, "destroy", lambda: destroyed.append(1))

    win._exit()

    assert destroyed
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == "a = 1\n"
    assert worker.popen.poll() is not None


def test_failed_save_does_not_truncate_existing_file(env, tmp_path, monkeypatch):
    root, win = env
    tab_id, editor = open_modified(win, tmp_path / "a.py", "new\n")
    errors = []
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **k: errors.append(a))

    def boom(fd):
        raise OSError("disk full")
    monkeypatch.setattr(os, "fsync", boom)

    assert win._do_save(tab_id, str(tmp_path / "a.py")) is False
    assert errors
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == "old\n"
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".idlenext-")] == []


def test_save_preserves_file_mode_and_content(env, tmp_path):
    root, win = env
    p = tmp_path / "a.py"
    p.write_text("old\n", encoding="utf-8")
    os.chmod(p, 0o755)
    win._open_file(str(p))
    tab_id = win.tab_manager.get_current_tab_id()
    win._editors[tab_id].set_text("héllo\n")
    assert win._do_save(tab_id, str(p))
    assert p.read_text(encoding="utf-8") == "héllo\n"
    assert os.stat(p).st_mode & 0o777 == 0o755


def test_callback_exception_is_surfaced(env, monkeypatch):
    root, win = env
    shown = []
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **k: shown.append(a))

    def bad():
        raise ValueError("kaboom")
    root.after(0, bad)
    for _ in range(5):
        root.update()
    assert shown and "kaboom" in shown[0][1]


def test_open_preserves_crlf_and_bom_on_save(env, tmp_path):
    root, win = env
    p = tmp_path / "c.py"
    p.write_bytes(b"\xef\xbb\xbfa = 1\r\nb = 2\r\n")
    win._open_file(str(p))
    tab_id = win.tab_manager.get_current_tab_id()
    ed = win._editors[tab_id]
    assert ed.file_newline == "\r\n" and ed.file_encoding == "utf-8-sig"
    assert "\r" not in ed.get_text()
    assert win._do_save(tab_id, str(p))
    assert p.read_bytes() == b"\xef\xbb\xbf" + ed.get_text().replace("\n", "\r\n").encode()


def test_open_latin1_file_warns_and_roundtrips(env, tmp_path, monkeypatch):
    root, win = env
    warned = []
    monkeypatch.setattr(messagebox, "showwarning", lambda *a, **k: warned.append(a))
    p = tmp_path / "l.py"
    p.write_bytes(b"s = '\xe9'\n")
    win._open_file(str(p))
    tab_id = win.tab_manager.get_current_tab_id()
    assert warned
    assert win._do_save(tab_id, str(p))
    assert p.read_bytes() == b"s = '\xe9'\n"


def test_restore_last_project(env, tmp_path):
    root, win = env
    win.settings.set("last_project", str(tmp_path))
    win._restore_last_project()
    assert win._project_path == str(tmp_path)
    win._project_path = None
    win.settings.set("last_project", str(tmp_path / "gone"))
    win._restore_last_project()
    assert win._project_path is None


def test_modified_events_use_one_debounced_timer(env, monkeypatch):
    root, win = env
    tab_id = win.tab_manager.get_current_tab_id()
    calls = []
    orig = win._run_modified_timer
    monkeypatch.setattr(win, "_run_modified_timer",
                        lambda t: (calls.append(t), orig(t)))
    for _ in range(50):
        win._on_editor_modified(tab_id, True)
    assert len(win._modified_timers) == 1
    end = __import__("time").monotonic() + 1.5
    while __import__("time").monotonic() < end:
        root.update()
        __import__("time").sleep(0.01)
    assert calls == [tab_id]
    assert win._modified_timers == {}


def test_close_cancels_pending_timer(env, monkeypatch):
    root, win = env
    tab_id = win.tab_manager.get_current_tab_id()
    win._on_editor_modified(tab_id, False)
    assert tab_id in win._modified_timers
    win.tab_manager.remove_tab(tab_id)
    assert tab_id not in win._modified_timers


def test_save_as_onto_open_path_is_refused(env, tmp_path, monkeypatch):
    root, win = env
    (tmp_path / "a.py").write_text("a\n", encoding="utf-8")
    win._open_file(str(tmp_path / "a.py"))
    win._new_file()
    t2 = win.tab_manager.get_current_tab_id()
    win._editors[t2].set_text("other\n")
    errors = []
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **k: errors.append(a))
    from tkinter import filedialog
    monkeypatch.setattr(filedialog, "asksaveasfilename",
                        lambda **k: str(tmp_path / "a.py"))
    assert win._save_file_as() is False
    assert errors
    assert (tmp_path / "a.py").read_text(encoding="utf-8") == "a\n"


def test_save_all_reports_failure(env, tmp_path, monkeypatch):
    root, win = env
    t1, _ = open_modified(win, tmp_path / "a.py")
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **k: None)
    monkeypatch.setattr(win, "_do_save", lambda *a: False)
    assert win._save_all() is False
    monkeypatch.undo()
    assert win._save_all() is True


def test_debug_events_are_marshalled_via_queue(env, monkeypatch):
    import threading
    root, win = env
    seen = []
    monkeypatch.setattr(win, "_handle_debug_event",
                        lambda e: seen.append((e, threading.current_thread())))
    t = threading.Thread(target=win._on_debug_event, args=("evt",))
    t.start()
    t.join()
    assert seen == []  # nothing ran on the worker thread
    import time
    end = time.monotonic() + 2
    while not seen and time.monotonic() < end:
        root.update()
        time.sleep(0.01)
    assert seen[0][0] == "evt"
    assert seen[0][1] is threading.main_thread()


def test_destroy_cancels_debug_poll(env):
    root, win = env
    assert win._debug_poll_id is not None
    win.destroy()
    assert win._debug_poll_id is None
    root.update()


def test_start_debug_refused_while_running(env, tmp_path, monkeypatch):
    root, win = env
    infos = []
    monkeypatch.setattr(messagebox, "showinfo", lambda *a, **k: infos.append(a))
    monkeypatch.setattr(type(win.debugger), "is_running", property(lambda s: True))
    started = []
    monkeypatch.setattr(win.debugger, "start_file", lambda p: started.append(p))
    win._start_debug()
    assert infos and not started


def test_breakpoints_follow_line_edits(env, tmp_path):
    root, win = env
    p = tmp_path / "bp.py"
    p.write_text("a\nb\nc\nd\ne\n", encoding="utf-8")
    win._open_file(str(p))
    tab_id = win.tab_manager.get_current_tab_id()
    ed = win._editors[tab_id]
    fp = str(p)
    win.breakpoint_manager.add(fp, 2)
    win.breakpoint_manager.add(fp, 4)
    lines = lambda: sorted(win.breakpoint_manager.get_lines_for_file(fp))

    ed.text.insert("1.0", "new\n")              # Enter at col 0 of line 1
    assert lines() == [3, 5]
    assert ed.line_numbers._breakpoints == {3, 5}   # markers re-synced
    ed.text.insert("3.1", "\n")                 # Enter mid line 3: bp stays on 3
    assert lines() == [3, 6]
    ed.text.delete("4.0", "5.0")                # delete line 4
    assert lines() == [3, 5]
    win.breakpoint_manager.add(fp, 4)
    ed.text.delete("4.0", "5.0")                # delete line 4 holding a bp
    assert lines() == [3, 4]
    ed.text.insert("4.0", "q\n")                # restore line count
    assert lines() == [3, 5]
    ed.text.delete("1.0", "4.0")                # delete lines 1-3 incl. bp on 3
    assert lines() == [2]
    ed.text.insert("end-1c", "x")               # no newline: no change
    assert lines() == [2]


def test_set_text_does_not_wipe_breakpoints(env, tmp_path):
    root, win = env
    p = tmp_path / "bp.py"
    p.write_text("a\nb\n", encoding="utf-8")
    win._open_file(str(p))
    ed = win._editors[win.tab_manager.get_current_tab_id()]
    win.breakpoint_manager.add(str(p), 2)
    ed.set_text("a\nb\nc\n")
    assert win.breakpoint_manager.get_lines_for_file(str(p)) == {2} or \
        sorted(win.breakpoint_manager.get_lines_for_file(str(p))) == [2]


def test_undo_of_newline_shifts_breakpoints(env, tmp_path):
    root, win = env
    p = tmp_path / "bp.py"
    p.write_text("a\nb\nc\n", encoding="utf-8")
    win._open_file(str(p))
    ed = win._editors[win.tab_manager.get_current_tab_id()]
    win.breakpoint_manager.add(str(p), 3)
    ed.text.mark_set("insert", "1.1")
    ed.text.insert("insert", "\n")
    ed.text.edit_separator()
    assert sorted(win.breakpoint_manager.get_lines_for_file(str(p))) == [4]
    ed.text.edit_undo()
    assert sorted(win.breakpoint_manager.get_lines_for_file(str(p))) == [3]


def _search_and_wait(root, d, query):
    import time
    d.search_var.set(query)
    d._do_search()
    end = time.monotonic() + 5
    while time.monotonic() < end and d.search_btn.instate(["disabled"]):
        root.update()
        time.sleep(0.02)


def test_replace_all_skips_dirty_and_reloads_clean_open_files(env, tmp_path, monkeypatch):
    root, win = env
    clean = tmp_path / "clean.py"
    dirty = tmp_path / "dirty.py"
    closed = tmp_path / "closed.py"
    for f in (clean, dirty, closed):
        f.write_text("needle\n", encoding="utf-8")
    win._open_file(str(clean))
    win._open_file(str(dirty))
    dtab = win.tab_manager.get_current_tab_id()
    win._editors[dtab].text.insert("end-1c", "unsaved\n")
    win.tab_manager.set_modified(dtab, True)

    win._project_path = str(tmp_path)
    win._show_search_in_files()
    d = win._search_in_files_dialog
    _search_and_wait(root, d, "needle")
    d.replace_var.set("PIN")
    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: True)
    warned = []
    monkeypatch.setattr(messagebox, "showwarning", lambda *a, **k: warned.append(a))
    d._do_replace_all()

    assert clean.read_text(encoding="utf-8") == "PIN\n"
    assert closed.read_text(encoding="utf-8") == "PIN\n"
    assert dirty.read_text(encoding="utf-8") == "needle\n"  # untouched
    assert warned and "dirty.py" in warned[0][1]
    ctab = win._find_tab_for_path(str(clean))
    assert win._editors[ctab].get_text() == "PIN\n"       # reloaded
    assert not win.tab_manager.is_modified(ctab)
    assert "unsaved" in win._editors[dtab].get_text()      # edits kept
    d.destroy()


def test_real_debug_run_output_reaches_shell(env, tmp_path):
    import time
    root, win = env
    script = tmp_path / "dbg.py"
    script.write_text("import sys\nprint('hello-out')\nprint('hello-err', file=sys.stderr)\n",
                      encoding="utf-8")
    win._open_file(str(script))
    seen = []
    orig = win._handle_debug_event
    win._handle_debug_event = lambda e: (seen.append(e.type), orig(e))
    win._start_debug()
    end = time.monotonic() + 15
    shell_text = lambda: win.shell.text.get("1.0", "end-1c")
    while time.monotonic() < end and "[Debug session finished]" not in shell_text():
        root.update()
        time.sleep(0.02)
    assert "line" not in seen  # no breakpoints: runs straight through
    out = shell_text()
    assert "hello-out" in out and "hello-err" in out
    assert "[Debug session finished]" in out
    # stderr chunk is styled as an error
    ranges = win.shell.text.tag_ranges("stderr")
    assert any("hello-err" in win.shell.text.get(ranges[i], ranges[i + 1])
               for i in range(0, len(ranges), 2))
    assert not win.debugger.is_running
    win.debugger.stop()


def _pump(root, cond, timeout=15.0):
    import time
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        root.update()
        if cond():
            return True
        time.sleep(0.02)
    return False


def _type_in_shell(win, line):
    win.shell.text.mark_set("insert", "end-1c")
    win.shell.text.insert("insert", line)
    win.shell._on_return(None)


def test_shell_line_reaches_debuggee_stdin_and_releases_after(env, tmp_path):
    root, win = env
    p = tmp_path / "ask.py"
    p.write_text("print('got', input())\n", encoding="utf-8")
    win._open_file(str(p))
    win._start_debug()
    assert win.shell._stdin_target is not None
    _type_in_shell(win, "ping")
    assert _pump(root, lambda: "got ping" in win.shell.text.get("1.0", "end"))
    assert _pump(root, lambda: win.shell._stdin_target is None)


def test_step_into_without_session_starts_paused_on_entry(env, tmp_path):
    root, win = env
    p = tmp_path / "two.py"
    p.write_text("x = 1\ny = 2\n", encoding="utf-8")
    win._open_file(str(p))
    win._debug_step()
    assert _pump(root, lambda: win.debugger.is_running and win.debugger._session.paused)
    assert win.debug_panel is not None
    win._stop_debug()


def test_f11_steps_when_debugging_else_toggles_zen(env, monkeypatch):
    root, win = env
    steps, zen = [], []
    monkeypatch.setattr(win.debugger, "step", lambda: steps.append(1))
    monkeypatch.setattr(win, "_toggle_zen_mode", lambda: zen.append(1))
    monkeypatch.setattr(type(win.debugger), "is_running", property(lambda s: True))
    win._on_f11()
    monkeypatch.setattr(type(win.debugger), "is_running", property(lambda s: False))
    win._on_f11()
    assert steps == [1] and zen == [1]
    root.event_generate("<F11>")  # binding is wired to the handler without error


def test_open_file_status_bar_matches_editor_cursor(env, tmp_path):
    root, win = env
    path = tmp_path / "f.py"
    path.write_text("\n".join(f"x{i} = {i}" for i in range(90)) + "\n")
    win._open_file(str(path))
    root.update()
    editor = win._get_current_editor()
    line, col = editor.get_cursor_position()
    assert (line, col) == (1, 1)
    assert win.status_bar.position_var.get() == "Ln 1, Col 1"
    editor.text.mark_set("insert", "42.4")
    root.update()
    assert win.status_bar.position_var.get() == "Ln 42, Col 5"


def _surface_colors(root):
    """Map widget path -> (background, foreground) for every widget."""
    from tkinter import ttk
    style = ttk.Style(root)
    out = {}

    def walk(w):
        bg = fg = None
        if isinstance(w, ttk.Widget):
            st = w.cget("style") or w.winfo_class()
            bg = style.lookup(st, "background")
            fg = style.lookup(st, "foreground")
        else:
            for opt in ("bg", "background"):
                try:
                    bg = w.cget(opt)
                    break
                except tk.TclError:
                    pass
            try:
                fg = w.cget("fg")
            except tk.TclError:
                pass
        out[str(w)] = (bg, fg)
        for c in w.winfo_children():
            walk(c)

    walk(root)
    return out


def test_theme_roundtrip_returns_every_surface_to_light(env, tmp_path):
    from idlenext.ui import design
    root, win = env
    path = tmp_path / "f.py"
    path.write_text("x = 1\n")
    win._open_file(str(path))

    def set_mode(mode):
        win.settings.set("theme", mode)
        win._apply_theme()
        root.update()

    set_mode("light")
    light = _surface_colors(root)
    assert design.mode(root) == "light"
    set_mode("dark")
    dark = _surface_colors(root)
    assert design.mode(root) == "dark"
    assert dark != light
    set_mode("light")
    assert design.mode(root) == "light"
    back = _surface_colors(root)
    stale = {k: (light[k], back[k]) for k in light if k in back and light[k] != back[k]}
    assert not stale, stale


def test_sidebar_headers_align_with_outline_and_edges(env):
    root, win = env
    root.geometry("1200x800")
    root.deiconify()
    root.update()
    assert win.filetree.winfo_rooty() == win.symbol_browser.winfo_rooty()
    assert win.filetree.winfo_rootx() == win.sidebar.winfo_rootx()


def _palette_action(win, name):
    """Return the callback the command palette would run for a command name."""
    matches = [c for c in win._get_all_commands() if c.name == name]
    assert len(matches) == 1, name
    return matches[0].callback


@pytest.mark.parametrize("name, var_name, panel_is_shown, starts_shown", [
    ("Toggle sidebar", "_sidebar_var",
     lambda w: str(w.sidebar) in w.main_paned.panes(), True),
    ("Toggle outline", "_outline_var",
     lambda w: str(w.outline_frame) in w.main_paned.panes(), True),
    ("Toggle shell", "_shell_var",
     lambda w: str(w.shell_frame) in w.center_paned.panes(), True),
    ("Toggle debug panel", "_debug_var",
     lambda w: str(w.debug_panel) in w.sidebar_notebook.tabs(), False),
])
def test_palette_pane_toggle_flips_panel_and_variable(env, name, var_name,
                                                      panel_is_shown, starts_shown):
    root, win = env
    var = getattr(win, var_name)
    action = _palette_action(win, name)
    assert var.get() is starts_shown
    assert panel_is_shown(win) is starts_shown

    action()
    assert var.get() is (not starts_shown)
    assert panel_is_shown(win) is (not starts_shown)

    action()
    assert var.get() is starts_shown
    assert panel_is_shown(win) is starts_shown


def test_palette_minimap_toggle_reaches_open_editor(env, tmp_path):
    root, win = env
    win._new_file()
    editor = win._get_current_editor()
    action = _palette_action(win, "Toggle minimap")
    assert editor._minimap_visible is False

    action()
    assert win._minimap_var.get() is True
    assert editor._minimap_visible is True

    action()
    assert win._minimap_var.get() is False
    assert editor._minimap_visible is False


# The vertical sash handle (about 5 px) sits between editor and shell and
# takes its share of the centre column, so shell heights read 5 px short.
SIZE_TOLERANCE = 6


@pytest.fixture
def make_window(tmp_path):
    """Build a mapped MainWindow whose settings are given as keyword arguments."""
    built = []

    def make(geometry="1200x800", **values):
        try:
            root = tk.Tk()
        except tk.TclError:
            pytest.skip("no display")
        root.withdraw()
        root.geometry(geometry)
        settings = Settings(tmp_path / "settings.json")
        for key, value in values.items():
            settings.set(key, value, save=False)
        win = MainWindow(root, settings)
        built.append((root, win))
        root.deiconify()
        root.update()
        return root, win

    yield make
    for root, win in built:
        try:
            win.shell.shutdown()
            root.destroy()
        except tk.TclError:
            pass


def test_first_layout_uses_saved_sidebar_width_and_shell_height(make_window):
    root, win = make_window(sidebar_width=300, shell_height=150)
    assert abs(win.sidebar.winfo_width() - 300) <= SIZE_TOLERANCE
    assert abs(win.shell_frame.winfo_height() - 150) <= SIZE_TOLERANCE


def test_oversized_shell_height_leaves_editor_its_minimum_height(make_window):
    root, win = make_window(shell_height=900)
    center_h = win.center_paned.winfo_height()
    assert win.editor_frame.winfo_height() >= 150 - SIZE_TOLERANCE
    assert abs(win.shell_frame.winfo_height() - (center_h - 150)) <= SIZE_TOLERANCE


def test_preferences_apply_resizes_only_when_saved_value_changes(make_window):
    root, win = make_window(sidebar_width=250, shell_height=200)

    win.settings.set("sidebar_width", 320, save=False)
    win._apply_theme()
    root.update()
    assert abs(win.sidebar.winfo_width() - 320) <= SIZE_TOLERANCE

    # The user drags the sash; a theme switch must not undo it
    win.main_paned.sashpos(0, 410)
    root.update()
    dragged = win.sidebar.winfo_width()
    win._set_theme("dark")
    root.update()
    assert abs(win.sidebar.winfo_width() - dragged) <= SIZE_TOLERANCE


def test_new_and_opened_editors_show_minimap_when_setting_is_on(make_window, tmp_path):
    root, win = make_window(show_minimap=True)
    assert win._minimap_var.get() is True

    win._new_file()
    assert win._get_current_editor()._minimap_visible is True

    path = tmp_path / "sample.py"
    path.write_text("x = 1\n", encoding="utf-8")
    win._open_file(str(path))
    assert win._get_current_editor()._minimap_visible is True


def test_minimap_is_off_by_default(make_window, tmp_path):
    root, win = make_window()
    assert win._minimap_var.get() is False
    win._new_file()
    assert win._get_current_editor()._minimap_visible is False
    assert Settings(tmp_path / "fresh.json").get("show_minimap") is False


def test_small_window_at_startup_keeps_editor_visible(make_window):
    root, win = make_window(geometry="600x400", sidebar_width=500, shell_height=900)
    # The minimum is measured between the sash handles, so allow for the two handles
    assert win.editor_frame.winfo_width() >= 200 - 2 * SIZE_TOLERANCE
    assert win.editor_frame.winfo_height() >= 150 - SIZE_TOLERANCE


def _shown(root, widget):
    root.deiconify()
    widget.focus_force()
    root.update()


def test_edit_menu_acts_on_the_shell_when_it_has_focus(env):
    root, win = env
    editor = win._get_current_editor()
    editor.set_text("editor text")
    win.shell.text.insert("end-1c", "typed")
    win.shell.text.tag_add("sel", "end-6c", "end-1c")
    _shown(root, win.shell.text)
    root.clipboard_clear()
    win._copy()
    root.update()
    assert root.clipboard_get() == "typed"
    win.shell.text.tag_remove("sel", "1.0", "end")
    win._select_all()
    assert win.shell.text.tag_ranges("sel")
    assert not editor.text.tag_ranges("sel")


def test_edit_menu_still_targets_the_shell_after_the_menu_took_focus(env):
    root, win = env
    win._get_current_editor().set_text("editor text")
    win.shell.text.insert("end-1c", "typed")
    win.shell.text.tag_add("sel", "end-6c", "end-1c")
    _shown(root, win.shell.text)
    menu = tk.Menu(root, tearoff=0)
    menu.focus_force()
    root.update()
    root.clipboard_clear()
    win._copy()
    root.update()
    assert root.clipboard_get() == "typed"


def test_edit_menu_acts_on_the_editor_when_it_has_focus(env):
    root, win = env
    editor = win._get_current_editor()
    editor.set_text("editor text")
    _shown(root, editor.text)
    win._select_all()
    assert editor.text.tag_ranges("sel")
    assert not win.shell.text.tag_ranges("sel")
    root.clipboard_clear()
    win._copy()
    root.update()
    assert root.clipboard_get().startswith("editor text")


def test_sidebar_width_changed_while_hidden_applies_when_shown(make_window):
    root, win = make_window(sidebar_width=250, shell_height=200)
    win._sidebar_var.set(False)
    win._toggle_sidebar()
    root.update()
    win.settings.set("sidebar_width", 380, save=False)
    win._apply_theme()
    win._sidebar_var.set(True)
    win._toggle_sidebar()
    root.update()
    assert abs(win.sidebar.winfo_width() - 380) <= SIZE_TOLERANCE


def test_shell_height_changed_while_hidden_applies_when_shown(make_window):
    root, win = make_window(sidebar_width=250, shell_height=200)
    win._shell_var.set(False)
    win._toggle_shell()
    root.update()
    win.settings.set("shell_height", 320, save=False)
    win._apply_theme()
    win._shell_var.set(True)
    win._toggle_shell()
    root.update()
    assert abs(win.shell_frame.winfo_height() - 320) <= SIZE_TOLERANCE

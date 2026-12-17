"""Debugger UI driven through the real MainWindow and a real debuggee process."""

import os
import time
import tkinter as tk

import pytest

from idlenext.core.settings import Settings
from idlenext.ui import design
from idlenext.ui.main_window import MainWindow


@pytest.fixture
def env(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    win = MainWindow(root, Settings(tmp_path / "settings.json"))
    yield root, win
    try:
        win.debugger.stop()
        win.shell.shutdown()
        root.destroy()
    except tk.TclError:
        pass


def pump(root, cond, timeout=20.0, what="condition"):
    """Run the Tk event loop until cond() is truthy (events arrive via after())."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        root.update()
        value = cond()
        if value:
            return value
        time.sleep(0.01)
    raise AssertionError("timed out waiting for " + what)


def make(tmp_path, name, body):
    p = tmp_path / name
    p.write_text(body, encoding="utf-8")
    return str(p)


def arrows(win):
    return sorted(os.path.basename(e.filepath) for e in win._editors.values()
                  if e.line_numbers._current_line is not None)


def current(win):
    ed = win._get_current_editor()
    return (os.path.basename(ed.filepath), ed.line_numbers._current_line) if ed else None


TWO_FILES = {
    "helper.py": "def f():\n    a = 1\n    return a\n",
    "main.py": "import helper\nvalue = helper.f()\nprint(value)\n",
}


def start_in_main(env, tmp_path, bp_line=2):
    """Open main.py with a breakpoint on bp_line and run until it pauses there."""
    root, win = env
    paths = {n: make(tmp_path, n, b) for n, b in TWO_FILES.items()}
    win._open_file(paths["main.py"])
    win.breakpoint_manager.add(paths["main.py"], bp_line)
    win._start_debug()
    pump(root, lambda: current(win) == ("main.py", bp_line), what="pause in main.py")
    return root, win, paths


def test_only_one_arrow_after_stepping_into_another_file(env, tmp_path):
    root, win, _ = start_in_main(env, tmp_path)
    win._debug_step()
    pump(root, lambda: current(win) == ("helper.py", 2), what="step into helper.py")
    assert arrows(win) == ["helper.py"]


def test_paused_line_is_highlighted_in_theme_colour(env, tmp_path):
    root, win, _ = start_in_main(env, tmp_path)
    ed = win._get_current_editor()
    assert [str(i) for i in ed.text.tag_ranges("debug_line")] == ["2.0", "3.0"]
    assert ed.text.tag_cget("debug_line", "background") == design.current(ed)["debug_line_bg"]
    win._debug_step()
    pump(root, lambda: current(win) == ("helper.py", 2), what="step")
    main_ed = [e for e in win._editors.values() if e.filepath and e.filepath.endswith("main.py")][0]
    assert not main_ed.text.tag_ranges("debug_line")
    win._stop_debug()
    assert not win._get_current_editor().text.tag_ranges("debug_line")


def local_names(win):
    tree = win.debug_panel.variables_tree
    locals_node = tree.get_children()[0]
    return [tree.item(c, "text") for c in tree.get_children(locals_node)]


def select_stack_row(win, row):
    """Select a row the way a click does: virtual events need a mapped window."""
    win.winfo_toplevel().deiconify()
    win.update()
    box = win.debug_panel.stack_list
    box.selection_clear(0, tk.END)
    box.selection_set(row)
    box.event_generate("<<ListboxSelect>>")
    win.update()


def test_clicking_a_stack_frame_opens_its_file_line_and_variables(env, tmp_path):
    root, win, _ = start_in_main(env, tmp_path)
    win._debug_step()
    pump(root, lambda: current(win) == ("helper.py", 2), what="step into helper.py")
    win._debug_step()
    pump(root, lambda: current(win) == ("helper.py", 3), what="second step")
    assert local_names(win) == ["a"]
    assert win.debug_panel.stack_list.get(0, tk.END)[0].startswith("f (helper.py")

    select_stack_row(win, 1)  # innermost first: row 1 is the <module> caller
    assert current(win) == ("main.py", 2)
    assert arrows(win) == ["main.py"]
    assert "helper" in local_names(win) and "a" not in local_names(win)
    ed = win._get_current_editor()
    assert ed.get_cursor_position()[0] == 2

    select_stack_row(win, 0)
    assert current(win) == ("helper.py", 3)
    assert local_names(win) == ["a"]


def menu_entries(win, title):
    """label -> accelerator for a top-level menu of the menubar."""
    bar = win.menubar
    for i in range(bar.index("end") + 1):
        if bar.type(i) == "cascade" and bar.entrycget(i, "label") == title:
            menu = bar.nametowidget(bar.entrycget(i, "menu"))
            return {menu.entrycget(j, "label"): menu.entrycget(j, "accelerator")
                    for j in range(menu.index("end") + 1) if menu.type(j) == "command"}
    raise AssertionError("no menu " + title)


def shell_text(win):
    return win.shell.text.get("1.0", "end-1c")


def test_pause_is_in_menu_palette_and_has_a_key(env):
    _, win = env
    assert menu_entries(win, "Debug")["Pause"] == "F6"
    assert any(c.name == "Pause debugging" for c in win._get_all_commands())
    assert win.parent.bind("<F6>")


def test_pause_button_stops_a_busy_program(env, tmp_path):
    root, win = env
    path = make(tmp_path, "busy.py",
                "def spin():\n    print('ready', flush=True)\n    while True:\n        pass\nspin()\n")
    win._open_file(path)
    win._start_debug()
    panel = win.debug_panel
    pump(root, lambda: "ready" in shell_text(win), what="program output")
    assert str(panel.btn_pause.cget("state")) == "normal"
    panel.btn_pause.invoke()
    assert "Pausing" in panel.status_label.cget("text")
    assert str(panel.btn_pause.cget("state")) == "disabled"
    pump(root, lambda: panel._state == "paused", what="pause")
    assert current(win)[0] == "busy.py" and current(win)[1] in (3, 4)
    assert str(panel.btn_pause.cget("state")) == "disabled"
    assert str(panel.btn_continue.cget("state")) == "normal"
    win._debug_continue()
    pump(root, lambda: panel._state == "running", what="running again")
    assert str(panel.btn_pause.cget("state")) == "normal"


def test_uncaught_exception_pauses_with_stack_and_continue_ends_session(env, tmp_path):
    root, win = env
    path = make(tmp_path, "boom.py",
                "def f():\n    z = 5\n    raise ValueError('bad')\nf()\n")
    win._open_file(path)
    win._start_debug()
    panel = win.debug_panel
    pump(root, lambda: current(win) == ("boom.py", 3), what="pause at the raising line")
    assert panel._state == "paused" and "ValueError: bad" in panel.status_label.cget("text")
    assert local_names(win) == ["z"]
    states = {n: str(getattr(panel, n).cget("state"))
              for n in ("btn_continue", "btn_step", "btn_step_over", "btn_step_out", "btn_stop")}
    assert states == {"btn_continue": "normal", "btn_step": "disabled",
                      "btn_step_over": "disabled", "btn_step_out": "disabled",
                      "btn_stop": "normal"}
    win._debug_continue()
    pump(root, lambda: "[Debug session finished] (exit code 1)" in shell_text(win),
         what="end line with exit code")
    err = shell_text(win)
    assert "ValueError: bad" in err and "_child.py" not in err and "bdb.py" not in err


def test_session_end_line_shows_exit_code_of_sys_exit(env, tmp_path):
    root, win = env
    win._open_file(make(tmp_path, "quit.py", "import sys\nsys.exit('went wrong')\n"))
    win._start_debug()
    pump(root, lambda: "[Debug session finished] (exit code 1)" in shell_text(win),
         what="end line with exit code")
    assert "went wrong" in shell_text(win)

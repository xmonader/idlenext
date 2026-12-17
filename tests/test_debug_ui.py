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
    # The cursor is on the paused line too: its tint must not cover this one
    shown = [t for t in ed.text.tag_names("2.0") if ed.text.tag_cget(t, "background")]
    assert "current_line" in shown and shown[-1] == "debug_line", shown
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


# -- breakpoint markers, menu and condition editing ---------------------------

def show(win, size="900x600"):
    top = win.winfo_toplevel()
    top.geometry(size)
    top.deiconify()
    win.update()


BP_SRC = "".join(f"x{i} = {i}\n" for i in range(1, 9))


def open_bp_file(win, tmp_path, name="bps.py"):
    path = make(tmp_path, name, BP_SRC)
    win._open_file(path)
    show(win)
    return path, win._get_current_editor()


def line_y(ed, line):
    x, y, w, h = ed.text.bbox(f"{line}.0")
    return y + h // 2


def test_gutter_draws_distinct_markers_for_conditional_and_disabled(env, tmp_path):
    _, win = env
    path, ed = open_bp_file(win, tmp_path)
    mgr = win.breakpoint_manager
    mgr.add(path, 2)
    mgr.add(path, 3, condition="x3 > 1")
    mgr.add(path, 4)
    mgr.enable(path, 4, False)
    mgr.add(path, 5, condition="x5")
    mgr.enable(path, 5, False)
    win.update()
    g = ed.line_numbers
    by_line = {}
    for item in g.find_withtag("breakpoint"):
        x0, y0, x1, y1 = g.bbox(item)
        centre = (y0 + y1) / 2
        line = min(range(1, 9), key=lambda n: abs(line_y(ed, n) - centre))
        by_line[line] = (g.type(item), g.itemcget(item, "fill") != "", set(g.gettags(item)))
    assert by_line[2][:2] == ("oval", True)                       # plain: filled circle
    assert by_line[3][:2] == ("polygon", True)                    # conditional: filled diamond
    assert by_line[4][:2] == ("oval", False)                      # disabled: hollow circle
    assert by_line[5][:2] == ("polygon", False)                   # disabled conditional: hollow diamond
    assert "breakpoint_conditional" in by_line[3][2] and "breakpoint_disabled" in by_line[4][2]
    assert len({v[:2] for v in by_line.values()}) == 4


def test_right_click_on_gutter_reports_line_and_position(env, tmp_path):
    _, win = env
    _, ed = open_bp_file(win, tmp_path)
    got = []
    ed.set_breakpoint_menu_callback(lambda line, x, y: got.append((line, x, y)))
    ed.line_numbers.event_generate("<Button-3>", x=6, y=line_y(ed, 4), rootx=0, rooty=0)
    assert [g[0] for g in got] == [4]


def menu_labels(menu):
    return [menu.entrycget(i, "label") for i in range(menu.index("end") + 1)
            if menu.type(i) == "command"]


def test_menu_without_breakpoint_offers_plain_and_conditional_add(env, tmp_path):
    _, win = env
    path, _ = open_bp_file(win, tmp_path)
    menu = win._breakpoint_menu(path, 3)
    assert menu_labels(menu) == ["Add breakpoint", "Add conditional breakpoint\u2026"]
    menu.invoke(0)
    assert win.breakpoint_manager.has(path, 3)


def test_menu_edits_condition_through_dialog_and_validates(env, tmp_path):
    root, win = env
    path, _ = open_bp_file(win, tmp_path)
    mgr = win.breakpoint_manager
    mgr.add(path, 3)
    menu = win._breakpoint_menu(path, 3)
    assert menu_labels(menu) == ["Edit condition\u2026", "Disable breakpoint", "Remove breakpoint"]
    menu.invoke(0)
    dlg = win._condition_dialog
    dlg.cond_var.set("x3 >")
    dlg.buttons["OK"].invoke()
    assert dlg.winfo_exists() and dlg.error_var.get()          # syntax error keeps it open
    assert mgr.get(path, 3).condition is None
    dlg.cond_var.set("x3 > 1")
    dlg.buttons["OK"].invoke()
    assert mgr.get(path, 3).condition == "x3 > 1"
    assert not dlg.winfo_exists()
    # empty text clears the condition
    win._breakpoint_menu(path, 3).invoke(0)
    assert win._condition_dialog.cond_var.get() == "x3 > 1"
    win._condition_dialog.cond_var.set("  ")
    win._condition_dialog.buttons["OK"].invoke()
    assert mgr.get(path, 3).condition is None


def test_menu_disables_enables_and_removes(env, tmp_path):
    _, win = env
    path, _ = open_bp_file(win, tmp_path)
    mgr = win.breakpoint_manager
    mgr.add(path, 3)
    win._breakpoint_menu(path, 3).invoke(1)
    assert mgr.get(path, 3).enabled is False
    menu = win._breakpoint_menu(path, 3)
    assert menu_labels(menu)[1] == "Enable breakpoint"
    menu.invoke(1)
    assert mgr.get(path, 3).enabled is True
    win._breakpoint_menu(path, 3).invoke(2)
    assert not mgr.has(path, 3)


def test_breakpoint_list_shows_condition_and_disabled_and_has_a_context_menu(env, tmp_path):
    _, win = env
    path, _ = open_bp_file(win, tmp_path)
    mgr = win.breakpoint_manager
    mgr.add(path, 2)
    mgr.add(path, 3, condition="x3 > 1")
    mgr.add(path, 4)
    mgr.enable(path, 4, False)
    win._debug_var.set(True)
    win._toggle_debug()
    show(win, "1000x1000")
    lst = win.debug_panel.breakpoints_list
    assert lst.get(0, tk.END) == ("bps.py:2", "bps.py:3  if x3 > 1", "bps.py:4  (disabled)")
    shown = []
    win.debug_panel._on_breakpoint_menu = lambda fp, line, x, y: shown.append((fp, line))
    win.debug_panel._on_breakpoint_context(SimpleNamespaceEvent(lst, 1))
    assert shown == [(path, 3)]
    assert lst.curselection() == (1,)


class SimpleNamespaceEvent:
    """Right-click event on listbox row ``row`` (coordinates of that row)."""

    def __init__(self, box, row):
        box.update_idletasks()
        bx, by, bw, bh = box.bbox(row)
        self.x, self.y = bx + 2, by + bh // 2
        self.x_root, self.y_root = box.winfo_rootx() + self.x, box.winfo_rooty() + self.y


# -- evaluate box and failing conditions ---------------------------------------

NESTED_SRC = ("def inner(n):\n    local_in = n * 10\n    return local_in\n\n"
              "def outer():\n    local_out = 7\n    return inner(local_out)\n\nouter()\n")


def start_nested(env, tmp_path):
    root, win = env
    path = make(tmp_path, "nested.py", NESTED_SRC)
    win._open_file(path)
    win.breakpoint_manager.add(path, 3)
    win._start_debug()
    pump(root, lambda: current(win) == ("nested.py", 3), what="pause in inner")
    return root, win, path


def submit(panel, text):
    """Type into the box and press Enter."""
    panel.winfo_toplevel().deiconify()
    panel.update()
    panel.eval_var.set(text)
    panel.eval_entry.focus_force()
    panel.update()
    panel.eval_entry.event_generate("<Return>")
    panel.update()


def eval_text(panel):
    return panel.eval_result.cget("text")


def test_evaluate_box_uses_selected_frame_and_stays_off_the_tk_thread(env, tmp_path):
    import threading
    root, win, _ = start_nested(env, tmp_path)
    panel = win.debug_panel
    assert str(panel.eval_entry.cget("state")) == "normal"
    seen = []
    real = win.debugger.evaluate
    win.debugger.evaluate = lambda *a, **k: (
        seen.append(threading.current_thread() is threading.main_thread()), real(*a, **k))[1]
    win.winfo_toplevel().deiconify()
    win.update()
    submit(panel, "local_in")
    pump(root, lambda: eval_text(panel) == "local_in = 70", what="innermost result")
    select_stack_row(win, 1)  # outer()
    submit(panel, "local_out + 1")
    pump(root, lambda: eval_text(panel) == "local_out + 1 = 8", what="outer frame result")
    submit(panel, "local_in")
    pump(root, lambda: "NameError" in eval_text(panel), what="error text")
    assert seen == [False, False, False]


def test_slow_evaluation_does_not_block_the_ui(env, tmp_path):
    root, win, _ = start_nested(env, tmp_path)
    panel = win.debug_panel
    win.winfo_toplevel().deiconify()
    win.update()
    t0 = time.monotonic()
    submit(panel, "__import__('time').sleep(1.0) or 5")
    assert time.monotonic() - t0 < 0.5, "evaluate blocked the Tk thread"
    assert "Evaluating" in eval_text(panel)
    pump(root, lambda: eval_text(panel).endswith("= 5"), what="slow result")


def test_evaluate_box_disabled_unless_paused(env, tmp_path):
    root, win, _ = start_nested(env, tmp_path)
    panel = win.debug_panel
    win._debug_continue()
    pump(root, lambda: panel._state == "stopped", what="session end")
    assert str(panel.eval_entry.cget("state")) == "disabled"


def test_failing_condition_stops_and_explains(env, tmp_path):
    root, win = env
    path = make(tmp_path, "cond.py", "a = 1\nb = a + 1\nprint(b)\n")
    win._open_file(path)
    win.breakpoint_manager.add(path, 2, condition="missing_name > 1")
    win._start_debug()
    pump(root, lambda: current(win) == ("cond.py", 2), what="stop on bad condition")
    status = win.debug_panel.status_label.cget("text")
    assert "condition" in status.lower() and "NameError" in status
    text = shell_text(win)
    assert "missing_name > 1" in text and "NameError" in text


def test_right_click_in_gutter_opens_menu_for_that_file_and_line(env, tmp_path):
    _, win = env
    path, ed = open_bp_file(win, tmp_path)
    shown = []
    win._popup_breakpoint_menu = lambda fp, line, x, y: shown.append((fp, line))
    ed.line_numbers.event_generate("<Button-3>", x=6, y=line_y(ed, 5))
    assert shown == [(path, 5)]


def test_starting_again_right_after_stop_gives_a_working_session(env, tmp_path, monkeypatch):
    """Stop then F5 at once: no "already running" box, and the old end does not reset the new run."""
    root, win, _ = start_in_main(env, tmp_path)
    boxes = []
    monkeypatch.setattr("idlenext.ui.main_window.messagebox.showinfo",
                        lambda *a, **k: boxes.append(a))
    win._stop_debug()
    win._start_debug()
    assert boxes == []
    pump(root, lambda: current(win) == ("main.py", 2), what="pause of the second session")
    for _ in range(30):  # any late event of the first session would arrive here
        root.update()
        time.sleep(0.01)
    assert win.debugger.is_running
    assert win.debug_panel._state == "paused"
    assert current(win) == ("main.py", 2)

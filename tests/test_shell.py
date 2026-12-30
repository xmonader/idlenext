"""Tests for the subprocess-backed Python shell."""

import os
import sys
import textwrap
import time
import tkinter as tk

import pytest

from idlenext.ui.shell import PythonShell, MAX_LINES


@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    r.withdraw()
    yield r
    r.destroy()


@pytest.fixture
def shell(root):
    s = PythonShell(root)
    s.pack()
    yield s
    s.shutdown()


def wait_until(root, cond, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        root.update()
        if cond():
            return True
        time.sleep(0.01)
    return False


def content(shell):
    return shell.text.get("1.0", "end-1c")


def type_line(shell, line):
    shell.text.insert("end-1c", line)
    shell._on_return(None)


def idle(root, shell):
    """Wait for any previous command to finish before typing the next."""
    assert wait_until(root, lambda: not shell._worker_busy)


def test_repl_expression_and_state(root, shell):
    type_line(shell, "x = 41")
    idle(root, shell)
    type_line(shell, "x + 1")
    assert wait_until(root, lambda: "42" in content(shell))


def test_repl_multiline_block(root, shell):
    for line in ("def f():", "    return 7", "", "print(f())"):
        type_line(shell, line)
        idle(root, shell)
    assert wait_until(root, lambda: "\n7\n" in content(shell))


def test_user_code_does_not_run_in_ide_process(root, shell):
    shell.run_selection("import os; print(os.getpid())")
    assert wait_until(root, lambda: content(shell).rstrip().endswith(">>>"))
    assert str(os.getpid()) not in content(shell)


def test_infinite_loop_does_not_freeze_and_can_be_stopped(root, shell):
    shell.run_selection("while True: pass")
    root.update()
    assert shell.is_running()
    worker = shell._worker
    shell.stop()
    assert not shell.is_running()
    assert worker.popen.poll() is not None
    shell.run_selection("print('alive')")
    assert wait_until(root, lambda: "alive" in content(shell))


def test_syntax_error_reported_on_stderr(root, shell):
    shell.run_selection("def (")
    assert wait_until(root, lambda: "SyntaxError" in content(shell))
    assert shell.text.tag_ranges("stderr")


def test_sys_exit_keeps_shell_alive(root, shell):
    shell.run_selection("import sys; sys.exit(3)")
    assert wait_until(root, lambda: "SystemExit raised" in content(shell))
    shell.run_selection("print('still')")
    assert wait_until(root, lambda: "still" in content(shell))


def test_input_reads_typed_line(root, shell):
    shell.run_selection("name = input('who? '); print('hi', name)")
    assert wait_until(root, lambda: "who?" in content(shell))
    type_line(shell, "bob")
    assert wait_until(root, lambda: "hi bob" in content(shell))


def test_run_file_cwd_interpreter_and_exit(root, shell, tmp_path):
    script = tmp_path / "s.py"
    script.write_text(textwrap.dedent("""
        import os, sys
        print(os.getcwd()); print(sys.executable); print("é")
        sys.exit(5)
    """), encoding="utf-8")
    shell.run_file(str(script))
    assert wait_until(root, lambda: "exited with code 5" in content(shell))
    out = content(shell)
    assert str(tmp_path) in out
    assert sys.executable in out
    assert "é" in out
    assert wait_until(root, lambda: not shell.is_running())


def test_run_file_stdin_roundtrip(root, shell, tmp_path):
    script = tmp_path / "s.py"
    script.write_text("print('got', input())\n", encoding="utf-8")
    shell.run_file(str(script))
    assert shell.is_running()
    type_line(shell, "ping")
    assert wait_until(root, lambda: "got ping" in content(shell))
    assert wait_until(root, lambda: not shell.is_running())


def test_rerun_kills_previous_process(root, shell, tmp_path):
    script = tmp_path / "loop.py"
    script.write_text("import time\nwhile True: time.sleep(0.1)\n",
                      encoding="utf-8")
    shell.run_file(str(script))
    first = shell._worker
    shell.run_file(str(script))
    assert first.popen.poll() is not None
    assert shell._worker is not first
    shell.stop()
    assert shell._worker is None


def test_shutdown_kills_processes_and_joins_threads(root, tmp_path):
    s = PythonShell(root)
    script = tmp_path / "loop.py"
    script.write_text("while True: pass\n", encoding="utf-8")
    s.run_file(str(script))
    worker = s._worker
    s.shutdown()
    assert worker.popen.poll() is not None
    assert not worker._watcher.is_alive()
    s.destroy()


def test_destroy_kills_child_and_cancels_pump(root, tmp_path):
    s = PythonShell(root)
    s.pack()
    script = tmp_path / "loop.py"
    script.write_text("while True: pass\n", encoding="utf-8")
    s.run_file(str(script))
    proc = s._worker
    s.destroy()
    assert proc.popen.poll() is not None
    root.update()  # a stale after() callback would raise here


def test_missing_file_reports_error(root, shell, tmp_path):
    shell.run_file(str(tmp_path / "nope.py"))
    assert "file not found" in content(shell)
    assert not shell.is_running()


def test_flood_output_is_bounded_and_ui_stays_responsive(root, shell, tmp_path):
    script = tmp_path / "flood.py"
    script.write_text(
        "for i in range(MAXL * 3):\n    print('line', i)\n".replace(
            "MAXL", str(MAX_LINES)), encoding="utf-8")
    shell.run_file(str(script))
    ticks = 0
    end = time.monotonic() + 60
    while shell.is_running() and time.monotonic() < end:
        root.update()
        ticks += 1
    assert not shell.is_running()
    assert ticks > 10  # event loop kept turning while output streamed
    lines = int(shell.text.index("end-1c").split(".")[0])
    assert lines <= MAX_LINES + 5
    assert f"line {MAX_LINES * 3 - 1}" in shell.full_text()


def test_reset_clears_state(root, shell):
    type_line(shell, "y = 1")
    assert wait_until(root, lambda: not shell._worker_busy)
    shell.reset()
    type_line(shell, "print(y)")
    assert wait_until(root, lambda: "NameError" in content(shell))


def test_stdin_target_receives_lines_and_eof_instead_of_repl(root, shell):
    got, closed = [], []
    shell.set_stdin_target(lambda t: got.append(t) or True, lambda: closed.append(1))
    type_line(shell, "1 + 1")
    assert got == ["1 + 1\n"]
    assert not shell._worker_busy and shell._worker is None
    assert shell._on_eof(None) == "break" and closed == [1]
    shell.set_stdin_target()
    assert shell._on_eof(None) is None


def test_stop_button_follows_running_state(root, shell, tmp_path):
    script = tmp_path / "slow.py"
    script.write_text("import time\nprint('go', flush=True)\ntime.sleep(30)\n")
    states = []
    shell.set_running_callback(lambda running, label: states.append((running, label)))
    assert str(shell.btn_stop.cget("state")) == "disabled"
    shell.run_file(str(script))
    assert str(shell.btn_stop.cget("state")) == "normal"
    assert wait_until(root, lambda: "go" in content(shell))
    assert states[-1] == (True, "slow.py")
    shell.btn_stop.invoke()
    assert str(shell.btn_stop.cget("state")) == "disabled"
    assert states[-1] == (False, "")
    assert "[Stopped]" in content(shell)


def test_header_buttons_clear_and_restart(root, shell):
    shell.run_selection("x = 41")
    assert wait_until(root, lambda: not shell.is_running())
    shell.btn_clear.invoke()
    assert "Python 3" not in content(shell)
    shell.btn_restart.invoke()
    assert "Interpreter reset." in content(shell)
    shell.run_selection("print('x' in dir())")
    assert wait_until(root, lambda: "False" in content(shell))


def test_output_tag_colours_follow_appearance(root, shell):
    from idlenext.ui import design
    design.apply_appearance(root, "light")
    root.update()
    light = {t: shell.text.tag_cget(t, "foreground")
             for t in ("prompt", "stdout", "stderr", "system")}
    assert light["stderr"] == design.LIGHT["error"]
    assert light["prompt"] == design.LIGHT["accent_text"]
    assert light["system"] == design.LIGHT["text_muted"]
    design.apply_appearance(root, "dark")
    root.update()
    for tag, key in (("prompt", "accent_text"), ("stdout", "text"),
                     ("stderr", "error"), ("system", "text_muted")):
        assert shell.text.tag_cget(tag, "foreground") == design.DARK[key]
    assert shell.text.cget("background") == design.DARK["panel_bg"]
    assert shell.text.cget("selectbackground") == design.DARK["selection_bg"]
    assert light["stderr"] != shell.text.tag_cget("stderr", "foreground")


def test_banner_is_one_muted_line(shell):
    first = shell.text.get("1.0", "2.0")
    assert first.startswith("Python 3.") and "Ctrl+C" in first
    assert "system" in shell.text.tag_names("1.0")


def test_write_system_uses_muted_system_tag(shell):
    shell.write_system("Debugging hello.py…\n")
    idx = shell.text.search("Debugging hello.py", "1.0")
    assert idx
    assert "system" in shell.text.tag_names(idx)
    assert "stdout" not in shell.text.tag_names(idx)


# Multi-statement paste

def paste_and_return(root, shell, text):
    """Put text in the input area like a paste, then press the real Return key."""
    shell.text.insert("end-1c", text)
    focus_text(root, shell)
    shell.text.event_generate("<Return>")


def focus_text(root, shell):
    root.deiconify()
    shell.text.focus_force()
    assert wait_until(root, lambda: root.focus_get() is shell.text, timeout=3)


def test_paste_statements_run_in_order_with_expression_echo(root, shell):
    paste_and_return(root, shell, "x = 1\nx + 1\nprint('a')\nx + 2")
    assert wait_until(root, lambda: "2\na\n3\n" in content(shell))
    assert "SyntaxError" not in content(shell)


def test_paste_compound_blocks_without_blank_lines(root, shell):
    src = ("def f(a):\n    return a * 2\nfor i in range(2):\n    print(f(i))\n"
           "if True:\n    print('yes')\nelse:\n    print('no')\nf(21)")
    paste_and_return(root, shell, src)
    assert wait_until(root, lambda: "0\n2\nyes\n42\n" in content(shell))
    assert "Error" not in content(shell)


def test_paste_compound_blocks_with_blank_lines(root, shell):
    src = ("def f(a):\n    return a * 2\n\nfor i in range(2):\n    print(f(i))\n\n"
           "f(21)\n")
    paste_and_return(root, shell, src)
    assert wait_until(root, lambda: "0\n2\n42\n" in content(shell))
    assert "Error" not in content(shell)


def test_paste_keeps_multiline_strings_and_brackets_together(root, shell):
    src = 'x = """a\nb"""\ny = [1,\n2]\nprint(x, y)'
    paste_and_return(root, shell, src)
    assert wait_until(root, lambda: "a\nb [1, 2]\n" in content(shell))


def test_paste_incomplete_last_block_continues_at_prompt(root, shell):
    paste_and_return(root, shell, "a = 5\ndef g():")
    assert wait_until(root, lambda: content(shell).endswith("... "))
    idle(root, shell)
    type_line(shell, "    return a")
    idle(root, shell)
    type_line(shell, "")
    idle(root, shell)
    type_line(shell, "g()")
    assert wait_until(root, lambda: content(shell).rstrip().endswith("5\n>>>"))


def test_paste_stops_at_first_runtime_error(root, shell):
    paste_and_return(root, shell, "print(10 + 1)\n1/0\nprint(10 + 12)")
    assert wait_until(root, lambda: "ZeroDivisionError" in content(shell))
    idle(root, shell)
    assert "\n11\n" in content(shell) and "22" not in content(shell)


def test_paste_stops_at_first_syntax_error(root, shell):
    paste_and_return(root, shell, "print(10 + 1)\nx = = 2\nprint(10 + 12)")
    assert wait_until(root, lambda: "SyntaxError" in content(shell))
    idle(root, shell)
    assert "\n11\n" in content(shell) and "22" not in content(shell)
    assert "multiple statements" not in content(shell)


# Run Selection on indented code

def run_selection_output(root, shell, source):
    before = len(content(shell))
    shell.run_selection(source)
    assert wait_until(root, lambda: not shell.is_running())
    return content(shell)[before:]


def test_run_selection_indented_block(root, shell):
    out = run_selection_output(root, shell, "    x = 20\n    if x:\n        print(x + 1)\n")
    assert "IndentationError" not in out and "\n21\n" in out


def test_run_selection_keeps_multiline_string_contents(root, shell):
    src = "    s = '''a\n  b\n        c'''\n    print(repr(s))\n"
    out = run_selection_output(root, shell, src)
    assert "'a\\n  b\\n        c'" in out


def test_run_selection_first_line_starts_at_the_code(root, shell):
    # Selection began at "x", so only the later lines carry the indentation.
    src = "x = 20\n        y = x + 1\n        print(y)"
    out = run_selection_output(root, shell, src)
    assert "IndentationError" not in out and "\n21\n" in out


def test_run_selection_first_line_starts_part_way_through_indent(root, shell):
    src = "    x = 20\n        if x:\n            print(x + 1)\n        print(x + 2)"
    out = run_selection_output(root, shell, src)
    assert "Error" not in out and "\n21\n22\n" in out


def test_run_selection_unindented_code_is_untouched(root, shell):
    src = "def f():\n    return 5\nprint(f())"
    out = run_selection_output(root, shell, src)
    assert "Error" not in out and "\n5\n" in out


def test_run_selection_real_syntax_error_is_still_reported(root, shell):
    out = run_selection_output(root, shell, "    x = = 1\n    y = 2")
    assert "SyntaxError" in out and "IndentationError" not in out


# Command channel is separate from user stdin

def test_command_while_input_waits_is_refused_and_never_reaches_user_code(root, shell):
    shell.run_selection("n = input('name? ')")
    assert wait_until(root, lambda: "name?" in content(shell))
    shell.run_selection("print('sneaky')")
    assert "busy" in content(shell)
    type_line(shell, "bob")
    assert wait_until(root, lambda: not shell.is_running())
    out = run_selection_output(root, shell, "print(repr(n))")
    assert "'bob'" in out and "cmd" not in out
    assert "sneaky" not in content(shell).replace("print('sneaky')", "")


def test_raw_stdin_reads_get_only_typed_text(root, shell):
    shell.run_selection("import os\nraw = os.read(0, 100)")
    root.update()
    shell.run_selection("print('queued')")
    assert "busy" in content(shell)
    type_line(shell, "hello")
    assert wait_until(root, lambda: not shell.is_running())
    out = run_selection_output(root, shell, "print(raw)")
    assert "b'hello\\n'" in out


def test_ctrl_c_at_continuation_prompt_resets_pending_block(root, shell):
    type_line(shell, "if 1:")
    idle(root, shell)
    assert wait_until(root, lambda: content(shell).endswith("... "))
    focus_text(root, shell)
    shell.text.event_generate("<Control-c>")
    assert content(shell).endswith(">>> ")
    paste_and_return(root, shell, "print(10 + 1)")
    assert wait_until(root, lambda: "\n11\n" in content(shell))
    assert "SyntaxError" not in content(shell)


# Ctrl+C copies when text is selected

def select_text(shell, needle):
    idx = shell.text.search(needle, "1.0")
    assert idx
    shell.text.tag_add("sel", idx, f"{idx}+{len(needle)}c")


def test_ctrl_c_with_selection_copies_and_does_not_interrupt(root, shell):
    shell.run_selection("import time\nprint('started')\ntime.sleep(30)")
    assert wait_until(root, lambda: "started" in content(shell))
    select_text(shell, "started")
    root.clipboard_clear()
    focus_text(root, shell)
    shell.text.event_generate("<Control-c>")
    root.update()
    assert root.clipboard_get() == "started"
    assert shell.is_running()
    assert "KeyboardInterrupt" not in content(shell)


def test_ctrl_c_without_selection_still_interrupts(root, shell):
    shell.run_selection("import time\nprint('started')\ntime.sleep(30)")
    assert wait_until(root, lambda: "started" in content(shell))
    shell.text.tag_remove("sel", "1.0", "end")
    focus_text(root, shell)
    shell.text.event_generate("<Control-c>")
    assert wait_until(root, lambda: "KeyboardInterrupt" in content(shell))
    assert wait_until(root, lambda: not shell.is_running())


# History above the prompt is read-only by every route

def history(shell):
    return shell.text.get("1.0", "prompt_end")


def arm(root, shell, typed="abc"):
    """Focus the shell, add typed input after the prompt, return the history."""
    shell.text.insert("end-1c", typed)
    focus_text(root, shell)
    return history(shell)


def select_across_prompt(shell):
    """Select from inside the banner through the typed input."""
    shell.text.tag_add("sel", "1.3", "end-1c")
    shell.text.mark_set("insert", "end-1c")


@pytest.mark.parametrize("event", ["<BackSpace>", "<Delete>", "<<Cut>>", "<Control-x>",
                                   "<<Clear>>"])
def test_deleting_a_selection_over_the_prompt_only_removes_typed_text(root, shell, event):
    before = arm(root, shell)
    select_across_prompt(shell)
    shell.text.event_generate(event)
    root.update()
    assert history(shell) == before
    assert shell._get_current_command() == ""


def test_typing_over_a_selection_over_the_prompt_replaces_only_typed_text(root, shell):
    before = arm(root, shell)
    select_across_prompt(shell)
    shell.text.event_generate("<KeyPress-Z>")
    root.update()
    assert history(shell) == before
    assert shell._get_current_command() == "Z"


def test_keyboard_paste_over_a_selection_over_the_prompt(root, shell):
    before = arm(root, shell)
    root.clipboard_clear()
    root.clipboard_append("PASTED")
    select_across_prompt(shell)
    shell.text.mark_set("insert", "1.5")
    shell.text.event_generate("<<Paste>>")
    root.update()
    assert history(shell) == before
    assert shell._get_current_command() == "PASTED"


def test_keyboard_paste_with_cursor_in_history_goes_to_the_input(root, shell):
    before = arm(root, shell)
    root.clipboard_clear()
    root.clipboard_append("PASTED")
    shell.text.mark_set("insert", "1.5")
    shell.text.event_generate("<<Paste>>")
    root.update()
    assert history(shell) == before
    assert shell._get_current_command().endswith("PASTED")


def test_middle_click_paste_over_history_goes_to_the_input(root, shell):
    before = arm(root, shell)
    shell.text.tag_add("sel", "1.0", "1.6")
    root.update()
    x, y, _, _ = shell.text.bbox("1.8")
    shell.text.event_generate("<ButtonPress-2>", x=x, y=y)
    shell.text.event_generate("<ButtonRelease-2>", x=x, y=y)
    root.update()
    assert history(shell) == before
    assert "Python" in shell._get_current_command()


@pytest.mark.parametrize("event", ["<Control-h>", "<Control-k>", "<Control-d>",
                                   "<Control-t>", "<Control-o>", "<BackSpace>",
                                   "<Delete>"])
@pytest.mark.parametrize("where", ["1.4", "prompt_end"])
def test_tk_class_shortcuts_cannot_change_history(root, shell, event, where):
    before = arm(root, shell, typed="")
    shell.text.mark_set("insert", where)
    shell.text.event_generate(event)
    root.update()
    assert history(shell) == before


def test_guard_covers_direct_widget_commands(root, shell):
    before = arm(root, shell)
    shell.text.delete("1.0", "end-1c")
    shell.text.delete("1.2")
    shell.text.insert("1.2", "XX")
    shell.text.replace("1.0", "1.4", "YY")
    assert history(shell) == before
    assert shell._get_current_command() == ""


def test_internal_clear_and_trim_still_work(root, shell):
    shell.text.insert("end-1c", "abc")
    shell.clear()
    assert "Python 3" not in content(shell)
    assert content(shell) == ">>> "


# Shell font preferences

def actual_font(widget):
    import tkinter.font as tkfont
    return tkfont.Font(root=widget, font=widget.cget("font")).actual()


def test_shell_uses_font_preferences_and_applies_them_live(root, tmp_path):
    from idlenext.core.settings import Settings
    settings = Settings(tmp_path / "settings.json")
    settings.set("shell_font_family", "DejaVu Sans Mono", save=False)
    settings.set("shell_font_size", 17, save=False)
    s = PythonShell(root, settings=settings)
    s.pack()
    try:
        font = actual_font(s.text)
        assert font["family"] == "DejaVu Sans Mono" and font["size"] == 17
        settings.set("shell_font_family", "Noto Sans Mono", save=False)
        settings.set("shell_font_size", 9, save=False)
        s.set_theme()
        font = actual_font(s.text)
        assert font["family"] == "Noto Sans Mono" and font["size"] == 9
    finally:
        s.shutdown()


def test_shell_font_is_independent_of_editor_font(root, tmp_path):
    from idlenext.core.settings import Settings
    from idlenext.ui import design
    settings = Settings(tmp_path / "settings.json")
    settings.set("shell_font_size", 19, save=False)
    s = PythonShell(root, settings=settings)
    try:
        assert actual_font(s.text)["size"] == 19
        assert design.font(s, "code").actual()["size"] != 19
    finally:
        s.shutdown()


# The guard must never end Tk's main loop

@pytest.mark.parametrize("where", ["1.4", "prompt_end"])
@pytest.mark.parametrize("event", ["<<Cut>>", "<<Copy>>", "<<Paste>>", "<Control-x>",
                                   "<Control-c>", "<Control-t>", "<Delete>"])
def test_mainloop_survives_edit_events_without_selection(root, shell, event, where):
    arm(root, shell, typed="")
    shell.text.tag_remove("sel", "1.0", "end")
    shell.text.mark_set("insert", where)
    alive = []
    root.after(50, lambda: shell.text.event_generate(event))
    root.after(300, lambda: (alive.append(1), root.quit()))
    root.mainloop()
    assert alive


def test_invalid_index_from_python_still_raises_tclerror(root, shell):
    with pytest.raises(tk.TclError):
        shell.text.get("nosuchmark")
    with pytest.raises(tk.TclError):
        shell.text.delete("nosuchmark")
    with pytest.raises(tk.TclError):
        shell.text.insert("nosuchmark", "x")


def test_abbreviated_subcommands_are_guarded(root, shell):
    before = arm(root, shell)
    shell.text.tk.call(shell.text._w, "del", "1.0", "end-1c")
    shell.text.tk.call(shell.text._w, "ins", "1.0", "ZZ")
    shell.text.tk.call(shell.text._w, "rep", "1.0", "1.2", "ZZ")
    assert history(shell) == before


def test_guard_commands_removed_on_destroy(root):
    s = PythonShell(root)
    name = s.text._w
    s.shutdown()
    s.destroy()
    assert not root.tk.call("info", "commands", name)
    assert not root.tk.call("info", "commands", name + "_idlenext_guard")


def test_banner_names_ctrl_c_and_ctrl_d(root, shell):
    banner = content(shell).splitlines()[0]
    assert "Ctrl+C to interrupt" in banner
    assert "Ctrl+D to end input" in banner, banner


def press_ctrl_d(root, shell):
    focus_text(root, shell)
    # Ctrl+D ends a read that is pending; wait until the worker reports one.
    wait_until(root, lambda: shell._reading is not None, 3)
    shell.text.event_generate("<Control-d>")
    root.update()


def test_ctrl_d_ends_stdin_read_and_the_shell_keeps_working(root, shell):
    shell.run_selection("import sys\ndata = sys.stdin.read()\nprint('read', repr(data))")
    assert wait_until(root, lambda: shell.is_running())
    type_line(shell, "hello")
    press_ctrl_d(root, shell)
    assert wait_until(root, lambda: "read 'hello\\n'" in content(shell))
    assert wait_until(root, lambda: not shell.is_running())
    shell.run_selection("print('again', input())")
    assert wait_until(root, lambda: shell.is_running())
    type_line(shell, "next")
    assert wait_until(root, lambda: "again next" in content(shell))


def test_ctrl_d_makes_input_raise_eoferror_once(root, shell):
    shell.run_selection("try:\n    input()\nexcept EOFError:\n    print('got eof')")
    assert wait_until(root, lambda: shell.is_running())
    press_ctrl_d(root, shell)
    assert wait_until(root, lambda: "got eof" in content(shell))
    assert wait_until(root, lambda: not shell.is_running())
    shell.run_selection("print('line', input())")
    assert wait_until(root, lambda: shell.is_running())
    type_line(shell, "ok")
    assert wait_until(root, lambda: "line ok" in content(shell))


def test_ctrl_d_at_an_idle_prompt_sends_nothing_to_the_next_input(root, shell):
    press_ctrl_d(root, shell)
    shell.run_selection("print('line', input())")
    assert wait_until(root, lambda: shell.is_running())
    type_line(shell, "ok")
    assert wait_until(root, lambda: "line ok" in content(shell))


def test_ctrl_d_while_busy_but_not_reading_leaves_no_marker_for_the_next_run(root, shell):
    shell.run_selection("import time\nprint('sleeping')\ntime.sleep(1.5)")
    assert wait_until(root, lambda: "sleeping" in content(shell), 20)
    assert shell._reading is None
    focus_text(root, shell)
    shell.text.event_generate("<Control-d>")
    assert wait_until(root, lambda: not shell.is_running(), 20)
    shell.run_selection("print('line', input())")
    assert wait_until(root, lambda: shell._reading is not None)
    type_line(shell, "ok")
    assert wait_until(root, lambda: "line ok" in content(shell))
    assert "EOFError" not in content(shell)


def test_ctrl_d_keeps_text_typed_but_not_sent(root, shell):
    shell.run_selection("print('got', repr(input()))")
    assert wait_until(root, lambda: shell._reading is not None)
    shell.text.insert("end-1c", "half")
    press_ctrl_d(root, shell)
    assert shell._get_current_command() == "half"
    assert shell._reading is not None
    shell._on_return(None)
    assert wait_until(root, lambda: "got 'half'" in content(shell))


def test_stale_eof_marker_is_dropped_by_the_worker(root, shell):
    # A marker naming a read that already ended must not end a later read.
    shell.run_selection("print('a', input())\nprint('b', input())")
    assert wait_until(root, lambda: shell._reading == 1)
    type_line(shell, "one")
    assert wait_until(root, lambda: shell._reading == 2)
    shell._worker.send_eof(1)
    type_line(shell, "two")
    assert wait_until(root, lambda: "b two" in content(shell))
    assert "EOFError" not in content(shell)


def test_stdin_has_the_usual_text_file_surface(root, shell):
    shell.run_selection(
        "import sys\n"
        "print(sys.stdin.name, sys.stdin.mode, sys.stdin.encoding, sys.stdin.isatty(),"
        " sys.stdin.readable(), sys.stdin.closed, sys.stdin.buffer.name)\n"
        "print('bin', sys.stdin.buffer.readline())\n"
        "print('lines', [l for l in sys.stdin])\n"
        "sys.stdin.close()")
    assert wait_until(root, lambda: shell._reading is not None)
    type_line(shell, "h\u00e9")
    assert wait_until(root, lambda: "bin b'h\\xc3\\xa9\\n'" in content(shell))
    assert wait_until(root, lambda: shell._reading is not None)
    type_line(shell, "x")
    type_line(shell, "y")
    assert wait_until(root, lambda: shell._reading == 4)
    press_ctrl_d(root, shell)
    assert wait_until(root, lambda: "lines ['x\\n', 'y\\n']" in content(shell))
    assert "<stdin> r utf-8 False True False <stdin>" in content(shell)
    assert wait_until(root, lambda: not shell.is_running())
    assert "Error" not in content(shell)


def test_ctrl_c_traceback_shows_no_worker_frames(root, shell):
    shell.run_selection("import time\nprint('started')\ntime.sleep(30)")
    assert wait_until(root, lambda: "started" in content(shell), 30)
    shell._on_interrupt(None)
    assert wait_until(root, lambda: not shell.is_running(), 15)
    text = content(shell)
    assert "KeyboardInterrupt" in text
    assert "_on_sigint" not in text and "<string>" not in text, text
    assert "line 3, in <module>" in text


def test_ctrl_c_works_when_the_ide_itself_started_with_sigint_ignored(root):
    # A parent that ignores SIGINT (nohup, a background job) passes that on to
    # child processes; the worker must still react to Ctrl+C.
    import signal
    old = signal.signal(signal.SIGINT, signal.SIG_IGN)
    s = PythonShell(root)
    s.pack()
    try:
        s.run_selection("import time\nprint('started')\ntime.sleep(30)")
        assert wait_until(root, lambda: "started" in content(s), 30)
        s._on_interrupt(None)
        assert wait_until(root, lambda: "KeyboardInterrupt" in content(s), 15)
        assert wait_until(root, lambda: not s.is_running(), 15)
    finally:
        signal.signal(signal.SIGINT, old)
        s.shutdown()


def test_ctrl_c_before_the_worker_has_started_the_command_is_not_lost(root):
    s = PythonShell(root)
    s.pack()
    try:
        s.run_selection("import time\ntime.sleep(30)")
        s._on_interrupt(None)  # the interpreter is still starting up
        assert wait_until(root, lambda: "KeyboardInterrupt" in content(s), 30)
        assert wait_until(root, lambda: not s.is_running(), 15)
        assert "Interpreter exited" not in content(s)
        type_line(s, "1 + 1")
        assert wait_until(root, lambda: "\n2\n" in content(s))
    finally:
        s.shutdown()


def test_a_stray_sigint_while_the_worker_is_idle_does_not_kill_it(root, shell):
    shell.run_selection("print('up')")
    assert wait_until(root, lambda: "up" in content(shell))
    assert wait_until(root, lambda: not shell.is_running())
    shell._worker.interrupt()
    time.sleep(0.3)
    type_line(shell, "2 + 2")
    assert wait_until(root, lambda: "\n4\n" in content(shell))
    assert "Interpreter exited" not in content(shell)


def test_ctrl_d_just_before_the_read_starts_ends_that_read_only(root, shell):
    shell.run_selection("import time\nprint('soon')\ntime.sleep(1)\n"
                        "try:\n    input()\nexcept EOFError:\n    print('got eof')\n"
                        "print('second', input())")
    assert wait_until(root, lambda: "soon" in content(shell), 20)
    assert shell._reading is None
    focus_text(root, shell)
    shell.text.event_generate("<Control-d>")
    assert wait_until(root, lambda: "got eof" in content(shell), 10)
    assert wait_until(root, lambda: shell._reading == 2)
    type_line(shell, "ok")
    assert wait_until(root, lambda: "second ok" in content(shell))

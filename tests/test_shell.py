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
    assert wait_until(root, lambda: "exit code 5" in content(shell))
    out = content(shell)
    assert str(tmp_path) in out
    assert sys.executable in out
    assert "é" in out
    assert shell._script is None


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
    first = shell._script
    shell.run_file(str(script))
    assert first.popen.poll() is not None
    assert shell._script is not first
    shell.stop()
    assert shell._script is None


def test_shutdown_kills_processes_and_joins_threads(root, tmp_path):
    s = PythonShell(root)
    script = tmp_path / "loop.py"
    script.write_text("while True: pass\n", encoding="utf-8")
    s.run_file(str(script))
    s.run_selection("1")
    proc, worker = s._script, s._worker
    s.shutdown()
    for p in (proc, worker):
        assert p.popen.poll() is not None
        assert not p._watcher.is_alive()
    s.destroy()


def test_destroy_kills_child_and_cancels_pump(root, tmp_path):
    s = PythonShell(root)
    s.pack()
    script = tmp_path / "loop.py"
    script.write_text("while True: pass\n", encoding="utf-8")
    s.run_file(str(script))
    proc = s._script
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
    assert f"line {MAX_LINES * 3 - 1}" in content(shell)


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
    root.update()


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

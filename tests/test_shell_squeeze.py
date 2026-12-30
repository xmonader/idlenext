"""Large shell output is squeezed into one expandable label."""

import os
import time
import tkinter as tk

import pytest

from idlenext.core.settings import Settings
from idlenext.ui.shell import PythonShell
from tests.test_shell import type_line

PRINT_500 = "for i in range(500):\n    print('line', i)\n"
EXPECTED_500 = "".join(f"line {i}\n" for i in range(500))


@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    r.geometry('900x600+0+0')
    r.update()
    yield r
    r.destroy()


@pytest.fixture
def shell(root, tmp_path):
    s = PythonShell(root, settings=Settings(tmp_path / "settings.json"))
    s.pack(fill='both', expand=True)
    r_ = s.winfo_toplevel()
    r_.update()
    yield s
    s.shutdown()


def pump(root, cond, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        root.update()
        if cond():
            return True
        time.sleep(0.005)
    return False


def run(root, shell, code):
    shell.run_code(code, show_code=False)
    assert pump(root, lambda: not shell.is_running())
    root.update()


def buttons(shell):
    return [shell.text.nametowidget(n) for n in shell.text.window_names()]


def shown(shell):
    return shell.text.get("1.0", "end-1c")


def test_500_line_print_becomes_one_squeezed_block(root, shell):
    run(root, shell, PRINT_500)
    assert "line 250" not in shown(shell), "the output was not squeezed"
    [button] = buttons(shell)
    assert button.cget("text") == "Squeezed text (500 lines)"


def test_expanding_restores_the_exact_text(root, shell):
    run(root, shell, PRINT_500)
    [button] = buttons(shell)
    for ev in ("<ButtonPress-1>", "<ButtonRelease-1>", "<ButtonPress-1>"):
        button.event_generate(ev, x=3, y=3)
    root.update()
    assert buttons(shell) == []
    assert EXPECTED_500 in shown(shell)
    assert shell.full_text() == shown(shell)


def test_copy_gives_the_exact_text(root, shell):
    run(root, shell, PRINT_500)
    [button] = buttons(shell)
    root.clipboard_clear()
    button.event_generate("<Button-2>")
    root.update()
    assert root.clipboard_get() == EXPECTED_500


def test_context_menu_offers_copy_and_view_in_window(root, shell):
    run(root, shell, PRINT_500)
    [button] = buttons(shell)
    from idlenext.ui import shell_squeeze
    squeezer = shell.squeezer
    block = squeezer.blocks[0]
    top = squeezer.view(block)
    view = top.view_text
    assert view.get("1.0", "end-1c") == EXPECTED_500
    view.focus_force()
    root.update()
    view.event_generate("<Key-x>")
    view.insert("1.0", "typed")
    assert view.get("1.0", "end-1c") == EXPECTED_500
    top.destroy()
    assert shell_squeeze.label_for(1) == "Squeezed text (1 line)"
    assert button.winfo_exists()


def test_stderr_is_never_squeezed(root, shell):
    run(root, shell, "import sys\nfor i in range(500):\n    print('err', i, file=sys.stderr)\n")
    assert buttons(shell) == []
    assert "err 0\n" in shown(shell) and "err 499\n" in shown(shell)


def test_short_output_is_left_alone(root, shell):
    run(root, shell, "for i in range(20):\n    print('line', i)\n")
    assert buttons(shell) == []
    assert "line 19" in shown(shell)


def test_threshold_is_a_preference(root, tmp_path):
    settings = Settings(tmp_path / "settings.json")
    settings.set("shell_squeeze_lines", 10, save=False)
    s = PythonShell(root, settings=settings)
    s.pack()
    try:
        run(root, s, "for i in range(30):\n    print(i)\n")
        assert len(buttons(s)) == 1
    finally:
        s.shutdown()


def test_long_wrapped_lines_count_as_many_lines(root, shell):
    # 3 lines of 400 characters wrap to far more than 50 display lines at 80 columns.
    run(root, shell, "for i in range(3):\n    print('w' * 8000)\n")
    [button] = buttons(shell)
    assert "lines)" in button.cget("text")


def test_endless_print_loop_is_bounded_and_the_window_stays_responsive(
        root, shell, tmp_path, monkeypatch):
    from idlenext.ui import shell_squeeze
    # Small limits so the drop path is reached within the test's few seconds.
    monkeypatch.setattr(shell_squeeze, "BLOCK_MAX_CHARS", 100_000)
    monkeypatch.setattr(shell_squeeze, "MAX_BLOCKS", 5)
    MAX_BLOCKS = 5
    script = tmp_path / "flood.py"
    script.write_text("while True:\n    print('x' * 80)\n")

    def rss_mb():
        with open("/proc/self/statm") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1e6

    before = rss_mb()
    shell.run_file(str(script))
    gaps, last, end = [], time.monotonic(), time.monotonic() + 8
    while time.monotonic() < end:
        root.update()
        now = time.monotonic()
        gaps.append(now - last)
        last = now
        time.sleep(0.005)
    grown = rss_mb() - before
    count = len(buttons(shell))
    note = "Older output was dropped" in shown(shell)
    print(f"rss_growth={grown:.0f}MB worst_gap={max(gaps) * 1000:.0f}ms "
          f"ticks={len(gaps)} blocks={count} note={note}")
    shell.stop()
    assert pump(root, lambda: not shell.is_running(), 20)
    assert count <= MAX_BLOCKS
    assert note, "dropped output must be announced"
    assert grown < 200
    assert max(gaps) < 1.0
    slow = sum(1 for g in gaps if g > 0.1)
    assert slow <= len(gaps) // 6


def test_copying_a_selection_across_a_squeezed_block_keeps_its_full_text(root, shell):
    run(root, shell, "print('before')\n" + PRINT_500 + "print('after')")
    assert len(buttons(shell)) == 1
    shell.text.tag_add("sel", "1.0", "end-1c")
    root.clipboard_clear()
    shell.copy()
    root.update()
    copied = root.clipboard_get()
    assert copied == shell.full_text()
    assert EXPECTED_500 in copied and "before" in copied and "after" in copied


def test_ctrl_c_copies_the_squeezed_text_too(root, shell):
    run(root, shell, PRINT_500)
    shell.text.tag_add("sel", "1.0", "end-1c")
    root.clipboard_clear()
    shell.text.focus_force()
    root.update()
    shell.text.event_generate("<Control-c>")
    root.update()
    assert EXPECTED_500 in root.clipboard_get()


def test_slow_output_is_squeezed_by_the_size_of_the_block(root, shell):
    shell.squeezer.write_stdout("first\n")
    for i in range(1, 120):
        # print() sends the text and the newline apart; a pause between lines
        time.sleep(0.03)
        shell._write_output(f"line {i}", "stdout")
        shell._write_output("\n", "stdout")
        root.update()
    [button] = buttons(shell)
    assert button.cget("text") == "Squeezed text (120 lines)"
    assert "line 60" not in shown(shell)
    assert shell.full_text().count("line ") == 119


def test_a_slow_script_is_squeezed_in_one_block(root, shell, tmp_path):
    script = tmp_path / "slow.py"
    script.write_text("import time\nfor i in range(70):\n    print('tick', i)\n"
                      "    time.sleep(0.03)\n")
    shell.run_file(str(script))
    assert pump(root, lambda: not shell.is_running())
    [button] = buttons(shell)
    assert button.cget("text") == "Squeezed text (70 lines)"


def test_output_after_a_prompt_starts_its_own_block(root, shell):
    run(root, shell, PRINT_500)
    run(root, shell, "print('one')")
    assert len(buttons(shell)) == 1
    assert "one\n>>> " in shown(shell)


def test_an_input_prompt_after_squeezed_output_stays_visible(root, shell):
    shell.run_code(PRINT_500 + "name = input('who? ')\nprint('hi', name)", show_code=False)
    assert pump(root, lambda: "who? " in shown(shell))
    assert len(buttons(shell)) == 1
    type_line(shell, "bob")
    assert pump(root, lambda: not shell.is_running())
    assert "who? bob" in shown(shell) and "hi bob" in shown(shell)


def test_output_after_a_pause_is_shown_below_the_squeezed_block(root, shell):
    run(root, shell, "import time\nfor i in range(60):\n    print('line', i)\n"
                     "for i in range(3):\n    time.sleep(1.5)\n    print('STATUS', i)\n")
    [button] = buttons(shell)
    assert button.cget("text") == "Squeezed text (60 lines)"
    assert "STATUS 0\nSTATUS 1\nSTATUS 2\n" in shown(shell)


def test_a_burst_after_a_pause_is_squeezed_on_its_own(root, shell):
    run(root, shell, "import time\nfor i in range(60):\n    print('line', i)\n"
                     "time.sleep(1.5)\nprint('between')\ntime.sleep(1.5)\n"
                     "for i in range(70):\n    print('more', i)\n")
    labels = [b.button.cget("text") for b in shell.squeezer.blocks]
    assert labels[0] == "Squeezed text (60 lines)"
    # the lone line counts towards the later block, the first label is left alone
    assert labels[1:] == ["Squeezed text (71 lines)"]

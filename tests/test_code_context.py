"""Code context bar: block headers above the top visible line."""
import tempfile
import time
from pathlib import Path
import tkinter as tk
import json

import pytest

from idlenext.core.settings import Settings
from idlenext.ui import design
from idlenext.ui.code_context import block_context
from idlenext.ui.editor import CodeEditor
from idlenext.ui.main_window import MainWindow

SAMPLE = (
    "import os\n"                       # 1
    "\n"                                # 2
    "class A:\n"                        # 3
    "    def f(self, x):\n"             # 4
    "        if x:\n"                   # 5
    + "".join(f"            y{i} = {i}\n" for i in range(80))   # 6..85
    + "def g():\n"                      # 86
    "    return 1\n"
)


def FakeSettings(**values):
    settings = Settings(Path(tempfile.mkdtemp()) / "settings.json")
    for key, value in values.items():
        settings.set(key, value, save=False)
    return settings


@pytest.fixture
def ed(root):
    root.geometry("700x400")
    e = CodeEditor(root, settings=FakeSettings(show_code_context=True))
    e.pack(fill="both", expand=True)
    root.deiconify()
    root.update()
    e.set_text(SAMPLE)
    root.update()
    yield e
    if e.winfo_exists():
        e.destroy()


def scroll_top(ed, root, line):
    ed.text.yview(f"{line}.0")
    root.update()
    root.update()


def shown(ed):
    return [t for _n, _i, t in ed.code_context.headers]


def test_pure_context_of_nested_blocks():
    lines = SAMPLE.split("\n")
    read = lambda a, b: lines[a - 1:b]
    got = block_context(read, 40)
    assert [n for n, _i, _t in got] == [3, 4, 5]
    assert block_context(read, 2) == []
    # else/elif also show the matching if
    code = ["if a:", "    x", "else:", "    y", "    z"]
    assert [n for n, *_ in block_context(lambda a, b: code[a - 1:b], 5)] == [1, 3]
    assert [n for n, *_ in block_context(lambda a, b: code[a - 1:b], 4)] == [1, 3]


def test_bar_shows_three_headers_in_order(ed, root):
    scroll_top(ed, root, 40)
    assert shown(ed) == ["class A:", "    def f(self, x):", "        if x:"]
    assert ed.code_context.winfo_ismapped()
    assert ed.code_context._view.get("1.0", "end-1c").split("\n") == shown(ed)


def test_scrolling_to_top_clears_bar(ed, root):
    scroll_top(ed, root, 40)
    assert ed.code_context.winfo_ismapped()
    scroll_top(ed, root, 1)
    assert shown(ed) == []
    assert not ed.code_context.winfo_ismapped()


def test_click_header_scrolls_it_to_top(ed, root):
    scroll_top(ed, root, 40)
    view = ed.code_context._view
    bbox = view.bbox("2.2")  # second header row: def f
    ed.code_context._on_click(type("E", (), {"x": bbox[0], "y": bbox[1] + 2})())
    root.update()
    assert int(ed.text.index("@0,0").split(".")[0]) == 4
    assert shown(ed) == ["class A:"]


def test_real_click_event(ed, root):
    scroll_top(ed, root, 40)
    view = ed.code_context._view
    x, y, *_ = view.bbox("1.2")
    view.event_generate("<ButtonPress-1>", x=x + 1, y=y + 1)
    view.event_generate("<ButtonRelease-1>", x=x + 1, y=y + 1)
    root.update()
    assert int(ed.text.index("@0,0").split(".")[0]) == 3


def test_edit_updates_bar(ed, root):
    scroll_top(ed, root, 40)
    assert int(ed.text.index("@0,0").split(".")[0]) == 40
    ed.text.delete("38.0", "38.end")
    ed.text.insert("38.0", "        while z:")
    root.update()
    root.update()
    assert shown(ed) == ["class A:", "    def f(self, x):", "        while z:"]


def test_max_lines_keeps_innermost(root):
    e = CodeEditor(root, settings=FakeSettings(show_code_context=True, code_context_max_lines=2))
    e.pack(fill="both", expand=True)
    root.geometry("700x400")
    root.deiconify()
    root.update()
    e.set_text(SAMPLE)
    root.update()
    e.text.yview("40.0")
    root.update()
    root.update()
    assert len(e.code_context.headers) == 3
    assert e.code_context._view.get("1.0", "end-1c").split("\n") == [
        "    def f(self, x):", "        if x:"]
    e.destroy()


def test_font_and_theme_follow_editor(ed, root):
    scroll_top(ed, root, 40)
    bar = ed.code_context._view
    assert str(bar.cget("font")) == str(design.font(ed, "code"))
    light = bar.cget("background")
    design.apply_appearance(root, "dark", code_size=17)
    root.update()
    assert int(bar.tk.call("font", "actual", bar.cget("font"), "-size")) == 17
    assert ed._theme.appearance == "dark"
    assert bar.cget("background") == ed._theme.line_numbers_bg != light
    assert ed.code_context._rule.cget("background") == design.current(root)["border"]
    assert shown(ed)  # still showing after re-theme


def test_off_by_default_and_in_plain_mode(root):
    e = CodeEditor(root)
    e.pack(fill="both", expand=True)
    root.geometry("700x400")
    root.deiconify()
    root.update()
    assert e.code_context.enabled is False
    e.show_code_context(True)
    e.set_text("class A:\n" + "    x = 1\n" * 40000)
    root.update()
    assert e.plain_reason
    assert e.code_context.enabled is False
    e.text.yview("100.0")
    root.update()
    assert not e.code_context.winfo_ismapped()
    e.set_text("class A:\n" + "    x = 1\n" * 100)
    root.update()
    assert e.code_context.enabled is True
    e.destroy()


def test_cost_is_bounded_on_20000_line_file():
    # a deep header near the top, then 19,000 lines at indent 0 followed by a
    # nested block: the walk stops at the outermost block and reads few lines
    lines = ["x = 0"] * 20000
    lines[19990] = "class A:"
    lines[19991] = "    def f():"
    lines[19992] = "        if 1:"
    for i in range(19993, 19999):
        lines[i] = "            pass"
    read_calls = []

    def read(a, b):
        read_calls.append(b - a + 1)
        return lines[a - 1:b]

    got = block_context(read, 19999)
    assert [n for n, *_ in got] == [19991, 19992, 19993]
    assert sum(read_calls) <= 128
    # worst case (no header at all) is capped
    read_calls.clear()
    block_context(read, 15000)
    assert sum(read_calls) <= 2100


def test_editor_update_reads_only_nearby_lines(root):
    root.geometry("700x400")
    e = CodeEditor(root, settings=FakeSettings(show_code_context=True))
    e.pack(fill="both", expand=True)
    root.deiconify()
    root.update()
    lines = ["x = 0"] * 20000
    lines[0:3] = ["class A:", "    def f():", "        if 1:"]
    for i in range(3, 9):
        lines[i] = "            pass"
    e.set_text("\n".join(lines))
    root.update()
    e.text.yview("9.0")
    root.update()
    root.update()
    assert len(e.code_context.headers) == 3
    reads = []
    orig = e.text.get
    e.text.get = lambda *a: (reads.append(a), orig(*a))[1]
    t0 = time.thread_time()  # CPU of this thread: other load does not count
    e.text.yview("10.0")
    root.update()
    root.update()
    cost = time.thread_time() - t0
    assert reads and all(int(a[0].split(".")[0]) < 200 for a in reads), reads
    assert cost < 0.5
    e.destroy()


# --- main window: menu, palette, persistence -------------------------------

@pytest.fixture
def win_env(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    path = tmp_path / "settings.json"
    win = MainWindow(root, Settings(path))
    yield root, win, path
    try:
        win.shell.shutdown()
        root.destroy()
    except tk.TclError:
        pass


def test_toggle_persists_and_reaches_every_editor(win_env):
    root, win, path = win_env
    win._new_file()
    first = win._get_current_editor()
    win._new_file()
    second = win._get_current_editor()
    assert not first.code_context.enabled and not second.code_context.enabled
    action = next(c for c in win._get_all_commands() if c.name == "Toggle code context").callback
    action()
    assert win._code_context_var.get() is True
    assert first.code_context.enabled and second.code_context.enabled
    assert json.loads(path.read_text())["show_code_context"] is True
    # a new editor and a new window follow the saved choice
    win._new_file()
    assert win._get_current_editor().code_context.enabled
    root2 = tk.Tk()
    root2.withdraw()
    win2 = MainWindow(root2, Settings(path))
    assert win2._code_context_var.get() is True
    win2.shell.shutdown()
    root2.destroy()
    action()
    assert json.loads(path.read_text())["show_code_context"] is False
    assert not first.code_context.enabled


def test_view_menu_has_code_context_checkbutton(win_env):
    root, win, _ = win_env
    menubar = root.nametowidget(root.cget("menu"))
    labels = []
    for i in range(menubar.index("end") + 1):
        if menubar.type(i) == "cascade" and menubar.entrycget(i, "label") == "View":
            sub = root.nametowidget(menubar.entrycget(i, "menu"))
            labels = [sub.entrycget(j, "label") for j in range(sub.index("end") + 1)
                      if sub.type(j) in ("checkbutton", "command")]
    assert "Code context" in labels

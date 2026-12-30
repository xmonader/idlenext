"""Large files and very long lines: heavy features switch off, work stays bounded."""

import time
import tkinter as tk

import pytest

from idlenext.core import large_file
from idlenext.core.large_file import plain_mode_reason
from idlenext.ui.editor import CodeEditor
from idlenext.ui.minimap import Minimap


def test_normal_files_keep_every_feature():
    assert plain_mode_reason("") is None
    assert plain_mode_reason("def f():\n    return 1\n" * 5000) is None  # 10k lines
    assert plain_mode_reason("x = 1\n" * 29_000) is None


def test_thresholds_switch_plain_mode_on():
    assert "MB" in plain_mode_reason("x" * (large_file.MAX_FEATURE_CHARS + 1))
    assert "lines" in plain_mode_reason("\n" * large_file.MAX_FEATURE_LINES)
    assert "long line" in plain_mode_reason("x" * (large_file.MAX_FEATURE_LINE_CHARS + 1))


@pytest.fixture
def editor(root):
    root.geometry("800x500")
    ed = CodeEditor(root)
    ed.pack(fill="both", expand=True)
    root.deiconify()
    root.update()
    return ed


def tag_count(ed, tag):
    return len(ed.text.tag_ranges(tag)) // 2


def test_small_file_is_fully_highlighted_and_has_features(editor):
    editor.show_minimap(True)
    editor.set_text("def f(a):\n    return a  # c\n" * 200)
    assert editor.plain_reason is None
    assert tag_count(editor, "keyword") >= 400  # every line, not only those on screen
    assert editor._minimap_visible


def test_large_file_highlights_only_near_the_screen(editor, root):
    n = large_file.MAX_FEATURE_LINES + 1000
    editor.show_minimap(True)
    start = time.monotonic()
    editor.set_text("def f(a):\n    return a  # c\n" * (n // 2))
    root.update()
    assert editor.plain_reason
    assert time.monotonic() - start < 5
    # Visible lines are coloured, the file as a whole is not
    assert 0 < tag_count(editor, "keyword") < 500
    assert editor.text.tag_ranges("keyword")[0].string.startswith("1.")
    assert not editor._minimap_visible
    editor.show_minimap(True)
    assert not editor._minimap_visible  # the menu toggle cannot bring it back


def test_large_file_follows_the_viewport_when_scrolling(editor, root):
    editor.set_text("def f(a):\n    return a  # c\n" * (large_file.MAX_FEATURE_LINES // 2 + 500))
    root.update()
    editor.text.yview_moveto(0.5)
    root.update()
    root.after(200, root.quit)
    root.mainloop()
    first = int(float(editor.text.index("@0,0")))
    tagged = [int(float(str(r))) for r in editor.text.tag_ranges("keyword")]
    assert any(abs(line - first) < 60 for line in tagged)


def test_plain_mode_turns_off_diagnostics_and_completion(editor):
    class Worker:
        def submit(self, *a, **k):
            raise AssertionError("diagnostics must not run on a large file")

        def forget(self, *a):
            pass

        def poll(self, *a):
            return None

    editor.filepath = "big.py"
    editor.diagnostics._worker = Worker()
    editor.set_text("x = 1\n" * (large_file.MAX_FEATURE_LINES + 1))
    assert not editor.diagnostics.enabled
    asked = []
    editor._completer.submit = lambda *a, **k: asked.append(a)
    editor.text.insert("end-1c", "import os\nos.")
    editor._trigger_completion(None, explicit=True)
    assert asked == []


def test_reloading_a_small_text_restores_the_features(editor):
    editor.show_minimap(True)
    editor.set_text("x = 1\n" * (large_file.MAX_FEATURE_LINES + 1))
    assert editor.plain_reason
    editor.set_text("def f():\n    pass\n")
    assert editor.plain_reason is None
    assert tag_count(editor, "keyword") == 2  # def, pass


def test_single_huge_line_opens_without_tokenising_it(root):
    root.geometry("800x500")
    ed = CodeEditor(root)
    ed.pack(fill="both", expand=True)
    root.deiconify()
    root.update()
    line = "x = [" + ", ".join(str(i) for i in range(400_000)) + "]"
    start = time.monotonic()
    ed.set_text(line)
    root.update()
    assert ed.plain_reason
    assert time.monotonic() - start < 15
    assert tag_count(ed, "number") == 0  # the long line is left plain


def test_minimap_reads_a_bounded_prefix_of_each_line(root):
    t = tk.Text(root)
    m = Minimap(root, t, width=80, height=200)
    t.insert("1.0", "y" * 3_000_000)
    assert len(m._line_text(1)) <= 1000


def test_window_highlighting_matches_normal_highlighting_on_screen(root):
    from idlenext.services.syntax.highlighter import SyntaxHighlighter
    src = ('import os\n"""doc\nstring"""\n@deco\nclass A:\n    def f(self):\n'
           '        return 0x1F + len("a") # c\n' * 1)
    spans = {}
    for window in (False, True):
        t = tk.Text(root, height=30)
        t.pack()
        root.deiconify()
        root.update()
        t.insert("1.0", src)
        hl = SyntaxHighlighter(t)
        hl.window_only = window
        hl.highlight_all()
        spans[window] = {tag: [str(i) for i in t.tag_ranges(tag)]
                         for tag in hl._TOKEN_TAGS}
        t.destroy()
    assert spans[True] == spans[False]
    assert spans[True]["string"]  # the multi-line string is a single span


def test_window_highlighting_leaves_a_very_long_line_plain(root):
    from idlenext.services.syntax.highlighter import SyntaxHighlighter
    t = tk.Text(root, height=10)
    t.pack()
    root.deiconify()
    root.update()
    t.insert("1.0", "x = 1\n" + "y = 2 " * 1000 + "\nz = 3\n")
    hl = SyntaxHighlighter(t)
    hl.window_only = True
    hl.highlight_all()
    assert [str(i) for i in t.tag_ranges("number")] == ["1.4", "1.5", "3.4", "3.5"]


def settle(root, editor, seconds=1.0):
    """Pump Tk for ``seconds``, then until the editor has no work scheduled."""
    end = time.time() + seconds
    while True:
        root.update()
        waiting = (editor._highlighter._pending_highlight, editor._edit_hl_id,
                   editor._idle_pending)
        if time.time() >= end and not any(waiting):
            return
        assert time.time() < end + 30, f"the editor never settled: {waiting}"
        time.sleep(0.01)


def test_pasting_a_large_text_into_an_open_editor_enters_plain_mode(editor, root):
    changes = []
    editor.set_plain_mode_callback(lambda: changes.append(editor.plain_reason))
    editor.set_text("x = 1\n")
    assert editor.plain_reason is None
    started = time.time()
    editor.text.insert("1.0", "def f(a):\n    return a\n" * 20_000)
    settle(root, editor)
    assert editor.plain_reason and "Large file" in editor.plain_reason
    assert changes and changes[0] == editor.plain_reason
    assert tag_count(editor, "keyword") < 500  # only the lines near the screen
    assert time.time() - started < 5


def test_shrinking_a_large_buffer_leaves_plain_mode(editor, root):
    changes = []
    editor.set_text("x = 1\n" * (large_file.MAX_FEATURE_LINES + 1))
    assert editor.plain_reason
    editor.set_plain_mode_callback(lambda: changes.append(editor.plain_reason))
    editor.text.delete("1.0", "end")
    editor.text.insert("1.0", "def f():\n    pass\n")
    settle(root, editor)
    assert editor.plain_reason is None
    assert changes == [None]
    assert tag_count(editor, "keyword") == 2


def test_typing_never_scans_the_whole_text(editor, root, monkeypatch):
    editor.set_text("x = 1\n")
    calls = []
    real = large_file.plain_mode_reason
    monkeypatch.setattr("idlenext.ui.editor.plain_mode_reason",
                        lambda t: calls.append(1) or real(t))
    for ch in "hello world, typing a line of code":
        editor.text.insert("end-1c", ch)
    settle(root, editor, 0.3)
    assert calls == []


def test_main_window_announces_and_clears_the_outline_after_a_big_paste(tmp_path):
    from idlenext.core.settings import Settings
    from idlenext.ui.main_window import MainWindow
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.geometry("1000x700")
    win = MainWindow(root, Settings(tmp_path / "settings.json"))
    try:
        root.update()
        win._new_file()
        ed = win._get_current_editor()
        ed.text.insert("1.0", "def f(a):\n    return a\n" * 20_000)
        settle(root, ed)
        assert ed.plain_reason
        assert win.symbol_browser._symbols == []
        assert "large" in win.symbol_browser._empty_message
    finally:
        win.shell.shutdown()
        root.destroy()


def test_window_highlighting_knows_a_docstring_opened_above_the_screen(editor, root):
    doc = '"""\n' + "plain words if 42\n" * 300 + '"""\ny = 1\n'
    editor.set_text("x = 1\n" * 100 + doc + "x = 1\n" * 31_000)
    assert editor.plain_reason
    editor.text.yview("250.0")  # the string began on line 101, far above
    settle(root, editor, 0.5)
    top = int(editor.text.index("@0,0").split(".")[0])
    assert top > 200
    assert "string" in editor.text.tag_names(f"{top + 2}.0")
    assert "number" not in editor.text.tag_names(f"{top + 2}.16")
    editor.text.yview("395.0")  # past the closing quotes: code again
    settle(root, editor, 0.5)
    assert "string" not in editor.text.tag_names("404.0")
    assert "number" in editor.text.tag_names("404.4")


def test_editing_above_the_screen_updates_the_docstring_state(editor, root):
    editor.set_text("x = 1\n" * 100 + "'''\n" + "y = 2\n" * 200 + "'''\n" + "z = 3\n" * 31_000)
    editor.text.yview("200.0")
    settle(root, editor, 0.5)
    assert "string" in editor.text.tag_names("210.0")
    editor.text.delete("101.0", "102.0")  # remove the opening quotes
    settle(root, editor, 0.5)
    assert "string" not in editor.text.tag_names("210.0")
    assert "number" in editor.text.tag_names("210.4")
    editor.text.insert("50.0", '"""\n')  # and open one, above the screen again
    settle(root, editor, 0.5)
    assert "string" in editor.text.tag_names("210.0")

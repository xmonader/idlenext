"""Live error checking in the editor and the window: real Tk, real worker thread."""

import threading
import time
import tkinter as tk

import pytest

from idlenext.core.settings import Settings
from idlenext.services.diagnostics.analyzer import (
    Diagnostic, DiagnosticAnalyzer, DiagnosticSeverity)
from idlenext.services.diagnostics.worker import DiagnosticsWorker
from idlenext.ui import design
from idlenext.ui import diagnostics_view as dv
from idlenext.ui.editor import CodeEditor
from idlenext.ui.main_window import MainWindow

E, W = DiagnosticSeverity.ERROR, DiagnosticSeverity.WARNING


def wait_until(root, predicate, timeout=15.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        root.update()
        if predicate():
            return True
        time.sleep(0.01)
    root.update()
    return bool(predicate())


class FakeAnalyzer:
    """Flags lines by marker word: BAD error, WARN warning, SYN syntax error."""

    def __init__(self):
        self.calls = []
        self.gate = None
        self.gates = None
        self.running = 0
        self.peak = 0
        self._lock = threading.Lock()

    def analyze(self, source, filepath=None):
        with self._lock:
            self.running += 1
            self.peak = max(self.peak, self.running)
            self.calls.append((source, filepath, threading.current_thread().name))
            index = len(self.calls) - 1
        try:
            if self.gate is not None:
                self.gate.wait(10)
            if self.gates and index < len(self.gates):
                self.gates[index].wait(10)
            out = []
            for n, line in enumerate(source.split("\n"), 1):
                for word, sev, code in (("BAD", E, "F821"), ("WARN", W, "F401"),
                                        ("SYN", E, "invalid-syntax")):
                    col = line.find(word)
                    if col >= 0:
                        out.append(Diagnostic(n, col + 1, n, col + 1 + len(word),
                                              f"{word} problem", sev, code, "fake"))
            return out
        finally:
            with self._lock:
                self.running -= 1


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(dv, "DEBOUNCE_MS", 80)
    monkeypatch.setattr(dv, "HOLD_MS", 400)


@pytest.fixture
def rig(tmp_path, fast):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.geometry("800x500")
    settings = Settings(tmp_path / "s.json")
    analyzer = FakeAnalyzer()
    worker = DiagnosticsWorker(analyzer)
    editor = CodeEditor(root, settings=settings)
    editor.pack(fill="both", expand=True)
    root.update()
    changes = []
    editor.diagnostics.attach(worker, lambda: changes.append(editor.diagnostics.counts()))
    yield root, editor, analyzer, worker, changes
    worker.shutdown()
    editor.destroy()
    root.destroy()


def tag_lines(editor, tag):
    r = editor.text.tag_ranges(tag)
    return sorted({int(str(r[i]).split(".")[0]) for i in range(0, len(r), 2)})


def type_text(editor, text):
    editor.text.insert("insert", text)


def test_errors_and_warnings_are_underlined_in_token_colours(rig):
    root, editor, an, worker, _ = rig
    editor.set_text("ok = 1\nBAD = 2\nWARN = 3\n")
    assert wait_until(root, lambda: tag_lines(editor, "diag_error") == [2])
    assert tag_lines(editor, "diag_warning") == [3]
    t = design.current(editor.text)
    assert editor.text.tag_cget("diag_error", "underlinefg") == t["error"]
    assert editor.text.tag_cget("diag_warning", "underlinefg") == t["warning"]
    assert str(editor.text.tag_cget("diag_error", "underline")) in ("1", "true")
    assert editor.diagnostics.counts() == (1, 1)


def test_gutter_marker_coexists_with_breakpoint_and_debug_arrow(rig):
    root, editor, an, worker, _ = rig
    editor.set_text("BAD = 1\nWARN = 2\nx = 3\n")
    editor.set_breakpoints({1})
    editor.set_current_debug_line(1)
    assert wait_until(root, lambda: editor.line_numbers._diag_errors == {1})
    root.update()
    canvas = editor.line_numbers
    assert canvas.find_withtag("breakpoint") and canvas.find_withtag("current")
    assert len(canvas.find_withtag("diagnostic")) == 2
    marker = canvas.bbox(canvas.find_withtag("diagnostic")[0])
    bp = canvas.bbox(canvas.find_withtag("breakpoint")[0])
    assert marker[0] >= bp[2]  # to the right of the breakpoint circle: not hidden


def test_result_for_an_outdated_buffer_is_dropped(rig):
    root, editor, an, worker, _ = rig
    first, second = threading.Event(), threading.Event()
    an.gates = [first, second]
    editor.set_text("BAD = 1\n")
    assert wait_until(root, lambda: len(an.calls) == 1)
    editor.text.delete("1.0", "1.3")  # the error is edited away while analysis 1 runs
    first.set()  # analysis 1 now finishes with a result for the old text
    assert wait_until(root, lambda: len(an.calls) == 2)
    for _ in range(20):  # let the poll see result 1 while analysis 2 is still held
        root.update()
        time.sleep(0.01)
    assert tag_lines(editor, "diag_error") == [] and editor.diagnostics.counts() == (0, 0)
    second.set()
    assert wait_until(root, lambda: editor.diagnostics._raw == [] and not editor.diagnostics._submitted)


def test_only_one_analysis_runs_while_typing_and_the_newest_text_is_analysed(rig):
    root, editor, an, worker, _ = rig
    editor.set_text("x = 1\n")
    for ch in "abcdefghij":
        type_text(editor, ch)
        root.update()
        time.sleep(0.02)
    final = editor.get_text()
    assert wait_until(root, lambda: an.calls and an.calls[-1][0] == final)
    assert an.peak == 1
    assert len(an.calls) < 8  # debounced, not one analysis per keystroke
    assert all(name == "idlenext-diagnostics" for _, _, name in an.calls)  # never the Tk thread


def test_non_python_files_are_not_analysed(rig):
    root, editor, an, worker, _ = rig
    editor.filepath = "/tmp/notes.txt"
    editor.set_text("BAD = 1\n")
    time.sleep(0.3)
    root.update()
    time.sleep(0.3)
    root.update()
    assert an.calls == [] and tag_lines(editor, "diag_error") == []
    editor.filepath = "/tmp/notes.py"
    assert wait_until(root, lambda: tag_lines(editor, "diag_error") == [1])


def test_preference_turns_checking_off_and_on(rig):
    root, editor, an, worker, _ = rig
    editor.set_text("BAD = 1\n")
    assert wait_until(root, lambda: tag_lines(editor, "diag_error") == [1])
    editor.settings.set("live_diagnostics", False, save=False)
    editor.apply_settings()
    assert tag_lines(editor, "diag_error") == [] and editor.line_numbers._diag_errors == set()
    n = len(an.calls)
    type_text(editor, "z")
    time.sleep(0.3)
    root.update()
    assert len(an.calls) == n
    editor.settings.set("live_diagnostics", True, save=False)
    editor.apply_settings()
    assert wait_until(root, lambda: tag_lines(editor, "diag_error") == [1])


def test_syntax_error_on_the_edited_line_is_held_back_until_the_cursor_leaves(rig):
    root, editor, an, worker, _ = rig
    editor.set_text("a = 1\nb = 2\n")
    editor.text.mark_set("insert", "2.0 lineend")
    type_text(editor, " SYN")
    root.update()
    # analysis finishes, but the error is on the line being typed
    assert wait_until(root, lambda: len(an.calls) >= 1 and editor.diagnostics._raw)
    assert editor.diagnostics.counts() == (0, 0) and tag_lines(editor, "diag_error") == []
    editor.text.mark_set("insert", "1.0")
    assert wait_until(root, lambda: tag_lines(editor, "diag_error") == [2], timeout=3)
    assert editor.diagnostics.counts() == (1, 0)


def test_syntax_error_is_shown_after_the_idle_time_even_if_the_cursor_stays(rig):
    root, editor, an, worker, _ = rig
    editor.set_text("a = 1\n")
    editor.text.mark_set("insert", "1.0 lineend")
    type_text(editor, " SYN")
    assert wait_until(root, lambda: editor.diagnostics._raw)
    assert tag_lines(editor, "diag_error") == []
    assert wait_until(root, lambda: tag_lines(editor, "diag_error") == [1], timeout=5)


def test_non_syntax_errors_on_the_edited_line_are_not_held_back(rig):
    root, editor, an, worker, _ = rig
    editor.set_text("a = 1\n")
    editor.text.mark_set("insert", "1.0 lineend")
    type_text(editor, " BAD")
    assert wait_until(root, lambda: tag_lines(editor, "diag_error") == [1], timeout=3)


def test_hover_shows_the_message(rig):
    root, editor, an, worker, _ = rig
    editor.set_text("x = 1\nvalue = BAD\n")
    root.deiconify()
    assert wait_until(root, lambda: tag_lines(editor, "diag_error") == [2])
    root.update()
    d = editor.diagnostics
    assert d.diagnostic_at("2.9").message == "BAD problem"
    assert d.diagnostic_at("1.2") is None
    bbox = editor.text.bbox("2.9")
    editor.text.event_generate("<Motion>", x=bbox[0] + 2, y=bbox[1] + 2)
    assert wait_until(root, lambda: d._tip.is_visible(), timeout=5)
    labels = [w for w in d._tip._tip.winfo_children() if isinstance(w, tk.Label)]
    assert "BAD problem" in labels[0].cget("text") and labels[0].cget("text").startswith("Error")


def test_goto_next_wraps_and_moves_the_cursor(rig):
    root, editor, an, worker, _ = rig
    editor.set_text("BAD\nok\nWARN\nok\nBAD\n")
    assert wait_until(root, lambda: editor.diagnostics.counts() == (2, 1))
    d = editor.diagnostics
    editor.text.mark_set("insert", "1.0")
    assert d.goto_next() and editor.text.index("insert") == "3.0"
    assert d.goto_next() and editor.text.index("insert") == "5.0"
    assert d.goto_next() and editor.text.index("insert") == "1.0"


def test_markers_follow_their_lines_when_lines_are_inserted(rig):
    root, editor, an, worker, _ = rig
    editor.set_text("ok\nBAD\n")
    assert wait_until(root, lambda: editor.line_numbers._diag_errors == {2})
    editor.text.insert("1.0", "new line\n")
    root.update()
    assert editor.line_numbers._diag_errors == {3}


# -- window integration ------------------------------------------------------


@pytest.fixture
def win(tmp_path, fast):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.geometry("1000x700")
    settings = Settings(tmp_path / "s.json")
    w = MainWindow(root, settings)
    an = FakeAnalyzer()
    w.editor_help._worker.shutdown()
    w.editor_help._worker = DiagnosticsWorker(an)
    root.update()
    yield root, w, an, tmp_path
    try:
        w.shell.shutdown()
        w.editor_help.shutdown()
        root.destroy()
    except tk.TclError:
        pass


def test_window_shows_counts_and_line_message_in_the_status_bar(win):
    root, w, an, tmp = win
    f = tmp / "a.py"
    f.write_text("ok = 1\nBAD = 2\nWARN = 3\n")
    w._open_file(str(f))
    ed = w._get_current_editor()
    ed.diagnostics.attach(w.editor_help._worker, lambda e=ed: w.editor_help._changed(e))
    bar = w.status_bar
    assert wait_until(root, lambda: bar.problems_var.get() == "\u2715 1  \u25B2 1")
    ed.text.mark_set("insert", "2.0")
    assert wait_until(root, lambda: bar.problem_text_var.get() == "BAD problem")
    ed.text.mark_set("insert", "1.0")
    assert wait_until(root, lambda: bar.problem_text_var.get() == "")
    ed.text.mark_set("insert", "3.0")
    assert wait_until(root, lambda: bar.problem_text_var.get() == "WARN problem")


def test_clicking_the_count_jumps_to_the_next_problem(win):
    root, w, an, tmp = win
    f = tmp / "a.py"
    f.write_text("ok = 1\nBAD = 2\nok\nWARN = 3\n")
    w._open_file(str(f))
    ed = w._get_current_editor()
    ed.diagnostics.attach(w.editor_help._worker, lambda e=ed: w.editor_help._changed(e))
    bar = w.status_bar
    assert wait_until(root, lambda: bar.problems_var.get() == "\u2715 1  \u25B2 1")
    ed.text.mark_set("insert", "1.0")
    bar.problems_label.invoke()
    assert ed.text.index("insert") == "2.0"
    bar.problems_label.invoke()
    assert ed.text.index("insert") == "4.0"


def test_count_is_hidden_when_checking_is_off(win):
    root, w, an, tmp = win
    w._new_file()
    ed = w._get_current_editor()
    ed.diagnostics.attach(w.editor_help._worker, lambda e=ed: w.editor_help._changed(e))
    assert wait_until(root, lambda: w.status_bar.problems_var.get() != "")
    w.settings.set("live_diagnostics", False, save=False)
    w._apply_theme()
    root.update()
    w.editor_help.show_for(ed)
    assert w.status_bar.problems_var.get() == ""


def test_real_analyzer_end_to_end_in_the_window(tmp_path, fast):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.geometry("1000x700")
    w = MainWindow(root, Settings(tmp_path / "s.json"))
    try:
        f = tmp_path / "real.py"
        f.write_text("import os\nprint(undefined_thing)\n")
        w._open_file(str(f))
        ed = w._get_current_editor()
        assert wait_until(root, lambda: ed.diagnostics.counts()[0] >= 1, timeout=20)
        assert tag_lines(ed, "diag_error") == [2]
        if DiagnosticAnalyzer()._ruff_available:
            assert ed.diagnostics.counts() == (1, 1)  # unused import is only a warning
    finally:
        w.shell.shutdown()
        w.editor_help.shutdown()
        root.destroy()


def test_preferences_dialog_toggles_live_diagnostics(tmp_path):
    from idlenext.ui.dialogs.preferences import PreferencesDialog
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        st = Settings(tmp_path / "s.json")
        assert st.get("live_diagnostics") is True
        d = PreferencesDialog(root, st)
        assert d.diagnostics_var.get() is True
        d.diagnostics_var.set(False)
        assert d._apply() is True
        assert st.get("live_diagnostics") is False
        d.destroy()
    finally:
        root.destroy()


def test_newer_result_is_still_collected_after_an_older_one_was_dropped(rig):
    root, editor, an, worker, _ = rig
    release, release2 = threading.Event(), threading.Event()
    an.gates = [release, release2]  # both analyses are slow
    editor.set_text("BAD = 1\n")
    assert wait_until(root, lambda: len(an.calls) == 1)
    editor.text.insert("end-1c", "x = 2\n")  # a second edit while analysis 1 runs
    d = editor.diagnostics
    assert wait_until(root, lambda: d._submitted == d.version)  # analysis 2 is queued
    release.set()  # result 1 (outdated) is collected while analysis 2 is still running
    assert wait_until(root, lambda: len(an.calls) == 2)
    for _ in range(15):
        root.update()
        time.sleep(0.01)
    release2.set()
    assert wait_until(root, lambda: tag_lines(editor, "diag_error") == [1], timeout=5)
    assert len(an.calls) == 2


def test_destroying_an_editor_right_after_an_edit_leaves_no_pending_callbacks(rig):
    root, editor, an, worker, _ = rig
    editor.set_text("BAD = 1\n")
    assert wait_until(root, lambda: tag_lines(editor, "diag_error") == [1])
    editor.text.insert("1.0", "x\n")
    editor.destroy()
    root.update()  # a leftover idle callback would raise a Tcl error here

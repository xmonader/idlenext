import time
from types import SimpleNamespace

import pytest

from idlenext.services.completion.completer import Completer, Completion
from idlenext.ui.editor import CodeEditor


@pytest.fixture
def ed(root):
    root.geometry("600x400")  # real size: bbox() is None inside a 1px window
    e = CodeEditor(root)
    e.pack(fill="both", expand=True)
    root.deiconify()
    root.update()
    yield e
    if e.winfo_exists():
        e.destroy()


def type_text(ed, root, s):
    ed.text.insert("insert", s)
    root.update()


# --- dirty tracking ---------------------------------------------------------

def test_dirty_callback_and_every_edit_refreshes(ed, root):
    states = []
    ed.set_modified_callback(states.append)
    refreshes = []
    ed._highlighter.schedule_highlight = lambda *a, **k: refreshes.append(1)
    type_text(ed, root, "a")
    type_text(ed, root, "b")
    type_text(ed, root, "c")
    assert ed.modified and states == [True]
    assert len(refreshes) == 3  # not only on the first edit after a save


def test_save_then_edit_is_dirty_again(ed, root):
    states = []
    type_text(ed, root, "a")
    ed.set_modified_callback(states.append)
    ed.modified = False
    states.clear()
    type_text(ed, root, "b")
    assert states == [True] and ed.modified


def test_undo_back_to_saved_text_clears_dirty(ed, root):
    ed.set_text("hello")
    states = []
    ed.set_modified_callback(states.append)
    ed.text.insert("end", " world")
    root.update()
    assert ed.modified
    ed.undo()
    root.update()
    assert ed.get_text() == "hello"
    assert not ed.modified and states[-1] is False
    ed.redo()
    root.update()
    assert ed.modified


def test_undo_to_text_saved_midway(ed, root):
    ed.text.insert("end", "one")
    ed.text.edit_separator()
    root.update()
    ed.modified = False  # "saved" with 'one'
    ed.text.insert("end", " two")
    root.update()
    assert ed.modified
    ed.undo()
    root.update()
    assert ed.get_text() == "one" and not ed.modified


def test_set_text_does_not_leave_dirty(ed, root):
    states = []
    type_text(ed, root, "x")
    ed.set_modified_callback(states.append)
    ed.set_text("fresh")
    root.update()
    assert not ed.modified and states[-1] is False
    ed.undo()  # history cleared
    assert ed.get_text() == "fresh"


# --- auto-indent / undo -----------------------------------------------------

def test_return_replaces_selection_and_is_one_undo_step(ed, root):
    ed.set_text("def f():xyz")
    ed.text.mark_set("insert", "1.8")
    ed.text.tag_add("sel", "1.8", "1.11")
    assert ed._on_return(None) == "break"
    assert ed.get_text() == "def f():\n    "
    ed.undo()
    assert ed.get_text() == "def f():xyz"


def test_backspace_with_tabs_removes_one_tab(ed):
    ed.set_text("\t\tx")
    ed.text.mark_set("insert", "1.2")
    assert ed._on_backspace(None) == "break"
    assert ed.get_text() == "\tx"


def test_backspace_with_selection_defers_to_default(ed):
    ed.set_text("    abc")
    ed.text.mark_set("insert", "1.4")
    ed.text.tag_add("sel", "1.0", "1.2")
    assert ed._on_backspace(None) is None
    assert ed.get_text() == "    abc"


def test_backspace_zero_tab_width_does_not_crash(root):
    e = CodeEditor(root, settings=SimpleNamespace(
        tab_width=0, theme="light", get=lambda k, d=None: d))
    e.set_text("    x")
    e.text.mark_set("insert", "1.4")
    e._on_backspace(None)
    e.destroy()


def test_indent_selection_ending_at_column_zero_skips_next_line(ed):
    ed.set_text("a\nb\nc")
    ed.text.tag_add("sel", "1.0", "3.0")
    ed._indent_selection()
    assert ed.get_text() == "    a\n    b\nc"
    ed.undo()
    assert ed.get_text() == "a\nb\nc"


def test_dedent_selection_ending_at_column_zero_skips_next_line(ed):
    ed.set_text("    a\n    b\n    c")
    ed.text.tag_add("sel", "1.0", "3.0")
    ed.dedent_selection()
    assert ed.get_text() == "a\nb\n    c"


# --- snippets ---------------------------------------------------------------

def expand(ed, trigger):
    ed.set_text(trigger)
    ed.text.mark_set("insert", "end-1c")
    assert ed._try_expand_snippet()


def test_snippet_expansion_is_one_undo_step(ed):
    expand(ed, "prop")
    assert "def name(self)" in ed.get_text()
    ed.undo()
    assert ed.get_text() == "prop"


def test_snippet_typing_in_placeholder_does_not_shift_later_stops(ed):
    expand(ed, "def")
    # first stop selected ('name'); type a longer name over it
    ed.text.delete("sel.first", "sel.last")
    ed.text.insert("insert", "long_function_name")
    assert ed._on_tab(None) == "break"
    assert ed.text.get("sel.first", "sel.last") == "params"


def test_snippet_repeated_placeholder_is_one_stop_and_mirrored(ed):
    expand(ed, "prop")
    assert len(ed._snippet_tab_stops) == 1  # both ${1:name} are one stop
    ed.text.delete("sel.first", "sel.last")
    ed.text.insert("insert", "value")
    ed._on_tab(None)
    assert ed.get_text() == "@property\ndef value(self):\n    return self._value"
    assert not ed._snippet_tab_stops and not ed._snippet_marks


def test_tab_outside_snippet_region_is_normal_tab(ed):
    ed.set_text("before\ndef")
    ed.text.mark_set("insert", "end-1c")
    assert ed._try_expand_snippet()
    ed.text.tag_remove("sel", "1.0", "end")  # a click would clear the placeholder selection
    ed.text.mark_set("insert", "1.3")
    ed._on_tab(None)
    assert not ed._snippet_tab_stops
    assert ed.get_text().startswith("bef    ore\n")


# --- completion -------------------------------------------------------------

def test_completion_select_with_wide_chars_before_word(ed):
    ed.set_text("s = '\U0001F600中' + pri")
    ed.text.mark_set("insert", "end-1c")
    ed._on_completion_select(SimpleNamespace(name="print"))
    assert ed.get_text() == "s = '\U0001F600中' + print"
    ed.undo()
    assert ed.get_text() == "s = '\U0001F600中' + pri"


def test_backspace_keyrelease_refreshes_visible_popup(ed):
    calls = []
    ed._completion_popup.is_visible = lambda: True
    ed._trigger_completion = lambda ev: calls.append(ev.keysym)
    ed.set_text("prin")
    ed.text.mark_set("insert", "end-1c")
    ed._popup_at = ed._completion_place()  # as a request at this point leaves it
    ed.text.delete("insert-1c")
    ed._follow_popup(SimpleNamespace(keysym="BackSpace"))
    assert calls == ["BackSpace"]


# --- misc / lifecycle -------------------------------------------------------

def test_replace_all_is_single_undo_step(ed):
    ed.set_text("a b a b a")
    assert ed.replace_text("a", "zz", all_occurrences=True) == 3
    assert ed.get_text() == "zz b zz b zz"
    ed.undo()
    assert ed.get_text() == "a b a b a"


def test_set_cursor_position_clamps(ed):
    ed.set_text("abc")
    ed.set_cursor_position(1, 0)
    assert ed.get_cursor_position() == (1, 1)


def test_destroy_cancels_pending_idle_callbacks(root):
    e = CodeEditor(root)
    e.pack()
    root.update()
    ran = []
    e._highlighter.match_brackets = lambda: ran.append(1)
    e._on_bracket(None)
    assert e._idle_pending
    e.destroy()
    assert not e._idle_pending
    root.update()
    assert ran == []


def test_destroy_cancels_pending_highlight(root):
    e = CodeEditor(root)
    e.pack()
    e.text.insert("end", "x = 1")
    root.update_idletasks()
    e._highlighter.schedule_highlight(10_000)
    pending = e._highlighter._pending_highlight
    assert pending
    e.destroy()
    assert e._highlighter._pending_highlight is None


# --- async completion ---------------------------------------------------------

class _SlowCompleter(Completer):
    def __init__(self, delay):
        super().__init__()
        self.delay = delay
        self.calls = []

    def get_completions(self, source, line, column, filepath=None):
        self.calls.append(source)
        time.sleep(self.delay)
        return [Completion(name=source.split("\n")[line - 1][:column] + "_x",
                           type="variable")]


def _async_ed(ed, delay):
    ed.settings = SimpleNamespace(get=lambda k, d=None: True, theme="light", tab_width=4)
    ed._completer.shutdown()
    ed._completer = _SlowCompleter(delay)
    shown = []
    ed._completion_popup.show = lambda comps, x, y: shown.append([c.name for c in comps])
    ed._completion_popup.hide = lambda: None
    return shown


def _pump(root, cond, timeout=5.0):
    end = time.time() + timeout
    while not cond() and time.time() < end:
        root.update()
        time.sleep(0.005)


def test_completion_does_not_block_tk_thread(ed, root):
    shown = _async_ed(ed, 0.5)
    ed.text.insert("1.0", "abc")
    ed.text.mark_set("insert", "end-1c")
    t0 = time.perf_counter()
    ed._trigger_completion(None)
    root.update()
    assert time.perf_counter() - t0 < 0.25  # worker sleeps 0.5s
    assert shown == []
    _pump(root, lambda: shown)
    assert shown == [["abc_x"]]


def test_stale_completion_results_are_dropped(ed, root):
    shown = _async_ed(ed, 0.2)
    ed.text.insert("1.0", "ab")
    ed._trigger_completion(None)           # request 1 (slow, running)
    time.sleep(0.05)
    ed.text.insert("end-1c", "c")
    ed._trigger_completion(None)           # request 2 supersedes
    ed.text.insert("end-1c", "d")          # cursor moves after request 2
    _pump(root, lambda: len(ed._completer.calls) >= 2 and ed._completion_ctx is None)
    root.update()
    assert shown == []  # 1 superseded, 2 stale because the text changed


def test_destroy_cancels_completion_poll(ed, root):
    _async_ed(ed, 0.3)
    ed.text.insert("1.0", "ab")
    ed._trigger_completion(None)
    assert ed._completion_poll is not None
    ed.destroy()
    assert ed._completion_poll is None
    root.update()  # a leaked after() would raise on the dead widget
    time.sleep(0.4)
    root.update()


# --- per-keystroke cost on a large file ---------------------------------------

def test_typing_cost_on_20k_line_file_is_bounded(ed, root):
    ed.set_text("\n".join(f"def f{i}(a):\n    return a + {i}" for i in range(10000)))
    ed.set_lines_changed_callback(lambda start, delta: None)
    ed.settings = SimpleNamespace(get=lambda k, d=None: True, theme="light", tab_width=4)
    ed.text.mark_set("insert", "end-1c")
    ed.text.see("insert")
    root.update()
    ev = SimpleNamespace(keysym="x")
    n = 40
    t0 = time.perf_counter()
    for _ in range(n):
        ed.text.insert("insert", " ")  # prefix ends in space: no completion context
        ed._on_key_release(ev)
        ed._trigger_completion(None)
        ed._on_cursor_change()
        root.update_idletasks()
    per_key = (time.perf_counter() - t0) / n
    assert per_key < 0.05, f"{per_key * 1000:.1f} ms per keystroke"


# --- highlighting after scroll / far-away edits --------------------------------

def _tags_at(ed, index):
    return set(ed.text.tag_names(index)) & {"string", "comment", "keyword"}


def _settle(root, ms=250):
    end = time.time() + ms / 1000
    while time.time() < end:
        root.update()
        time.sleep(0.005)


def test_scrolling_highlights_newly_exposed_lines(ed, root):
    ed.pack(fill="both", expand=True)
    root.geometry("600x300")
    root.deiconify()
    ed.set_text("\n".join(f"def f{i}(): return 1" for i in range(3000)))
    _settle(root)
    ed.text.tag_remove("keyword", "1.0", "end")  # simulate lines left stale
    ed._on_scrollbar("moveto", "0.66")
    _settle(root)
    first = ed.text.index("@0,0")
    assert "keyword" in _tags_at(ed, first.split(".")[0] + ".0")


def test_triple_quote_far_above_viewport_restyles_viewport(ed, root):
    ed.pack(fill="both", expand=True)
    root.geometry("600x300")
    root.deiconify()
    lines = [f"x{i} = 1" for i in range(3000)]
    lines[2499] = 's = "closing \'\'\' here"'
    ed.set_text("\n".join(lines))
    ed.text.yview_moveto(2490 / 3000)
    _settle(root)
    assert "string" not in _tags_at(ed, "2495.0")
    ed.text.mark_set("insert", "10.0")
    ed.text.insert("insert", "'''")
    _settle(root)
    # Everything from line 10 down to the next ''' (line 2500) is now a string
    assert "string" in _tags_at(ed, "2495.1")
    assert "keyword" not in _tags_at(ed, "2495.1")


def test_programmatic_edit_away_from_cursor_is_rehighlighted(ed, root):
    ed.set_text("\n".join(f"x{i} = {i}" for i in range(1, 11)) + "\n")
    ed.text.mark_set("insert", "1.0")
    root.update()
    spans = []
    real = ed._highlighter.highlight_region
    ed._highlighter.highlight_region = lambda a, b: (spans.append((a, b)), real(a, b))
    time.sleep(0.05)
    root.update()
    spans.clear()
    ed.replace_text("x8", "y8", all_occurrences=True)
    time.sleep(0.1)
    root.update()
    assert spans, "no re-highlight scheduled"
    first = int(spans[0][0].split(".")[0])
    last = int(spans[-1][1].split(".")[0])
    assert first <= 8 <= last


def _themed_editor(root):
    from idlenext.ui import design
    from idlenext.ui.editor import CodeEditor
    design.apply_appearance(root, "light")
    root.geometry("600x400")
    ed = CodeEditor(root)
    ed.pack(fill="both", expand=True)
    ed.set_text("\n".join(f"x = {i}" for i in range(200)))
    ed.show_minimap(True)
    root.deiconify()
    root.update()
    return ed


def test_appearance_switch_retheme_gutter_text_minimap(root):
    from idlenext.ui import design
    ed = _themed_editor(root)
    light = (ed.text.cget("background"), ed.line_numbers.cget("bg"),
             ed.minimap.cget("bg"), ed.line_numbers._fg_color)
    design.apply_appearance(root, "dark")
    root.update()
    dark = (ed.text.cget("background"), ed.line_numbers.cget("bg"),
            ed.minimap.cget("bg"), ed.line_numbers._fg_color)
    assert ed.text.cget("background") == "#1e1e1e"
    assert ed.line_numbers.cget("bg") == "#1e1e1e"
    assert ed.minimap.cget("bg") != "#1e1e1e"      # slightly shifted from editor bg
    assert all(a != b for a, b in zip(light, dark, strict=True))
    assert ed.line_numbers._error_color == design.current(root)["error"]
    design.apply_appearance(root, "light")
    root.update()
    assert ed.text.cget("background") == "#ffffff"
    ed.destroy()


def test_gutter_width_stable_and_cursor_line_emphasised(root):
    ed = _themed_editor(root)
    w = ed.line_numbers.winfo_reqwidth()
    ed.set_cursor_position(150, 0)
    ed.line_numbers.redraw()
    assert ed.line_numbers.winfo_reqwidth() == w   # 3-digit floor: no jitter
    ed.set_cursor_position(7, 0)
    ed._on_cursor_change()
    ed.text.see("1.0")
    root.update()
    ed.line_numbers.redraw()
    fills = {ed.line_numbers.itemcget(i, "text"): ed.line_numbers.itemcget(i, "fill")
             for i in ed.line_numbers.find_withtag("line_number")}
    assert fills["7"] == ed.line_numbers._text_color
    assert fills["8"] == ed.line_numbers._fg_color
    ed.destroy()


def test_breakpoint_marker_uses_error_token_and_scrollbar_autohides(root):
    from idlenext.ui import design
    ed = _themed_editor(root)
    ed.set_breakpoints({3})
    ovals = ed.line_numbers.find_withtag("breakpoint")
    assert len(ovals) == 1
    assert ed.line_numbers.itemcget(ovals[0], "fill") == design.current(root)["error"]
    assert not ed._h_scrollbar.winfo_ismapped()      # short lines, no x-scroll
    assert ed._v_scrollbar.winfo_ismapped()          # 200 lines overflow
    ed.set_text("a = 1")
    root.update()
    assert not ed._v_scrollbar.winfo_ismapped()
    ed.destroy()


def test_programmatic_cursor_moves_sync_gutter_and_callback(ed, root):
    tk_root = root
    ed.set_text("\n".join(f"line {i}" for i in range(1, 201)))
    seen = []
    ed.set_cursor_callback(lambda ln, col: seen.append((ln, col)))
    for move in (
        lambda: ed.text.mark_set("insert", "123.0"),
        lambda: ed.set_cursor_position(50, 3),
        lambda: ed.goto_line(7),
    ):
        move()
        tk_root.update()
        line, col = ed.get_cursor_position()
        assert seen[-1] == (line, col)
        assert ed.line_numbers._cursor_line == line
        ranges = ed.text.tag_ranges("current_line")
        if ranges:
            assert str(ranges[0]).split(".")[0] == str(line)
    assert seen[-1] == (7, 1)


def test_set_text_keeps_cursor_at_top_on_fresh_editor(ed, root):
    ed.set_text("a\nb\nc\n")
    root.update()
    assert ed.get_cursor_position() == (1, 1)
    ed.goto_line(3)
    ed.set_text("a\nb\nc\n")
    root.update()
    assert ed.get_cursor_position() == (1, 1)
    ed.goto_line(3)
    ed.set_text("a\n", keep_cursor=True)  # reload clamps the old position
    root.update()
    assert ed.get_cursor_position()[0] <= 2

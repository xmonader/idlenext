from tkinter import ttk

from idlenext.ui.tab_manager import TabManager


def make(root, **kw):
    tm = TabManager(root, **kw)
    tm.pack(fill="both", expand=True)
    return tm


def test_reopen_old_path_after_save_as_gets_distinct_tab(root):
    tm = make(root)
    a = tm.add_tab(ttk.Frame(tm), filepath="/tmp/a.py")
    tm.set_tab_filepath(a, "/tmp/b.py")
    a2 = tm.add_tab(ttk.Frame(tm), filepath="/tmp/a.py")
    assert a2 != a
    assert len(tm.get_all_tab_ids()) == 2
    assert tm.get_tab_filepath(a) == "/tmp/b.py"


def test_custom_title_survives_modified_toggle(root):
    tm = make(root)
    t = tm.add_tab(ttk.Frame(tm), filepath="/tmp/a.py", title="Custom")
    tm.set_modified(t, True)
    assert tm.tab(tm.get_tab_frame(t), "text") == "* Custom"
    tm.set_modified(t, False)
    assert tm.tab(tm.get_tab_frame(t), "text") == "Custom"


def test_close_all_stops_when_cancelled(root):
    answers = {}
    tm = make(root, on_tab_close_request=lambda tid, fp: answers.get(fp, True))
    for n in "abc":
        tm.add_tab(ttk.Frame(tm), filepath=f"/tmp/{n}.py")
    answers["/tmp/b.py"] = False
    tm._context_tab_id = None
    tm._close_all_tabs()
    assert [tm.get_tab_filepath(t) for t in tm.get_all_tab_ids()] == ["/tmp/b.py", "/tmp/c.py"]


def test_remove_tab_destroys_frame_and_respects_cancel(root):
    tm = make(root, on_tab_close_request=lambda tid, fp: False)
    f = ttk.Frame(tm)
    t = tm.add_tab(f, filepath="/tmp/a.py")
    assert tm.remove_tab(t) is False and f.winfo_exists()
    tm._on_tab_close_request = None
    assert tm.remove_tab(t) is True
    assert not f.winfo_exists()


def _frames(tm, n):
    return [tm.add_tab(ttk.Frame(tm), filepath=f"/tmp/t{i}.py") for i in range(n)]


def test_close_selects_neighbour_and_updates_selection(root):
    tm = make(root)
    a, b, c = _frames(tm, 3)
    tm.select_tab(b)
    assert tm.remove_tab(b) is True
    assert tm.get_current_tab_id() == c
    assert tm.remove_tab(c) is True
    assert tm.get_current_tab_id() == a
    assert tm.remove_tab(a) is True
    assert tm.get_current_tab_id() is None


def test_only_selected_frame_is_mapped(root):
    tm = make(root)
    a, b = _frames(tm, 2)
    root.update_idletasks()
    assert tm.get_tab_frame(b).winfo_manager() == "pack"
    assert tm.get_tab_frame(a).winfo_manager() == ""


def test_dirty_state_is_reflected_and_cleared(root):
    tm = make(root)
    (a,) = _frames(tm, 1)
    tm.set_modified(a, True)
    assert tm.is_modified(a) and tm.get_modified_tabs() == [a]
    tm.set_modified(a, False)
    assert not tm.is_modified(a)


def test_select_next_wraps_both_directions(root):
    tm = make(root)
    a, b, c = _frames(tm, 3)
    assert tm.get_current_tab_id() == c
    tm.select_next(1)
    assert tm.get_current_tab_id() == a
    tm.select_next(-1)
    assert tm.get_current_tab_id() == c


def test_truncate_title_and_tooltip(root):
    from idlenext.ui.tab_manager import MAX_TITLE_CHARS, truncate_title
    long_name = "a_very_long_module_name_indeed_yes.py"
    out = truncate_title(long_name)
    assert len(out) == MAX_TITLE_CHARS and out.endswith("…")
    assert truncate_title("short.py") == "short.py"
    tm = make(root)
    t = tm.add_tab(ttk.Frame(tm), filepath="/tmp/" + long_name)
    assert tm._tooltip_text(t) == "/tmp/" + long_name


def _bar_click(tm, tab_id, button=1, close=False):
    bar = tm._bar
    bar.update()
    bar._compute_layout()
    for tid, x0, x1 in bar._layout:
        if tid == tab_id:
            x = (x1 - 14 if close else x0 + 20) - bar._offset
            ev = type("E", (), dict(x=x, y=10, x_root=0, y_root=0, delta=0))()
            {1: bar._on_press, 2: bar._on_middle}[button](ev)
            return
    raise AssertionError("tab not laid out")


def test_click_close_glyph_and_middle_click_close_tab(root):
    root.geometry("600x300")
    root.deiconify()
    root.update()
    tm = make(root)
    a, b, c = _frames(tm, 3)
    tm.update()
    _bar_click(tm, b, close=True)
    assert tm.get_all_tab_ids() == [a, c]
    _bar_click(tm, a, 2)
    assert tm.get_all_tab_ids() == [c]
    _bar_click(tm, c)  # plain click selects, does not close
    assert tm.get_all_tab_ids() == [c]


def test_double_click_empty_area_requests_new_tab(root):
    root.geometry("600x300")
    root.deiconify()
    root.update()
    calls = []
    tm = make(root, on_new_tab_request=lambda: calls.append(1))
    _frames(tm, 1)
    tm.update()
    bar = tm._bar
    ev = type("E", (), dict(x=bar.winfo_width() - 5, y=10))()
    bar._on_double(ev)
    assert calls == [1]
    ev.x = 5  # on the tab itself
    bar._on_double(ev)
    assert calls == [1]


def test_overflow_scrolls_to_selected_and_lists_all_tabs(root):
    root.geometry("300x200")
    root.deiconify()
    root.update()
    tm = make(root)
    ids = [tm.add_tab(ttk.Frame(tm), filepath=f"/tmp/file_number_{i}.py") for i in range(12)]
    tm.update()
    bar = tm._bar
    assert bar.overflowing()
    assert bar._offset > 0  # last tab (selected) was scrolled into view
    tm.select_tab(ids[0])
    tm.update()
    assert bar._offset == 0
    assert bar.tab_at(bar.winfo_width() - 3) is None  # overflow button, not a tab


def test_close_request_cancel_keeps_tab(root):
    tm = make(root, on_tab_close_request=lambda tid, fp: False)
    (a,) = _frames(tm, 1)
    assert tm.remove_tab(a) is False
    assert tm.get_all_tab_ids() == [a]


def test_empty_widget_shown_only_without_tabs(root):
    tm = make(root)
    w = ttk.Label(tm, text="welcome")
    tm.set_empty_widget(w)
    assert tm.is_empty_widget_visible()
    (a,) = _frames(tm, 1)
    assert not tm.is_empty_widget_visible() and w.winfo_manager() == ""
    tm.remove_tab(a)
    assert tm.is_empty_widget_visible()

import tkinter as tk
from tkinter import ttk

from idlenext.ui.tab_manager import TabManager
from tests.tk_fixtures import root  # noqa: F401


def make(root, **kw):
    tm = TabManager(root, **kw)
    tm.pack()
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

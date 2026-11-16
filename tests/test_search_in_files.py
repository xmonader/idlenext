import os
import re
import threading

import pytest

from idlenext.ui.dialogs.search_in_files import (
    build_file_matcher, build_search_regex, replace_in_file, search_files,
)


def run(root, query, filt="*.py", **kw):
    rx = build_search_regex(query, kw.get("cs", False), kw.get("rx", False), kw.get("ww", False))
    return list(search_files(str(root), rx, build_file_matcher(filt)))


def test_invalid_regex_raises():
    with pytest.raises(re.error):
        build_search_regex("(", False, True, False)


def test_whole_word_alternation_is_grouped():
    rx = build_search_regex("foo|bar", False, True, True)
    assert rx.search("foobar") is None
    assert rx.search("a bar b")


def test_file_filter_with_regex_metachars_and_empty():
    m = build_file_matcher("*.py, [x].txt")
    assert m("a.py") and not m("a.pyc")
    assert build_file_matcher("")("anything.bin")


def test_skips_binary_vendor_hidden_and_large(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("needle\n")
    (tmp_path / "bin.py").write_bytes(b"needle\0\x00\xff")
    for d in ("node_modules", ".git", ".venv", "__pycache__"):
        (tmp_path / d).mkdir()
        (tmp_path / d / "x.py").write_text("needle\n")
    import idlenext.ui.dialogs.search_in_files as m
    monkeypatch.setattr(m, "MAX_FILE_SIZE", 10)
    (tmp_path / "big.py").write_text("needle" * 10)
    res = run(tmp_path, "needle")
    assert [os.path.basename(r.filepath) for r in res] == ["a.py"]


def test_undecodable_file_does_not_crash(tmp_path):
    (tmp_path / "a.py").write_bytes(b"\xff\xfe needle \xff\n")
    assert len(run(tmp_path, "needle")) == 1


def test_symlink_loop_terminates(tmp_path):
    (tmp_path / "a.py").write_text("needle\n")
    os.symlink(tmp_path, tmp_path / "loop")
    assert len(run(tmp_path, "needle")) == 1


def test_cancel_stops_search(tmp_path):
    (tmp_path / "a.py").write_text("needle\n" * 5)
    ev = threading.Event()
    ev.set()
    rx = build_search_regex("needle", False, False, False)
    assert list(search_files(str(tmp_path), rx, lambda n: True, ev)) == []


def test_replace_literal_ignores_backrefs_and_preserves_crlf(tmp_path):
    p = tmp_path / "a.py"
    p.write_bytes(b"x = 1\r\nfoo\r\nfoo\n")
    rx = build_search_regex("foo", False, False, False)
    assert replace_in_file(str(p), rx, r"a\1b", False) == 2
    assert p.read_bytes() == b"x = 1\r\na\\1b\r\na\\1b\n"


def test_replace_refuses_undecodable_and_leaves_file(tmp_path):
    p = tmp_path / "a.py"
    p.write_bytes(b"foo \xff\n")
    rx = build_search_regex("foo", False, False, False)
    with pytest.raises(UnicodeDecodeError):
        replace_in_file(str(p), rx, "bar", False)
    assert p.read_bytes() == b"foo \xff\n"


def test_replace_bad_template_leaves_file(tmp_path):
    p = tmp_path / "a.py"
    p.write_text("foo\n")
    rx = build_search_regex("foo", False, True, False)
    with pytest.raises(re.error):
        replace_in_file(str(p), rx, r"\9", True)
    assert p.read_text() == "foo\n"
    assert [f.name for f in tmp_path.iterdir()] == ["a.py"]


def test_replace_keeps_mode_and_symlink(tmp_path):
    real = tmp_path / "real.py"
    real.write_text("foo\n")
    os.chmod(real, 0o755)
    link = tmp_path / "link.py"
    os.symlink(real, link)
    rx = build_search_regex("foo", False, False, False)
    replace_in_file(str(link), rx, "bar", False)
    assert os.path.islink(link) and real.read_text() == "bar\n"
    assert os.stat(real).st_mode & 0o777 == 0o755


@pytest.fixture
def root():
    import tkinter as tk
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    r.withdraw()
    yield r
    r.destroy()


def test_dialog_reports_invalid_regex_and_searches(root, tmp_path):
    from idlenext.ui.dialogs.search_in_files import SearchInFilesDialog
    (tmp_path / "a.py").write_text("hello needle\n")
    d = SearchInFilesDialog(root, str(tmp_path))
    d.search_var.set("(")
    d.regex_var.set(True)
    d._do_search()
    assert "Invalid regex" in d.status_var.get()
    d.regex_var.set(False)
    d.search_var.set("needle")
    d._do_search()
    d._search_thread.join(5)
    import time
    deadline = time.time() + 5
    while time.time() < deadline and d.search_btn.instate(["disabled"]):
        root.update()
        time.sleep(0.02)
    assert d.status_var.get() == "Found 1 results"
    d.destroy()


def _search_done(root, d):
    import time
    d._search_thread.join(5)
    deadline = time.time() + 5
    while time.time() < deadline and d.search_btn.instate(["disabled"]):
        root.update()
        time.sleep(0.02)


def test_replace_all_refuses_stale_query_and_uses_snapshot(root, tmp_path, monkeypatch):
    import tkinter.messagebox as mb
    from idlenext.ui.dialogs.search_in_files import SearchInFilesDialog
    f = tmp_path / "a.py"
    f.write_text("alpha = 1\nbeta = 2\n")
    monkeypatch.setattr(mb, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(mb, "showwarning", lambda *a, **k: None)
    d = SearchInFilesDialog(root, str(tmp_path))
    d.search_var.set("alpha")
    d._do_search()
    _search_done(root, d)
    d.search_var.set("beta")
    d.replace_var.set("ZZZ")
    d._do_replace_all()
    assert f.read_text() == "alpha = 1\nbeta = 2\n"
    assert "search again" in d.status_var.get()
    # unchanged settings: replaces exactly what was searched
    d.search_var.set("alpha")
    d._do_replace_all()
    assert f.read_text() == "ZZZ = 1\nbeta = 2\n"
    d.destroy()


def test_results_group_by_file_highlight_match_and_open_on_enter(root, tmp_path):
    from idlenext.ui.dialogs.search_in_files import SearchInFilesDialog
    (tmp_path / "a.py").write_text("x = 1\n    needle = 2\n")
    (tmp_path / "b.py").write_text("needle\n")
    opened = []
    d = SearchInFilesDialog(root, str(tmp_path),
                            on_result_select=lambda *a: opened.append(a))
    d.update()
    d.search_var.set("needle")
    d.search_entry.event_generate("<Return>")  # Enter = Search
    _search_done(root, d)
    txt = d.results.get("1.0", "end")
    assert "a.py  (1)" in txt and "b.py  (1)" in txt
    hits = d.results.tag_ranges("hit")
    assert len(hits) == 4 and d.results.get(hits[0], hits[1]) == "needle"
    assert d._selected_line is not None  # first result preselected
    first = d._selected_line
    d.results.focus_force()
    d.update()
    d.results.event_generate("<Down>")
    assert d._selected_line > first  # Down moved to the next result
    d.results.event_generate("<Return>")
    assert len(opened) == 1 and opened[0][0].endswith(("a.py", "b.py"))
    d.destroy()

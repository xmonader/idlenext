import re
import time

import pytest

from idlenext.ui.dialogs.regex_tester import RegexTimeout, evaluate_regex


def test_groups_names_and_none():
    m = evaluate_regex(r"(?P<a>x)(y)?(?P<b>x)", 0, "xx")
    assert m[0]["groups"] == [[0, "(full match)", "xx"], [1, "a", "x"], [2, "", None], [3, "b", "x"]]


def test_duplicate_group_values_get_own_names():
    m = evaluate_regex(r"(?P<a>x)(?P<b>x)", 0, "xx")
    assert [g[1] for g in m[0]["groups"][1:]] == ["a", "b"]


def test_invalid_pattern_raises_re_error():
    with pytest.raises(re.error):
        evaluate_regex("(", 0, "x")


def test_catastrophic_pattern_times_out_quickly():
    t = time.time()
    with pytest.raises(RegexTimeout):
        evaluate_regex(r"(a+)+$", 0, "a" * 40 + "b", timeout=1.0)
    assert time.time() - t < 5


def test_match_cap():
    assert len(evaluate_regex("a", 0, "a" * 50, max_matches=10)) == 10


def test_unicode_text_roundtrip():
    m = evaluate_regex("é+", 0, "aééb")
    assert (m[0]["start"], m[0]["end"]) == (1, 3)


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


def test_dialog_highlights_and_survives_destroy(root):
    from idlenext.ui.dialogs.regex_tester import RegexTesterDialog
    d = RegexTesterDialog(root)
    d.set_test_string("ab\ncd ab")
    d.set_pattern("ab")
    assert d.test_text.tag_ranges("match")[2:4] and str(d.test_text.tag_ranges("match")[2]) == "2.3"
    d.pattern_var.set("x")  # schedules debounce
    d.destroy()
    root.update()
    time.sleep(0.4)
    root.update()  # must not raise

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


def test_dialog_enter_runs_test_once_and_errors_use_error_style(root):
    from idlenext.ui.dialogs.regex_tester import RegexTesterDialog
    d = RegexTesterDialog(root)
    d.update()
    d.set_test_string("a1 b2")
    runs = []
    orig = d._run_test
    d._run_test = lambda: (runs.append(1), orig())[1]
    d.buttons["Test"].configure(command=d._run_test)
    d._primary = d._run_test
    d.pattern_var.set(r"\w(\d)")
    d.pattern_entry.event_generate("<Return>")
    assert len(runs) == 1 and d.status_var.get() == "Found 2 match(es)"
    assert str(d.status_label.cget("style")) == "DialogSmall.TLabel"
    d.pattern_var.set("(")
    d._run_test()
    assert d.status_var.get().startswith("Error:")
    assert str(d.status_label.cget("style")) == "DialogError.TLabel"
    d.destroy()


def test_dialog_match_tags_follow_theme_switch(root):
    from idlenext.ui import design
    from idlenext.ui.dialogs.regex_tester import RegexTesterDialog
    design.apply_appearance(root, "light")
    d = RegexTesterDialog(root)
    light = d.test_text.tag_cget("match", "background")
    design.apply_appearance(root, "dark")
    root.update()
    assert d.test_text.tag_cget("match", "background") != light
    assert d.test_text.cget("background") == design.DARK["input_bg"]
    d.destroy()

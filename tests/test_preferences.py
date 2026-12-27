import pytest

from idlenext.ui.dialogs.preferences import parse_int_field


@pytest.mark.parametrize("raw", ["", "abc", "1.5", "7", "73"])
def test_parse_int_field_rejects(raw):
    with pytest.raises(ValueError):
        parse_int_field(raw, "Font Size", 8, 72)


def test_parse_int_field_accepts_whitespace():
    assert parse_int_field(" 12 ", "Font Size", 8, 72) == 12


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


def test_dialog_bad_input_changes_nothing_and_keeps_open(root, tmp_path):
    from idlenext.core.settings import Settings
    from idlenext.ui.dialogs import preferences as prefs
    st = Settings(config_file=tmp_path / "s.json")
    before = dict(st._settings)
    d = prefs.PreferencesDialog(root, st)
    d.fontsize_var.set("abc")
    d.tabwidth_var.set("4")
    d._ok()
    assert "Font Size" in d.error_var.get()  # inline, no popup
    assert str(d._field_widgets["font_size"].cget("style")) == "Invalid.TSpinbox"
    assert d.winfo_exists()
    assert st._settings == before
    d.fontsize_var.set("14")
    assert str(d._field_widgets["font_size"].cget("style")) == ""  # editing clears it
    assert d.error_var.get() == ""
    assert d._apply() is True
    assert st.get("font_size") == 14
    d.destroy()


def test_theme_preview_applies_live_and_cancel_reverts(root, tmp_path):
    from idlenext.core.settings import Settings
    from idlenext.ui.dialogs import preferences as prefs
    st = Settings(config_file=tmp_path / "s.json")
    st.set("theme", "light", save=False)
    applied = []
    d = prefs.PreferencesDialog(root, st, on_apply=lambda: applied.append(st.get("theme")))
    d.update()
    d.theme_var.set("dark")
    d.theme_combo.event_generate("<<ComboboxSelected>>")
    assert applied == ["dark"] and st.get("theme") == "dark"
    d.theme_combo.event_generate("<Escape>")
    assert applied == ["dark", "light"] and st.get("theme") == "light"
    assert not d.winfo_exists()


def test_enter_applies_and_closes(root, tmp_path):
    from idlenext.core.settings import Settings
    from idlenext.ui.dialogs import preferences as prefs
    st = Settings(config_file=tmp_path / "s.json")
    d = prefs.PreferencesDialog(root, st)
    d.update()
    d.fontsize_var.set("15")
    d.theme_combo.event_generate("<Return>")
    assert st.get("font_size") == 15 and not d.winfo_exists()


def test_squeeze_threshold_is_a_validated_preference(root, tmp_path):
    from idlenext.core.settings import Settings
    from idlenext.ui.dialogs import preferences as prefs
    st = Settings(config_file=tmp_path / "s.json")
    assert st.get("shell_squeeze_lines") == 50
    d = prefs.PreferencesDialog(root, st)
    d.squeeze_var.set("3")
    assert d._apply() is False and "Squeeze" in d.error_var.get()
    d.squeeze_var.set("120")
    assert d._apply() is True
    assert st.get("shell_squeeze_lines") == 120
    d.destroy()

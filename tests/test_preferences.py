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


def test_dialog_bad_input_changes_nothing_and_keeps_open(root, tmp_path, monkeypatch):
    from idlenext.core.settings import Settings
    from idlenext.ui.dialogs import preferences as prefs
    shown = []
    monkeypatch.setattr(prefs.messagebox, "showerror", lambda *a, **k: shown.append(a))
    st = Settings(config_file=tmp_path / "s.json")
    before = dict(st._settings)
    d = prefs.PreferencesDialog(root, st)
    d.fontsize_var.set("abc")
    d.tabwidth_var.set("4")
    d._ok()
    assert shown and "Font Size" in shown[0][1]
    assert d.winfo_exists()
    assert st._settings == before
    d.fontsize_var.set("14")
    assert d._apply() is True
    assert st.get("font_size") == 14
    d.destroy()

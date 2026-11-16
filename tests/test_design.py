"""Design system: tokens, fonts, ttk theming, runtime switching."""
import tkinter.font as tkfont
from tkinter import ttk

import pytest

from idlenext.services.syntax.themes import THEMES, appearance_for, get_theme
from idlenext.ui import design


def test_token_sets_have_same_keys():
    assert set(design.LIGHT) == set(design.DARK)
    for pal in (design.LIGHT, design.DARK):
        for key, val in pal.items():
            assert len(val) == 7 and val.startswith("#"), key


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_text_contrast(mode):
    p = design.PALETTES[mode]
    for surface in ("window_bg", "sidebar_bg", "editor_bg", "panel_bg", "elevated_bg"):
        assert design.contrast_ratio(p["text"], p[surface]) >= 4.5, surface
        assert design.contrast_ratio(p["text_muted"], p[surface]) >= 3.0, surface
    assert design.contrast_ratio(p["text_on_accent"], p["accent"]) >= 4.5
    assert design.contrast_ratio(p["selection_fg"], p["selection_bg"]) >= 4.5


@pytest.mark.parametrize("name", ["light", "dark"])
def test_editor_theme_text_contrast(name):
    t = get_theme(name)
    for attr in ("foreground", "keyword", "builtin", "string", "comment", "number",
                 "class_name", "function_name", "parameter", "constant", "error"):
        assert design.contrast_ratio(getattr(t, attr), t.background) >= 4.5, attr


def test_theme_appearance_mapping():
    assert {n: appearance_for(n) for n in THEMES} == {
        "light": "light", "solarized-light": "light",
        "dark": "dark", "monokai": "dark", "solarized-dark": "dark"}
    assert appearance_for("solarized_dark") == "dark"  # palette command spelling
    assert appearance_for("nope") == "light"


def test_resolve_family_picks_installed_case_insensitive():
    assert design.resolve_family(["Nope", "dejavu sans"], ["DejaVu Sans", "X"]) == "DejaVu Sans"
    assert design.resolve_family(["Nope"], ["X"]) == ""


def test_fonts_resolve_to_installed_families(root):
    fams = set(tkfont.families(root))
    ui = design.resolve_ui_family(root)
    mono = design.resolve_mono_family(root, "Monospace")
    assert ui in fams or ui == "TkDefaultFont"
    assert mono in fams or mono == "TkFixedFont"
    assert design.resolve_mono_family(root, "Definitely Not A Font") == mono


def test_user_code_font_respected(root):
    fams = tkfont.families(root)
    if "DejaVu Sans Mono" not in fams:
        pytest.skip("font not installed")
    assert design.resolve_mono_family(root, "DejaVu Sans Mono") == "DejaVu Sans Mono"


def test_apply_appearance_switches_style_and_fires_event(root):
    seen = []
    root.bind(design.APPEARANCE_EVENT, lambda e: seen.append(1))
    style = ttk.Style(root)

    design.apply_appearance(root, "light")
    root.update()
    assert style.lookup("TFrame", "background") == design.LIGHT["window_bg"]
    assert style.lookup("Treeview", "background") == design.LIGHT["sidebar_bg"]
    assert design.current(root) is design.LIGHT

    design.apply_appearance(root, "dark")
    root.update()
    assert style.lookup("TFrame", "background") == design.DARK["window_bg"]
    assert style.lookup("TLabel", "foreground") == design.DARK["text"]
    assert style.lookup("Accent.TButton", "background") == design.DARK["accent"]
    assert style.lookup("TEntry", "fieldbackground") == design.DARK["input_bg"]
    assert design.mode(root) == "dark"
    assert len(seen) == 2


def test_named_fonts_and_tk_defaults(root):
    design.apply_appearance(root, "light")
    for name in ("ui", "ui_medium", "ui_small", "ui_heading", "ui_title", "code"):
        assert design.font(root, name).actual("size") > 0
    assert (tkfont.nametofont("TkDefaultFont", root=root).actual("family")
            == design.font(root, "ui").actual("family"))
    assert design.font(root, "code").actual("size") == 11
    design.apply_appearance(root, "light", code_size=14)
    assert design.font(root, "code").actual("size") == 14


def test_existing_menus_are_rethemed(root):
    import tkinter as tk
    design.apply_appearance(root, "light")
    m = tk.Menu(root, tearoff=0)
    design.apply_appearance(root, "dark")
    assert str(m.cget("background")) == design.DARK["elevated_bg"]
    assert str(m.cget("activebackground")) == design.DARK["accent_subtle"]

"""IdleNext design system: tokens, fonts and ttk/tk theming.

Everything visual derives from here. Components must not hardcode colours or
fonts; they read ``palette(widget)`` / ``font(widget, name)`` and re-theme
their classic tk widgets when ``<<AppearanceChanged>>`` fires on the root.
"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk
from typing import Dict, Optional

APPEARANCE_EVENT = "<<AppearanceChanged>>"

# Spacing scale (px, 4px grid)
SP_1, SP_2, SP_3, SP_4, SP_6 = 4, 8, 12, 16, 24
SPACING = {"xs": 4, "sm": 8, "md": 12, "lg": 16, "xl": 24}

LIGHT: Dict[str, str] = {
    # surfaces
    "window_bg": "#F0F0F3",
    "sidebar_bg": "#F0F0F3",
    "editor_bg": "#FFFFFF",
    "panel_bg": "#FAFAFB",
    "elevated_bg": "#FFFFFF",
    "input_bg": "#FFFFFF",
    # text
    "text": "#1D1D1F",
    "text_muted": "#6B6B70",
    "text_disabled": "#A8A8AD",
    "text_on_accent": "#FFFFFF",
    # lines
    "border": "#DDDDE2",
    "border_strong": "#C4C4CB",
    # accent
    "accent": "#0A64D6",
    "accent_hover": "#0856B8",
    "accent_pressed": "#06479A",
    "accent_subtle": "#DCE9FB",
    "accent_text": "#0A64D6",
    # semantic
    "error": "#C9302C",
    "warning": "#9A6700",
    "success": "#1A7F37",
    "info": "#0A64D6",
    # interaction
    "hover_bg": "#E4E4E9",
    "pressed_bg": "#D9D9DF",
    "selection_bg": "#DCE9FB",
    "selection_fg": "#1D1D1F",
    "scroll_thumb": "#C9C9CF",
    "scroll_thumb_hover": "#A9A9B1",
    # editor gutter
    "gutter_bg": "#FFFFFF",
    "gutter_fg": "#8E8E93",
    # editor find highlights
    "find_match_bg": "#FBEBB5",
    "find_current_bg": "#F5C84C",
    "debug_line_bg": "#FFF4CC",
    # outline symbol kinds
    "symbol_class": "#B35C00",
    "symbol_function": "#7B3FC4",
    "symbol_method": "#0A64D6",
    "symbol_variable": "#0F7B6C",
}

DARK: Dict[str, str] = {
    "window_bg": "#252526",
    "sidebar_bg": "#252526",
    "editor_bg": "#1E1E1E",
    "panel_bg": "#1E1E1E",
    "elevated_bg": "#2D2D30",
    "input_bg": "#1E1E1E",
    "text": "#E6E6E6",
    "text_muted": "#9DA0A6",
    "text_disabled": "#5F6166",
    "text_on_accent": "#FFFFFF",
    "border": "#3A3A3D",
    "border_strong": "#4A4A4E",
    "accent": "#2F74DB",
    "accent_hover": "#3D82E8",
    "accent_pressed": "#2562C0",
    "accent_subtle": "#264F78",
    "accent_text": "#6CB0FF",
    "error": "#F2736F",
    "warning": "#D9A441",
    "success": "#5FB878",
    "info": "#6CB0FF",
    "hover_bg": "#2F2F33",
    "pressed_bg": "#3A3A3F",
    "selection_bg": "#264F78",
    "selection_fg": "#FFFFFF",
    "scroll_thumb": "#47474C",
    "scroll_thumb_hover": "#5E5E64",
    "gutter_bg": "#1E1E1E",
    "gutter_fg": "#7A7A80",
    "find_match_bg": "#45402A",
    "find_current_bg": "#7A6A24",
    "debug_line_bg": "#3B3620",
    "symbol_class": "#E3A04A",
    "symbol_function": "#B58CF0",
    "symbol_method": "#6CB0FF",
    "symbol_variable": "#4FC1B0",
}

PALETTES = {"light": LIGHT, "dark": DARK}

UI_FONT_PREFERENCE = ("Inter", "SF Pro Text", "Segoe UI", "IBM Plex Sans",
                      "Cantarell", "Noto Sans", "DejaVu Sans")
MONO_FONT_PREFERENCE = ("JetBrains Mono", "SF Mono", "Cascadia Code",
                        "IBM Plex Mono", "Hack", "DejaVu Sans Mono")

_AUTO_FONTS = ("", "monospace", "auto", "default")


def contrast_ratio(fg: str, bg: str) -> float:
    """WCAG 2.x contrast ratio between two #RRGGBB colours."""
    def lum(c: str) -> float:
        c = c.lstrip("#")
        chans = []
        for i in (0, 2, 4):
            v = int(c[i:i + 2], 16) / 255
            chans.append(v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4)
        return 0.2126 * chans[0] + 0.7152 * chans[1] + 0.0722 * chans[2]
    a, b = lum(fg), lum(bg)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def resolve_family(preference, available) -> str:
    """First preferred family that is installed (case-insensitive)."""
    lower = {f.lower(): f for f in available}
    for name in preference:
        if name.lower() in lower:
            return lower[name.lower()]
    return ""


def resolve_ui_family(root: tk.Misc) -> str:
    fams = tkfont.families(root)
    return resolve_family(UI_FONT_PREFERENCE, fams) or "TkDefaultFont"


def resolve_mono_family(root: tk.Misc, requested: Optional[str] = None) -> str:
    """Pick the editor font: the user's choice if installed, else best mono."""
    fams = tkfont.families(root)
    if requested and requested.strip().lower() not in _AUTO_FONTS:
        hit = resolve_family([requested], fams)
        if hit:
            return hit
    return resolve_family(MONO_FONT_PREFERENCE, fams) or "TkFixedFont"


def header_height(widget: tk.Misc) -> int:
    """Height shared by the tab strip and the side-panel header rows so they align."""
    return font(widget, "ui").metrics("linespace") + 2 * SP_2 + 4


SCROLLBAR_WIDTH = 10  # px; ttk scrollbars request this (clam thumb size = arrowsize)


class _State:
    """Per-root design state (stored on the Tk root as ``_idlenext_design``)."""

    def __init__(self) -> None:
        self.mode = "light"
        self.tokens: Dict[str, str] = LIGHT
        self.fonts: Dict[str, tkfont.Font] = {}
        self.sash_images: Dict[str, tk.PhotoImage] = {}
        self.sash_ready = False
        self.chevrons: Dict[str, tk.PhotoImage] = {}
        self.chevrons_ready = False


def _state(widget: tk.Misc) -> _State:
    root = widget._root()
    st = getattr(root, "_idlenext_design", None)
    if st is None:
        st = _State()
        root._idlenext_design = st
    return st


def current(widget: Optional[tk.Misc] = None) -> Dict[str, str]:
    """Active tokens for the root of ``widget`` (LIGHT when unset)."""
    if widget is None:
        return LIGHT
    return _state(widget).tokens


palette = current


def mode(widget: tk.Misc) -> str:
    return _state(widget).mode


def font(widget: tk.Misc, name: str) -> tkfont.Font:
    """Named font: ui, ui_medium, ui_small, ui_heading, ui_title, code, code_small."""
    st = _state(widget)
    if not st.fonts:
        _build_fonts(widget._root(), st)
    return st.fonts[name]


def _build_fonts(root: tk.Tk, st: _State, code_family: Optional[str] = None,
                 code_size: Optional[int] = None) -> None:
    ui = resolve_ui_family(root)
    mono = resolve_mono_family(root, code_family)
    size = int(code_size) if code_size else 11
    specs = {
        "ui": (ui, 10, "normal"),
        "ui_medium": (ui, 10, "bold"),
        "ui_small": (ui, 9, "normal"),
        "ui_heading": (ui, 9, "bold"),
        "ui_title": (ui, 13, "bold"),
        "ui_hero": (ui, 26, "bold"),
        "code": (mono, size, "normal"),
        "code_small": (mono, max(size - 2, 8), "normal"),
    }
    for name, (fam, sz, weight) in specs.items():
        if name in st.fonts:
            st.fonts[name].configure(family=fam, size=sz, weight=weight)
        else:
            st.fonts[name] = tkfont.Font(root=root, name=f"IdleNext_{name}",
                                         family=fam, size=sz, weight=weight,
                                         exists=False)
    # Make default widgets pick the UI font up
    for tk_name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont",
                    "TkCaptionFont", "TkSmallCaptionFont", "TkIconFont",
                    "TkTooltipFont"):
        try:
            tkfont.nametofont(tk_name, root=root).configure(family=ui, size=10)
        except tk.TclError:
            pass
    tkfont.nametofont("TkFixedFont", root=root).configure(family=mono, size=size)


def style_toggle(style: ttk.Style, name: str, t: Dict[str, str], bg: str) -> None:
    """Style a Checkbutton/Radiobutton: accent fill + white tick when selected.

    Shared by the global styles and any surface-specific variant (``bg`` is the
    surface the control sits on), so light and dark stay consistent.
    """
    style.configure(name, background=bg, foreground=t["text"], indicatorcolor=t["input_bg"],
                    indicatorbackground=t["input_bg"], bordercolor=t["border_strong"],
                    lightcolor=bg, darkcolor=bg, padding=(2, 2), focuscolor=bg)
    style.map(name,
              background=[("active", bg)],
              indicatorcolor=[("disabled", bg), ("selected", t["accent"]),
                              ("pressed", t["pressed_bg"])],
              indicatorbackground=[("disabled", bg), ("selected", t["accent"]),
                                   ("pressed", t["pressed_bg"])],
              indicatorforeground=[("selected", t["text_on_accent"])],
              bordercolor=[("selected", t["accent"]), ("focus", t["accent"])],
              foreground=[("disabled", t["text_disabled"])])
    if name.endswith("TCheckbutton"):
        style.configure(name, upperbordercolor=t["border_strong"])


_CHEVRON_CLOSED = ((3, 1), (4, 2), (5, 3), (6, 4), (5, 5), (4, 6), (3, 7))
_CHEVRON_OPEN = ((1, 3), (2, 4), (3, 5), (4, 6), (5, 5), (6, 4), (7, 3))


def _ensure_chevrons(st: _State, style: ttk.Style, root: tk.Tk) -> None:
    """Treeview disclosure arrows as small transparent images, recoloured in place."""
    if st.chevrons_ready:
        return
    for key in ("closed", "open", "blank"):
        st.chevrons[key] = tk.PhotoImage(master=root, name=f"idlenext_chev_{key}",
                                         width=12, height=12)
    style.element_create("IdleNext.indicator", "image", "idlenext_chev_closed",
                         ("user2", "idlenext_chev_blank"), ("user1", "idlenext_chev_open"),
                         width=14, sticky="")
    style.layout("Treeview.Item", [("Treeitem.padding", {"sticky": "nswe", "children": [
        ("IdleNext.indicator", {"side": "left", "sticky": ""}),
        ("Treeitem.image", {"side": "left", "sticky": ""}),
        ("Treeitem.text", {"sticky": "nswe"})]})])
    st.chevrons_ready = True


def _paint_chevrons(st: _State, t: Dict[str, str]) -> None:
    for key, pts in (("closed", _CHEVRON_CLOSED), ("open", _CHEVRON_OPEN)):
        img = st.chevrons[key]
        img.blank()
        for x, y in pts:  # 2px-thick stroke offset by (2, 2) inside the 12px box
            for dx, dy in ((2, 2), (3, 2)) if key == "closed" else ((2, 2), (2, 3)):
                img.put(t["text_muted"], to=(x + dx, y + dy))
    st.chevrons["blank"].blank()


def _ensure_sash(st: _State, style: ttk.Style, root: tk.Tk) -> None:
    if st.sash_ready:
        return
    # 5px grab area with a 1px hairline in the middle; the images are
    # recoloured in place on appearance change.
    st.sash_images["v"] = tk.PhotoImage(master=root, name="idlenext_sash_v", width=5, height=1)
    st.sash_images["h"] = tk.PhotoImage(master=root, name="idlenext_sash_h", width=1, height=5)
    style.element_create("IdleNext.vsash", "image", "idlenext_sash_v",
                         border=(2, 0, 2, 0), sticky="nswe")
    style.element_create("IdleNext.hsash", "image", "idlenext_sash_h",
                         border=(0, 2, 0, 2), sticky="nswe")
    style.layout("Vertical.Sash", [("IdleNext.vsash", {"sticky": "nswe"})])
    style.layout("Horizontal.Sash", [("IdleNext.hsash", {"sticky": "nswe"})])
    st.sash_ready = True


def _paint_sash(st: _State, t: Dict[str, str]) -> None:
    st.sash_images["v"].put(
        "{%s %s %s %s %s}" % (t["window_bg"], t["window_bg"], t["border"],
                              t["window_bg"], t["window_bg"]), to=(0, 0))
    st.sash_images["h"].put(
        " ".join("{%s}" % c for c in (t["window_bg"], t["window_bg"], t["border"],
                                      t["window_bg"], t["window_bg"])), to=(0, 0))


def apply_appearance(root: tk.Tk, mode: str = "light",
                     code_family: Optional[str] = None,
                     code_size: Optional[int] = None) -> Dict[str, str]:
    """Configure fonts, ttk styles and classic-tk defaults; emit the event."""
    mode = mode if mode in PALETTES else "light"
    st = _state(root)
    st.mode = mode
    t = st.tokens = PALETTES[mode]
    _build_fonts(root, st, code_family, code_size)
    f = st.fonts

    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")
    _configure_ttk(root, style, st, t, f)
    _configure_classic(root, t, f)
    root.configure(background=t["window_bg"])
    _retheme_existing(root, t, f)
    root.update_idletasks()  # realize the window so the virtual event is delivered
    root.event_generate(APPEARANCE_EVENT)
    return t


def _configure_ttk(root, style: ttk.Style, st: _State, t, f) -> None:
    bg, fg, bd = t["window_bg"], t["text"], t["border"]
    style.configure(".", background=bg, foreground=fg, font=f["ui"],
                    bordercolor=bd, lightcolor=bg, darkcolor=bg,
                    troughcolor=bg, focuscolor=t["accent"],
                    selectbackground=t["selection_bg"],
                    selectforeground=t["selection_fg"],
                    insertcolor=fg, fieldbackground=t["input_bg"],
                    relief="flat", borderwidth=0)
    style.map(".", foreground=[("disabled", t["text_disabled"])])

    style.configure("TFrame", background=bg)
    style.configure("Sidebar.TFrame", background=t["sidebar_bg"])
    style.configure("Editor.TFrame", background=t["editor_bg"])
    style.configure("Panel.TFrame", background=t["panel_bg"])
    style.configure("Elevated.TFrame", background=t["elevated_bg"])
    style.configure("Hairline.TFrame", background=bd)

    style.configure("TLabel", background=bg, foreground=fg, font=f["ui"])
    style.configure("Muted.TLabel", foreground=t["text_muted"], font=f["ui"])
    style.configure("Small.TLabel", foreground=t["text_muted"], font=f["ui_small"])
    style.configure("Heading.TLabel", foreground=t["text_muted"], font=f["ui_heading"])
    style.configure("PanelHeading.TLabel", background=t["panel_bg"],
                    foreground=t["text_muted"], font=f["ui_heading"])
    style.configure("SidebarHeading.TLabel", background=t["sidebar_bg"],
                    foreground=t["text_muted"], font=f["ui_heading"])
    style.configure("Title.TLabel", foreground=fg, font=f["ui_title"])
    style.configure("Hero.TLabel", foreground=fg, font=f["ui_hero"])
    # Labels that sit directly on the editor surface (welcome screen)
    for name, base in (("EditorHero", "Hero"), ("EditorMuted", "Muted"),
                       ("EditorSmall", "Small"), ("EditorHeading", "Heading")):
        style.configure(f"{name}.TLabel", background=t["editor_bg"],
                        foreground=style.lookup(f"{base}.TLabel", "foreground"),
                        font=style.lookup(f"{base}.TLabel", "font"))
    style.configure("Error.TLabel", foreground=t["error"])
    style.configure("Success.TLabel", foreground=t["success"])
    style.configure("Warning.TLabel", foreground=t["warning"])

    # Buttons
    style.configure("TButton", background=t["elevated_bg"], foreground=fg,
                    bordercolor=t["border_strong"], lightcolor=t["elevated_bg"],
                    darkcolor=t["elevated_bg"], padding=(12, 4), anchor="center",
                    relief="flat", borderwidth=1, font=f["ui"])
    style.map("TButton",
              background=[("disabled", bg), ("pressed", t["pressed_bg"]),
                          ("active", t["hover_bg"])],
              lightcolor=[("pressed", t["pressed_bg"]), ("active", t["hover_bg"])],
              darkcolor=[("pressed", t["pressed_bg"]), ("active", t["hover_bg"])],
              bordercolor=[("focus", t["accent"]), ("disabled", bd)],
              foreground=[("disabled", t["text_disabled"])])
    style.configure("Accent.TButton", background=t["accent"],
                    foreground=t["text_on_accent"], bordercolor=t["accent"],
                    lightcolor=t["accent"], darkcolor=t["accent"], font=f["ui_medium"])
    style.map("Accent.TButton",
              background=[("disabled", t["border"]), ("pressed", t["accent_pressed"]),
                          ("active", t["accent_hover"])],
              lightcolor=[("pressed", t["accent_pressed"]), ("active", t["accent_hover"])],
              darkcolor=[("pressed", t["accent_pressed"]), ("active", t["accent_hover"])],
              bordercolor=[("disabled", t["border"]), ("pressed", t["accent_pressed"]),
                           ("active", t["accent_hover"])],
              foreground=[("disabled", t["text_disabled"])])
    # Secondary: quiet bordered button for non-primary actions (welcome screen)
    style.configure("Secondary.TButton", background=t["editor_bg"], foreground=fg,
                    bordercolor=t["border_strong"], lightcolor=t["editor_bg"],
                    darkcolor=t["editor_bg"], borderwidth=1,
                    relief="raised")  # clam only draws the 1px border when not flat
    style.map("Secondary.TButton",
              background=[("pressed", t["pressed_bg"]), ("active", t["hover_bg"])],
              lightcolor=[("pressed", t["pressed_bg"]), ("active", t["hover_bg"])],
              darkcolor=[("pressed", t["pressed_bg"]), ("active", t["hover_bg"])],
              bordercolor=[("focus", t["accent"])])
    # Compact header buttons that sit on a given surface (sidebar / panel)
    for name, surface in (("SidebarGhost.TButton", t["sidebar_bg"]),
                          ("PanelGhost.TButton", t["panel_bg"])):
        style.configure(name, background=surface, foreground=t["text_muted"],
                        bordercolor=surface, lightcolor=surface, darkcolor=surface,
                        padding=(SP_2, 2), borderwidth=0, font=f["ui_small"])
        style.map(name,
                  background=[("disabled", surface), ("pressed", t["pressed_bg"]),
                              ("active", t["hover_bg"])],
                  lightcolor=[("pressed", t["pressed_bg"]), ("active", t["hover_bg"])],
                  darkcolor=[("pressed", t["pressed_bg"]), ("active", t["hover_bg"])],
                  bordercolor=[("pressed", t["pressed_bg"]), ("active", t["hover_bg"])],
                  foreground=[("disabled", t["text_disabled"]), ("active", t["text"])])
    for name in ("Toolbar.TButton", "Ghost.TButton"):
        style.configure(name, background=bg, foreground=fg, bordercolor=bg,
                        lightcolor=bg, darkcolor=bg, padding=(8, 2), borderwidth=0)
        style.map(name,
                  background=[("disabled", bg), ("pressed", t["pressed_bg"]),
                              ("active", t["hover_bg"])],
                  lightcolor=[("pressed", t["pressed_bg"]), ("active", t["hover_bg"])],
                  darkcolor=[("pressed", t["pressed_bg"]), ("active", t["hover_bg"])],
                  bordercolor=[("pressed", t["pressed_bg"]), ("active", t["hover_bg"])],
                  foreground=[("disabled", t["text_disabled"])])

    # Inputs
    field = dict(fieldbackground=t["input_bg"], background=t["input_bg"],
                 foreground=fg, insertcolor=fg, bordercolor=t["border_strong"],
                 lightcolor=t["input_bg"], darkcolor=t["input_bg"],
                 selectbackground=t["selection_bg"], selectforeground=t["selection_fg"],
                 padding=(6, 3), borderwidth=1, relief="flat")
    focus_map = dict(bordercolor=[("focus", t["accent"]), ("disabled", bd)],
                     lightcolor=[("focus", t["accent"])],
                     darkcolor=[("focus", t["accent"])],
                     fieldbackground=[("disabled", bg)],
                     foreground=[("disabled", t["text_disabled"])])
    for name in ("TEntry", "TCombobox", "TSpinbox"):
        style.configure(name, **field)
        style.map(name, **focus_map)
    style.configure("TCombobox", arrowcolor=t["text_muted"], arrowsize=12)
    style.configure("TSpinbox", arrowcolor=t["text_muted"], arrowsize=10)
    style.map("TCombobox", background=[("active", t["input_bg"])],
              selectbackground=[("!focus", t["input_bg"])],
              selectforeground=[("!focus", fg)], **focus_map)

    for name in ("TCheckbutton", "TRadiobutton"):
        style_toggle(style, name, t, bg)

    style.configure("TMenubutton", background=t["elevated_bg"], foreground=fg,
                    bordercolor=t["border_strong"], arrowcolor=t["text_muted"],
                    padding=(10, 4), relief="flat", borderwidth=1)
    style.map("TMenubutton", background=[("active", t["hover_bg"])],
              foreground=[("disabled", t["text_disabled"])])

    # Notebook: flat tabs, 2px accent line on the selected one
    style.configure("TNotebook", background=bg, bordercolor=bg, lightcolor=bg,
                    darkcolor=bg, tabmargins=(0, 0, 0, 0), borderwidth=0,
                    tabposition="nw")
    style.configure("TNotebook.Tab", background=bg, foreground=t["text_muted"],
                    padding=(12, 6), bordercolor=bg, lightcolor=bg, darkcolor=bg,
                    borderwidth=0, font=f["ui"], focuscolor=bg)
    style.map("TNotebook.Tab",
              background=[("selected", bg), ("active", t["hover_bg"])],
              foreground=[("selected", fg), ("active", fg)],
              lightcolor=[("selected", t["accent"])],
              bordercolor=[("selected", bg)],
              expand=[("selected", (0, 0, 0, 0))])

    # Treeview
    rowh = max(f["ui"].metrics("linespace") + 8, 22)
    style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
    style.configure("Treeview", background=t["sidebar_bg"], fieldbackground=t["sidebar_bg"],
                    foreground=fg, rowheight=rowh, borderwidth=0, relief="flat",
                    bordercolor=t["sidebar_bg"], lightcolor=t["sidebar_bg"],
                    darkcolor=t["sidebar_bg"], font=f["ui"], indent=16)
    style.map("Treeview",
              background=[("selected", t["selection_bg"]), ("disabled", bg)],
              foreground=[("selected", t["selection_fg"])])
    style.configure("Treeview.Heading", background=bg, foreground=t["text_muted"],
                    font=f["ui_heading"], relief="flat", borderwidth=0,
                    padding=(8, 4), bordercolor=bd, lightcolor=bg, darkcolor=bg)
    style.map("Treeview.Heading", background=[("active", t["hover_bg"])])

    # Scrollbars: slim, flat, no arrows
    for orient, sticky in (("Vertical", "ns"), ("Horizontal", "ew")):
        name = f"{orient}.Scrollbar"
        style.layout(f"{orient}.TScrollbar", [
            (f"{name}.trough", {"sticky": sticky, "children": [
                (f"{name}.thumb", {"expand": "1", "sticky": "nswe"})]})])
    style.configure("TScrollbar", troughcolor=bg, background=t["scroll_thumb"],
                    bordercolor=bg, lightcolor=t["scroll_thumb"],
                    darkcolor=t["scroll_thumb"], gripcount=0, arrowsize=SCROLLBAR_WIDTH,
                    width=SCROLLBAR_WIDTH, relief="flat", borderwidth=0)
    style.map("TScrollbar",
              background=[("pressed", t["scroll_thumb_hover"]), ("active", t["scroll_thumb_hover"])],
              lightcolor=[("pressed", t["scroll_thumb_hover"]), ("active", t["scroll_thumb_hover"])],
              darkcolor=[("pressed", t["scroll_thumb_hover"]), ("active", t["scroll_thumb_hover"])],
              bordercolor=[("!disabled", bg)])

    # Paned window + sash
    _ensure_chevrons(st, style, root)
    _paint_chevrons(st, t)
    _ensure_sash(st, style, root)
    _paint_sash(st, t)
    style.configure("TPanedwindow", background=bg)
    style.configure("Sash", sashthickness=5, gripcount=0, background=bg,
                    bordercolor=bg, lightcolor=bg, darkcolor=bg)

    style.configure("TLabelframe", background=bg, bordercolor=bd,
                    lightcolor=bg, darkcolor=bg, relief="solid", borderwidth=1)
    style.configure("TLabelframe.Label", background=bg, foreground=t["text_muted"],
                    font=f["ui_heading"])
    style.configure("TSeparator", background=bd)
    style.configure("TProgressbar", background=t["accent"], troughcolor=t["hover_bg"],
                    bordercolor=t["hover_bg"], lightcolor=t["accent"],
                    darkcolor=t["accent"], thickness=6)
    style.configure("TSizegrip", background=bg)


def _configure_classic(root: tk.Tk, t, f) -> None:
    def opt(pattern: str, value) -> None:
        root.option_add(pattern, value, 60)

    for cls in ("Text", "Listbox", "Entry", "Spinbox"):
        opt(f"*{cls}.background", t["input_bg"] if cls != "Text" else t["editor_bg"])
        opt(f"*{cls}.foreground", t["text"])
        opt(f"*{cls}.selectBackground", t["selection_bg"])
        opt(f"*{cls}.selectForeground", t["selection_fg"])
        opt(f"*{cls}.highlightThickness", 0)
        opt(f"*{cls}.borderWidth", 0)
        opt(f"*{cls}.relief", "flat")
    for cls in ("Text", "Entry", "Spinbox"):
        opt(f"*{cls}.insertBackground", t["text"])
    opt("*Text.font", f["code"])
    opt("*Listbox.font", f["ui"])
    opt("*Entry.font", f["ui"])
    for cls in ("Frame", "Toplevel", "Canvas", "Label"):
        opt(f"*{cls}.background", t["window_bg"])
        opt(f"*{cls}.highlightThickness", 0)
        opt(f"*{cls}.borderWidth", 0)
    opt("*Label.foreground", t["text"])
    opt("*Label.font", f["ui"])
    opt("*Canvas.highlightThickness", 0)
    opt("*Menu.background", t["elevated_bg"])  # menubar re-coloured in _retheme_existing
    opt("*Menu.foreground", t["text"])
    opt("*Menu.activeBackground", t["accent_subtle"])
    opt("*Menu.activeForeground", t["text"])
    opt("*Menu.disabledForeground", t["text_disabled"])
    opt("*Menu.selectColor", t["accent"])
    opt("*Menu.relief", "flat")
    opt("*Menu.borderWidth", 1)
    opt("*Menu.activeBorderWidth", 0)
    opt("*Menu.font", f["ui"])
    # ttk.Combobox popdown listbox
    opt("*TCombobox*Listbox.background", t["elevated_bg"])
    opt("*TCombobox*Listbox.foreground", t["text"])
    opt("*TCombobox*Listbox.selectBackground", t["accent_subtle"])
    opt("*TCombobox*Listbox.selectForeground", t["text"])
    opt("*TCombobox*Listbox.font", f["ui"])


def _retheme_existing(root: tk.Tk, t, f) -> None:
    """Re-colour already-created menus and toplevels (option_add only affects new widgets)."""
    stack = [root]
    while stack:
        w = stack.pop()
        try:
            stack.extend(w.winfo_children())
            cls = w.winfo_class()
            if cls == "Menu":
                is_bar = str(w) == str(root.cget("menu"))
                w.configure(background=t["window_bg"] if is_bar else t["elevated_bg"], foreground=t["text"],
                            activebackground=t["accent_subtle"],
                            activeforeground=t["text"],
                            disabledforeground=t["text_disabled"],
                            selectcolor=t["accent"], relief="flat",
                            borderwidth=1, activeborderwidth=0, font=f["ui"])
            elif cls == "Toplevel":
                w.configure(background=t["window_bg"])
        except tk.TclError:
            continue

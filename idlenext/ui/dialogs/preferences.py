"""Preferences dialog."""

import tkinter as tk
from tkinter import ttk, font as tkfont
from typing import Callable, Optional

from idlenext.core.keymap import KeyMap
from idlenext.core.settings import Settings
from idlenext.services.syntax.themes import get_theme_names
from idlenext.ui import design
from idlenext.ui.dialogs.keys_page import KeysPage
from idlenext.ui.widgets import Dialog


# (setting key, label, min, max) -- mirrors the Spinbox ranges, which do not
# stop the user from typing arbitrary text.
INT_FIELDS = (
    ("font_size", "Font Size", 8, 72),
    ("tab_width", "Tab Width", 1, 8),
    ("window_width", "Window Width", 800, 2560),
    ("window_height", "Window Height", 600, 1440),
    ("sidebar_width", "Sidebar Width", 150, 500),
    ("shell_font_size", "Shell Font Size", 8, 72),
    ("shell_height", "Shell Height", 100, 500),
    ("shell_squeeze_lines", "Squeeze Output Over", 10, 10000),
)


def parse_int_field(raw, label: str, lo: int, hi: int) -> int:
    """Parse a spinbox value, raising ValueError with a user-facing message."""
    try:
        value = int(str(raw).strip())
    except ValueError:
        raise ValueError(f"{label} must be a whole number (got {str(raw)!r}).") from None
    if not lo <= value <= hi:
        raise ValueError(f"{label} must be between {lo} and {hi}.")
    return value


class PreferencesDialog(Dialog):
    """Preferences dialog: a General page (Appearance, Editor, Shell) and a Keys page."""

    def __init__(self, parent, settings: Settings,
                 on_apply: Optional[Callable[[], None]] = None):
        """Initialize the dialog.

        Args:
            parent: Parent window
            settings: Settings instance
            on_apply: Callback when settings are applied (also used to preview a theme)
        """
        super().__init__(parent, "Preferences")
        self.settings = settings
        self._on_apply = on_apply
        self._original_theme = settings.get("theme")
        self._row = 0
        self._field_widgets: dict = {}
        self.notebook = ttk.Notebook(self.body)
        self.notebook.pack(side="top", fill="both", expand=True)
        self._page = ttk.Frame(self.notebook, style="Dialog.TFrame", padding=design.SP_3)
        self.notebook.add(self._page, text="General")

        self._create_widgets()
        self._staged_keys = KeyMap(overrides=settings.keymap.overrides)
        self.keys_page = KeysPage(self.notebook, self._staged_keys)
        self.notebook.add(self.keys_page, text="Keys")
        self.add_buttons(("OK", self._ok),
                         [("Apply", self._apply), ("Cancel", self._cancel_dialog)],
                         cancel=self._cancel_dialog,
                         left=[("Reset to defaults", self._reset)])
        self.protocol("WM_DELETE_WINDOW", self._cancel_dialog)
        self.present(self.theme_combo)

    # -- layout helpers ---------------------------------------------------
    def _section(self, title: str) -> None:
        top = design.SP_4 if self._row else 0
        ttk.Label(self._page, text=title, style="DialogHeading.TLabel").grid(
            row=self._row, column=0, columnspan=2, sticky="w", pady=(top, design.SP_1))
        self._row += 1
        ttk.Separator(self._page, style="Dialog.TSeparator").grid(
            row=self._row, column=0, columnspan=2, sticky="ew", pady=(0, design.SP_2))
        self._row += 1

    def _field(self, label: str, widget: tk.Misc, key: Optional[str] = None) -> None:
        if label:
            ttk.Label(self._page, text=label, style="Dialog.TLabel").grid(
                row=self._row, column=0, sticky="w", padx=(0, design.SP_4), pady=3)
        widget.grid(row=self._row, column=1, sticky="w", pady=3)
        if key:
            self._field_widgets[key] = widget
        self._row += 1

    def _spin(self, var: tk.StringVar, lo: int, hi: int, key: str, width: int = 7) -> ttk.Spinbox:
        sp = ttk.Spinbox(self._page, from_=lo, to=hi, width=width, textvariable=var)
        self._field_widgets[key] = sp
        var.trace_add("write", lambda *a, k=key: self._clear_invalid(k))
        return sp

    def _check(self, text: str, var: tk.BooleanVar) -> ttk.Checkbutton:
        return ttk.Checkbutton(self._page, text=text, variable=var, style="Dialog.TCheckbutton")

    def _create_widgets(self) -> None:
        """Create dialog widgets."""
        s = self.settings
        families = sorted(tkfont.families(self))
        self._page.columnconfigure(1, weight=1)

        self._section("Appearance")
        self.theme_var = tk.StringVar(master=self, value=s.get("theme"))
        self.theme_combo = ttk.Combobox(self._page, textvariable=self.theme_var, width=22,
                                        state="readonly", values=get_theme_names())
        self.theme_combo.bind("<<ComboboxSelected>>", lambda e: self._preview_theme())
        self._field("Theme", self.theme_combo)
        self.width_var = tk.StringVar(master=self, value=s.get("window_width"))
        self.height_var = tk.StringVar(master=self, value=s.get("window_height"))
        size = ttk.Frame(self._page, style="Dialog.TFrame")
        self._width_spin = ttk.Spinbox(size, from_=800, to=2560, width=6, textvariable=self.width_var)
        self._height_spin = ttk.Spinbox(size, from_=600, to=1440, width=6,
                                        textvariable=self.height_var)
        self._width_spin.pack(side="left")
        ttk.Label(size, text="×", style="DialogMuted.TLabel").pack(side="left", padx=design.SP_2)
        self._height_spin.pack(side="left")
        self._field_widgets["window_width"] = self._width_spin
        self._field_widgets["window_height"] = self._height_spin
        for key, var in (("window_width", self.width_var), ("window_height", self.height_var)):
            var.trace_add("write", lambda *a, k=key: self._clear_invalid(k))
        self._field("Window size", size)
        self.sidebar_var = tk.StringVar(master=self, value=s.get("sidebar_width"))
        self._field("Sidebar width", self._spin(self.sidebar_var, 150, 500, "sidebar_width"))

        self._section("Editor")
        self.font_var = tk.StringVar(master=self, value=s.get("font_family"))
        font_combo = ttk.Combobox(self._page, textvariable=self.font_var, width=22, values=families)
        self.font_var.trace_add("write", lambda *a: self._clear_invalid("font_family"))
        self._field("Font", font_combo, "font_family")
        self.fontsize_var = tk.StringVar(master=self, value=s.get("font_size"))
        self._field("Font size", self._spin(self.fontsize_var, 8, 72, "font_size"))
        self.tabwidth_var = tk.StringVar(master=self, value=s.get("tab_width"))
        self._field("Tab width", self._spin(self.tabwidth_var, 1, 8, "tab_width"))
        self.usetabs_var = tk.BooleanVar(master=self, value=s.get("use_tabs"))
        self.linenums_var = tk.BooleanVar(master=self, value=s.get("show_line_numbers"))
        self.highlight_var = tk.BooleanVar(master=self, value=s.get("highlight_current_line"))
        self.autoindent_var = tk.BooleanVar(master=self, value=s.get("auto_indent"))
        self.autocomplete_var = tk.BooleanVar(master=self, value=s.get("auto_complete"))
        self.typing_var = tk.BooleanVar(master=self, value=s.get("complete_while_typing"))
        self.diagnostics_var = tk.BooleanVar(master=self, value=s.get("live_diagnostics"))
        for text, var in (("Use tabs instead of spaces", self.usetabs_var),
                          ("Show line numbers", self.linenums_var),
                          ("Highlight current line", self.highlight_var),
                          ("Auto-indent", self.autoindent_var),
                          ("Enable code completion", self.autocomplete_var),
                          ("Suggest names after typing 3 letters", self.typing_var),
                          ("Check code for errors as you type", self.diagnostics_var)):
            self._field("", self._check(text, var))

        self._section("Shell and run")
        self.shellfont_var = tk.StringVar(master=self, value=s.get("shell_font_family"))
        shell_combo = ttk.Combobox(self._page, textvariable=self.shellfont_var, width=22,
                                   values=families)
        self.shellfont_var.trace_add("write", lambda *a: self._clear_invalid("shell_font_family"))
        self._field("Font", shell_combo, "shell_font_family")
        self.shellfontsize_var = tk.StringVar(master=self, value=s.get("shell_font_size"))
        self._field("Font size", self._spin(self.shellfontsize_var, 8, 72, "shell_font_size"))
        self.shellheight_var = tk.StringVar(master=self, value=s.get("shell_height"))
        self._field("Panel height", self._spin(self.shellheight_var, 100, 500, "shell_height"))
        self.squeeze_var = tk.StringVar(master=self, value=s.get("shell_squeeze_lines"))
        self._field("Squeeze output over (lines)",
                    self._spin(self.squeeze_var, 10, 10000, "shell_squeeze_lines"))

        self.error_var = tk.StringVar(master=self)
        self.error_label = ttk.Label(self.body, textvariable=self.error_var,
                                     style="DialogError.TLabel", wraplength=360, justify="left")
        self.error_label.pack(side="top", anchor="w", pady=(design.SP_3, 0))

    # -- validation (inline) ------------------------------------------------
    def _mark_invalid(self, key: str, message: str) -> None:
        self.error_var.set(message)
        self.notebook.select(self._page)
        w = self._field_widgets.get(key)
        if w is not None:
            kind = w.winfo_class()  # TEntry / TSpinbox / TCombobox
            w.configure(style=f"Invalid.{kind}")
            w.focus_set()

    def _clear_invalid(self, key: str) -> None:
        w = self._field_widgets.get(key)
        if w is not None and str(w.cget("style")).startswith("Invalid."):
            w.configure(style="")
            self.error_var.set("")

    # -- theme preview --------------------------------------------------------
    def _preview_theme(self) -> None:
        """Re-theme the whole app live; reverted if the dialog is cancelled."""
        self.settings.set("theme", self.theme_var.get(), save=False)
        if self._on_apply:
            self._on_apply()

    def _cancel_dialog(self) -> None:
        if self.settings.get("theme") != self._original_theme:
            self.settings.set("theme", self._original_theme, save=False)
            if self._on_apply:
                self._on_apply()
        self.destroy()

    def _collect_ints(self) -> dict:
        """Validate all numeric fields; raises ValueError naming the first bad one."""
        raw = {
            "font_size": self.fontsize_var, "tab_width": self.tabwidth_var,
            "window_width": self.width_var, "window_height": self.height_var,
            "sidebar_width": self.sidebar_var, "shell_font_size": self.shellfontsize_var,
            "shell_height": self.shellheight_var,
            "shell_squeeze_lines": self.squeeze_var,
        }
        out = {}
        for key, label, lo, hi in INT_FIELDS:
            try:
                out[key] = parse_int_field(raw[key].get(), label, lo, hi)
            except ValueError as e:
                e.key = key  # lets the dialog flag the offending field inline
                raise
        return out

    def _apply(self) -> bool:
        """Validate and apply settings. Returns False (and changes nothing) on bad input."""
        self.error_var.set("")
        try:
            ints = self._collect_ints()
        except ValueError as e:
            self._mark_invalid(getattr(e, "key", None), str(e))
            return False
        for key, var in (("font_family", self.font_var),
                         ("shell_font_family", self.shellfont_var)):
            if not var.get().strip():
                self._mark_invalid(key, "Font family must not be empty.")
                return False

        # Editor settings
        self.settings.set("font_family", self.font_var.get(), save=False)
        self.settings.set("font_size", ints["font_size"], save=False)
        self.settings.set("tab_width", ints["tab_width"], save=False)
        self.settings.set("use_tabs", self.usetabs_var.get(), save=False)
        self.settings.set("show_line_numbers", self.linenums_var.get(), save=False)
        self.settings.set("highlight_current_line", self.highlight_var.get(), save=False)
        self.settings.set("auto_indent", self.autoindent_var.get(), save=False)
        self.settings.set("auto_complete", self.autocomplete_var.get(), save=False)
        self.settings.set("complete_while_typing", self.typing_var.get(), save=False)
        self.settings.set("live_diagnostics", self.diagnostics_var.get(), save=False)

        # Appearance settings
        self.settings.set("theme", self.theme_var.get(), save=False)
        self.settings.set("window_width", ints["window_width"], save=False)
        self.settings.set("window_height", ints["window_height"], save=False)
        self.settings.set("sidebar_width", ints["sidebar_width"], save=False)

        # Shell settings
        self.settings.set("shell_font_family", self.shellfont_var.get(), save=False)
        self.settings.set("shell_font_size", ints["shell_font_size"], save=False)
        self.settings.set("shell_height", ints["shell_height"], save=False)
        self.settings.set("shell_squeeze_lines", ints["shell_squeeze_lines"], save=False)

        self.settings.keymap.replace(self._staged_keys.overrides)

        # Save all at once
        try:
            self.settings.save()
        except OSError as e:
            self.error_var.set(f"Could not save settings: {e}")
            return False

        if self._on_apply:
            self._on_apply()
        return True

    def _ok(self) -> None:
        """Apply and close (stays open if validation fails)."""
        if self._apply():
            self.destroy()

    def _reset(self) -> None:
        """Reset to default settings."""
        self.settings.reset()
        self._original_theme = self.settings.get("theme")
        self.error_var.set("")

        # Update UI
        self.font_var.set(self.settings.get("font_family"))
        self.fontsize_var.set(self.settings.get("font_size"))
        self.tabwidth_var.set(self.settings.get("tab_width"))
        self.usetabs_var.set(self.settings.get("use_tabs"))
        self.linenums_var.set(self.settings.get("show_line_numbers"))
        self.highlight_var.set(self.settings.get("highlight_current_line"))
        self.autoindent_var.set(self.settings.get("auto_indent"))
        self.autocomplete_var.set(self.settings.get("auto_complete"))
        self.typing_var.set(self.settings.get("complete_while_typing"))
        self.diagnostics_var.set(self.settings.get("live_diagnostics"))
        self.theme_var.set(self.settings.get("theme"))
        self.width_var.set(self.settings.get("window_width"))
        self.height_var.set(self.settings.get("window_height"))
        self.sidebar_var.set(self.settings.get("sidebar_width"))
        self.shellfont_var.set(self.settings.get("shell_font_family"))
        self.shellfontsize_var.set(self.settings.get("shell_font_size"))
        self.shellheight_var.set(self.settings.get("shell_height"))
        self.squeeze_var.set(self.settings.get("shell_squeeze_lines"))
        self.keys_page.show_staged(self.settings.keymap.overrides)

        if self._on_apply:
            self._on_apply()

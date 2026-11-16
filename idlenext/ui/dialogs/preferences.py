"""Preferences dialog."""

import tkinter as tk
from tkinter import messagebox, ttk, font as tkfont
from typing import Callable, Optional

from idlenext.core.settings import Settings
from idlenext.services.syntax.themes import get_theme_names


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


class PreferencesDialog(tk.Toplevel):
    """Preferences/Settings dialog window."""

    def __init__(self, parent, settings: Settings,
                 on_apply: Optional[Callable[[], None]] = None):
        """Initialize the dialog.

        Args:
            parent: Parent window
            settings: Settings instance
            on_apply: Callback when settings are applied
        """
        super().__init__(parent)

        self.title("Preferences")
        self.transient(parent)
        self.resizable(False, False)

        self.settings = settings
        self._on_apply = on_apply

        self._create_widgets()

        # Center on parent
        self.update_idletasks()
        x = parent.winfo_x() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_y() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{x}+{y}")

        # Bind escape to close
        self.bind("<Escape>", lambda e: self.destroy())

    def _create_widgets(self) -> None:
        """Create dialog widgets."""
        # Notebook for categories
        notebook = ttk.Notebook(self)
        notebook.pack(fill="both", expand=True, padx=10, pady=10)

        # Editor tab
        editor_frame = ttk.Frame(notebook, padding=10)
        notebook.add(editor_frame, text="Editor")
        self._create_editor_settings(editor_frame)

        # Appearance tab
        appearance_frame = ttk.Frame(notebook, padding=10)
        notebook.add(appearance_frame, text="Appearance")
        self._create_appearance_settings(appearance_frame)

        # Shell tab
        shell_frame = ttk.Frame(notebook, padding=10)
        notebook.add(shell_frame, text="Shell")
        self._create_shell_settings(shell_frame)

        # Buttons
        buttons_frame = ttk.Frame(self)
        buttons_frame.pack(fill="x", padx=10, pady=10)

        ttk.Button(buttons_frame, text="Apply",
                   command=self._apply).pack(side="right", padx=5)
        ttk.Button(buttons_frame, text="Cancel",
                   command=self.destroy).pack(side="right", padx=5)
        ttk.Button(buttons_frame, text="OK",
                   command=self._ok).pack(side="right", padx=5)
        ttk.Button(buttons_frame, text="Reset to Defaults",
                   command=self._reset).pack(side="left", padx=5)

    def _create_editor_settings(self, parent: ttk.Frame) -> None:
        """Create editor settings widgets."""
        row = 0

        # Font family
        ttk.Label(parent, text="Font:").grid(row=row, column=0, sticky="e", padx=5, pady=5)
        self.font_var = tk.StringVar(value=self.settings.get("font_family"))
        font_combo = ttk.Combobox(parent, textvariable=self.font_var, width=20)
        font_combo['values'] = sorted(tkfont.families())
        font_combo.grid(row=row, column=1, sticky="w", padx=5, pady=5)
        row += 1

        # Font size
        ttk.Label(parent, text="Font Size:").grid(row=row, column=0, sticky="e", padx=5, pady=5)
        self.fontsize_var = tk.StringVar(value=self.settings.get("font_size"))
        fontsize_spin = ttk.Spinbox(parent, from_=8, to=72, width=5,
                                     textvariable=self.fontsize_var)
        fontsize_spin.grid(row=row, column=1, sticky="w", padx=5, pady=5)
        row += 1

        # Tab width
        ttk.Label(parent, text="Tab Width:").grid(row=row, column=0, sticky="e", padx=5, pady=5)
        self.tabwidth_var = tk.StringVar(value=self.settings.get("tab_width"))
        tabwidth_spin = ttk.Spinbox(parent, from_=1, to=8, width=5,
                                     textvariable=self.tabwidth_var)
        tabwidth_spin.grid(row=row, column=1, sticky="w", padx=5, pady=5)
        row += 1

        # Use tabs
        self.usetabs_var = tk.BooleanVar(value=self.settings.get("use_tabs"))
        ttk.Checkbutton(parent, text="Use tabs instead of spaces",
                        variable=self.usetabs_var).grid(row=row, column=1, sticky="w", padx=5, pady=5)
        row += 1

        # Show line numbers
        self.linenums_var = tk.BooleanVar(value=self.settings.get("show_line_numbers"))
        ttk.Checkbutton(parent, text="Show line numbers",
                        variable=self.linenums_var).grid(row=row, column=1, sticky="w", padx=5, pady=5)
        row += 1

        # Highlight current line
        self.highlight_var = tk.BooleanVar(value=self.settings.get("highlight_current_line"))
        ttk.Checkbutton(parent, text="Highlight current line",
                        variable=self.highlight_var).grid(row=row, column=1, sticky="w", padx=5, pady=5)
        row += 1

        # Auto-indent
        self.autoindent_var = tk.BooleanVar(value=self.settings.get("auto_indent"))
        ttk.Checkbutton(parent, text="Auto-indent",
                        variable=self.autoindent_var).grid(row=row, column=1, sticky="w", padx=5, pady=5)
        row += 1

        # Auto-complete
        self.autocomplete_var = tk.BooleanVar(value=self.settings.get("auto_complete"))
        ttk.Checkbutton(parent, text="Enable code completion",
                        variable=self.autocomplete_var).grid(row=row, column=1, sticky="w", padx=5, pady=5)

    def _create_appearance_settings(self, parent: ttk.Frame) -> None:
        """Create appearance settings widgets."""
        row = 0

        # Theme
        ttk.Label(parent, text="Theme:").grid(row=row, column=0, sticky="e", padx=5, pady=5)
        self.theme_var = tk.StringVar(value=self.settings.get("theme"))
        theme_combo = ttk.Combobox(parent, textvariable=self.theme_var, width=20,
                                    state="readonly")
        theme_combo['values'] = get_theme_names()
        theme_combo.grid(row=row, column=1, sticky="w", padx=5, pady=5)
        row += 1

        # Window size
        ttk.Label(parent, text="Default Window Size:").grid(row=row, column=0, sticky="e", padx=5, pady=5)
        size_frame = ttk.Frame(parent)
        size_frame.grid(row=row, column=1, sticky="w", padx=5, pady=5)

        self.width_var = tk.StringVar(value=self.settings.get("window_width"))
        ttk.Spinbox(size_frame, from_=800, to=2560, width=6,
                    textvariable=self.width_var).pack(side="left")
        ttk.Label(size_frame, text=" x ").pack(side="left")
        self.height_var = tk.StringVar(value=self.settings.get("window_height"))
        ttk.Spinbox(size_frame, from_=600, to=1440, width=6,
                    textvariable=self.height_var).pack(side="left")
        row += 1

        # Sidebar width
        ttk.Label(parent, text="Sidebar Width:").grid(row=row, column=0, sticky="e", padx=5, pady=5)
        self.sidebar_var = tk.StringVar(value=self.settings.get("sidebar_width"))
        ttk.Spinbox(parent, from_=150, to=500, width=6,
                    textvariable=self.sidebar_var).grid(row=row, column=1, sticky="w", padx=5, pady=5)

    def _create_shell_settings(self, parent: ttk.Frame) -> None:
        """Create shell settings widgets."""
        row = 0

        # Shell font family
        ttk.Label(parent, text="Shell Font:").grid(row=row, column=0, sticky="e", padx=5, pady=5)
        self.shellfont_var = tk.StringVar(value=self.settings.get("shell_font_family"))
        font_combo = ttk.Combobox(parent, textvariable=self.shellfont_var, width=20)
        font_combo['values'] = sorted(tkfont.families())
        font_combo.grid(row=row, column=1, sticky="w", padx=5, pady=5)
        row += 1

        # Shell font size
        ttk.Label(parent, text="Shell Font Size:").grid(row=row, column=0, sticky="e", padx=5, pady=5)
        self.shellfontsize_var = tk.StringVar(value=self.settings.get("shell_font_size"))
        ttk.Spinbox(parent, from_=8, to=72, width=5,
                    textvariable=self.shellfontsize_var).grid(row=row, column=1, sticky="w", padx=5, pady=5)
        row += 1

        # Shell height
        ttk.Label(parent, text="Shell Height:").grid(row=row, column=0, sticky="e", padx=5, pady=5)
        self.shellheight_var = tk.StringVar(value=self.settings.get("shell_height"))
        ttk.Spinbox(parent, from_=100, to=500, width=6,
                    textvariable=self.shellheight_var).grid(row=row, column=1, sticky="w", padx=5, pady=5)

    def _collect_ints(self) -> dict:
        """Validate all numeric fields; raises ValueError naming the first bad one."""
        raw = {
            "font_size": self.fontsize_var, "tab_width": self.tabwidth_var,
            "window_width": self.width_var, "window_height": self.height_var,
            "sidebar_width": self.sidebar_var, "shell_font_size": self.shellfontsize_var,
            "shell_height": self.shellheight_var,
        }
        return {key: parse_int_field(raw[key].get(), label, lo, hi)
                for key, label, lo, hi in INT_FIELDS}

    def _apply(self) -> bool:
        """Validate and apply settings. Returns False (and changes nothing) on bad input."""
        try:
            ints = self._collect_ints()
        except ValueError as e:
            messagebox.showerror("Invalid setting", str(e), parent=self)
            return False
        if not self.font_var.get().strip() or not self.shellfont_var.get().strip():
            messagebox.showerror("Invalid setting", "Font family must not be empty.", parent=self)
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

        # Appearance settings
        self.settings.set("theme", self.theme_var.get(), save=False)
        self.settings.set("window_width", ints["window_width"], save=False)
        self.settings.set("window_height", ints["window_height"], save=False)
        self.settings.set("sidebar_width", ints["sidebar_width"], save=False)

        # Shell settings
        self.settings.set("shell_font_family", self.shellfont_var.get(), save=False)
        self.settings.set("shell_font_size", ints["shell_font_size"], save=False)
        self.settings.set("shell_height", ints["shell_height"], save=False)

        # Save all at once
        try:
            self.settings.save()
        except OSError as e:
            messagebox.showerror("Could not save settings", str(e), parent=self)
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

        # Update UI
        self.font_var.set(self.settings.get("font_family"))
        self.fontsize_var.set(self.settings.get("font_size"))
        self.tabwidth_var.set(self.settings.get("tab_width"))
        self.usetabs_var.set(self.settings.get("use_tabs"))
        self.linenums_var.set(self.settings.get("show_line_numbers"))
        self.highlight_var.set(self.settings.get("highlight_current_line"))
        self.autoindent_var.set(self.settings.get("auto_indent"))
        self.autocomplete_var.set(self.settings.get("auto_complete"))
        self.theme_var.set(self.settings.get("theme"))
        self.width_var.set(self.settings.get("window_width"))
        self.height_var.set(self.settings.get("window_height"))
        self.sidebar_var.set(self.settings.get("sidebar_width"))
        self.shellfont_var.set(self.settings.get("shell_font_family"))
        self.shellfontsize_var.set(self.settings.get("shell_font_size"))
        self.shellheight_var.set(self.settings.get("shell_height"))

        if self._on_apply:
            self._on_apply()

"""Shared small widgets and dialog chrome, themed through the design system."""

from __future__ import annotations

import tkinter as tk
import weakref
from tkinter import ttk
from typing import Callable, Optional, Tuple, Union

from idlenext.ui import design

TOOLTIP_DELAY_MS = 500

# ---------------------------------------------------------------------------
# Theme registry: classic-tk widgets register once and get ``_apply_colors()``
# called whenever the design system re-themes the root.
# ---------------------------------------------------------------------------


def register_themed(widget: tk.Misc) -> None:
    """Call ``widget._apply_colors()`` on every appearance change (weakly held)."""
    root = widget._root()
    reg = getattr(root, "_idlenext_themed", None)
    if reg is None:
        reg = root._idlenext_themed = weakref.WeakSet()

        def on_change(_event=None, reg=reg) -> None:
            ensure_styles(root)
            for w in list(reg):
                try:
                    w._apply_colors()
                except tk.TclError:
                    pass
        root.bind(design.APPEARANCE_EVENT, on_change, "+")
    reg.add(widget)


def ensure_styles(widget: tk.Misc) -> None:
    """(Re)define the ``Dialog*`` ttk styles: the dialog surface is ``elevated_bg``."""
    t = design.current(widget)
    f = lambda n: design.font(widget, n)  # noqa: E731
    style = ttk.Style(widget)
    bg, fg = t["elevated_bg"], t["text"]
    style.configure("Dialog.TFrame", background=bg)
    style.configure("Dialog.TLabel", background=bg, foreground=fg, font=f("ui"))
    style.configure("DialogMuted.TLabel", background=bg, foreground=t["text_muted"], font=f("ui"))
    style.configure("DialogSmall.TLabel", background=bg, foreground=t["text_muted"],
                    font=f("ui_small"))
    style.configure("DialogHeading.TLabel", background=bg, foreground=t["text_muted"],
                    font=f("ui_heading"))
    style.configure("DialogTitle.TLabel", background=bg, foreground=fg, font=f("ui_title"))
    style.configure("DialogError.TLabel", background=bg, foreground=t["error"], font=f("ui"))
    style.configure("DialogSuccess.TLabel", background=bg, foreground=t["success"], font=f("ui"))
    style.configure("DialogCode.TLabel", background=bg, foreground=fg, font=f("code_small"))
    style.configure("Dialog.TSeparator", background=t["border"])
    for name in ("Dialog.TCheckbutton", "Dialog.TRadiobutton"):
        style.configure(name, background=bg, foreground=fg, indicatorcolor=t["input_bg"],
                        indicatorbackground=t["input_bg"], bordercolor=t["border_strong"],
                        lightcolor=bg, darkcolor=bg, padding=(2, 2), focuscolor=bg)
        style.map(name, background=[("active", bg)],
                  indicatorcolor=[("disabled", bg), ("selected", t["accent"]),
                                  ("pressed", t["pressed_bg"])],
                  indicatorbackground=[("disabled", bg), ("selected", t["accent"]),
                                       ("pressed", t["pressed_bg"])],
                  indicatorforeground=[("selected", t["text_on_accent"])],
                  bordercolor=[("selected", t["accent"]), ("focus", t["accent"])],
                  foreground=[("disabled", t["text_disabled"])])
    style.configure("DialogGhost.TButton", background=bg, foreground=fg, bordercolor=bg,
                    lightcolor=bg, darkcolor=bg, padding=(8, 2), borderwidth=0)
    style.map("DialogGhost.TButton",
              background=[("pressed", t["pressed_bg"]), ("active", t["hover_bg"])],
              lightcolor=[("pressed", t["pressed_bg"]), ("active", t["hover_bg"])],
              darkcolor=[("pressed", t["pressed_bg"]), ("active", t["hover_bg"])],
              bordercolor=[("pressed", t["pressed_bg"]), ("active", t["hover_bg"])],
              foreground=[("disabled", t["text_disabled"])])
    # Small on/off toggle ("Aa", "ab", ".*"): flat, accent_subtle when on
    style.configure("Toggle.Toolbutton", background=bg, foreground=t["text_muted"],
                    bordercolor=bg, lightcolor=bg, darkcolor=bg, padding=(6, 2),
                    relief="flat", borderwidth=1, font=f("ui"), anchor="center", focuscolor=bg)
    style.map("Toggle.Toolbutton",
              background=[("selected", t["accent_subtle"]), ("pressed", t["pressed_bg"]),
                          ("active", t["hover_bg"])],
              lightcolor=[("selected", t["accent_subtle"]), ("active", t["hover_bg"])],
              darkcolor=[("selected", t["accent_subtle"]), ("active", t["hover_bg"])],
              bordercolor=[("selected", t["accent"]), ("focus", t["border_strong"])],
              foreground=[("selected", t["accent_text"]), ("active", fg)])
    style.configure("Dialog.Treeview", background=t["input_bg"], fieldbackground=t["input_bg"],
                    foreground=fg, font=f("code_small"), borderwidth=0,
                    rowheight=max(f("code_small").metrics("linespace") + 8, 22))
    style.map("Dialog.Treeview", background=[("selected", t["selection_bg"])],
              foreground=[("selected", t["selection_fg"])])
    # Inline-validation state for inputs
    for base in ("TEntry", "TSpinbox", "TCombobox"):
        name = f"Invalid.{base}"
        style.configure(name, bordercolor=t["error"], lightcolor=t["error"],
                        darkcolor=t["error"])
        style.map(name, bordercolor=[("focus", t["error"])], lightcolor=[("focus", t["error"])],
                  darkcolor=[("focus", t["error"])])
    # Borderless big entry for the command palette
    style.configure("Palette.TEntry", fieldbackground=bg, background=bg, foreground=fg,
                    insertcolor=fg, bordercolor=bg, lightcolor=bg, darkcolor=bg,
                    padding=(0, 4), borderwidth=0)
    style.map("Palette.TEntry", bordercolor=[("focus", bg)], lightcolor=[("focus", bg)],
              darkcolor=[("focus", bg)])


# ---------------------------------------------------------------------------
# Tooltip
# ---------------------------------------------------------------------------


class Tooltip:
    """Hover tooltip: appears after ``delay`` ms, hides on leave/click/destroy."""

    def __init__(self, widget: tk.Misc, text: Union[str, Callable[[], str]],
                 delay: int = TOOLTIP_DELAY_MS) -> None:
        self.widget = widget
        self.text = text
        self.delay = delay
        self._after: Optional[str] = None
        self._tip: Optional[tk.Toplevel] = None
        widget.bind("<Enter>", self._schedule, "+")
        widget.bind("<Leave>", self.hide, "+")
        widget.bind("<ButtonPress>", self.hide, "+")
        widget.bind("<Destroy>", self.hide, "+")

    def is_visible(self) -> bool:
        return self._tip is not None

    def _schedule(self, _event=None) -> None:
        self._cancel()
        try:
            self._after = self.widget.after(self.delay, self.show)
        except tk.TclError:
            self._after = None

    def _cancel(self) -> None:
        if self._after is not None:
            try:
                self.widget.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None

    def show(self) -> None:
        self._after = None
        if self._tip is not None:
            return
        try:
            text = self.text() if callable(self.text) else self.text
            if not text or not self.widget.winfo_exists():
                return
            t = design.current(self.widget)
            tip = tk.Toplevel(self.widget)
            tip.withdraw()
            tip.overrideredirect(True)
            try:
                tip.wm_attributes("-topmost", True)
            except tk.TclError:
                pass
            tip.configure(background=t["border"])  # 1px hairline frame
            tk.Label(tip, text=text, justify="left", background=t["elevated_bg"],
                     foreground=t["text"], font=design.font(self.widget, "ui_small"),
                     padx=design.SP_2, pady=design.SP_1, borderwidth=0).pack(padx=1, pady=1)
            tip.update_idletasks()
            x = self.widget.winfo_rootx() + 8
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
            sw, sh = tip.winfo_screenwidth(), tip.winfo_screenheight()
            x = max(0, min(x, sw - tip.winfo_reqwidth()))
            if y + tip.winfo_reqheight() > sh:
                y = self.widget.winfo_rooty() - tip.winfo_reqheight() - 6
            tip.geometry(f"+{x}+{max(0, y)}")
            tip.deiconify()
            self._tip = tip
        except tk.TclError:
            self._tip = None

    def hide(self, _event=None) -> None:
        self._cancel()
        tip, self._tip = self._tip, None
        if tip is not None:
            try:
                tip.destroy()
            except tk.TclError:
                pass


# ---------------------------------------------------------------------------
# Placeholder entry, toggle button
# ---------------------------------------------------------------------------


class PlaceholderEntry(ttk.Entry):
    """ttk.Entry that shows muted placeholder text while empty (never enters the value)."""

    def __init__(self, master, placeholder: str = "", textvariable: Optional[tk.StringVar] = None,
                 **kw) -> None:
        self._var = textvariable if textvariable is not None else tk.StringVar(master=master)
        super().__init__(master, textvariable=self._var, **kw)
        self.placeholder = placeholder
        self._hint = tk.Label(self, text=placeholder, anchor="w", cursor="xterm", borderwidth=0)
        self._hint.bind("<Button-1>", lambda e: self.focus_set())
        self._trace = self._var.trace_add("write", lambda *a: self._sync())
        register_themed(self)
        self._apply_colors()
        self._sync()

    def _apply_colors(self) -> None:
        t = design.current(self)
        self._hint.configure(background=t["input_bg"], foreground=t["text_muted"],
                             font=self.cget("font") or design.font(self, "ui"))

    def _sync(self) -> None:
        try:
            if self._var.get():
                self._hint.place_forget()
            else:
                self._hint.place(x=8, rely=0.5, anchor="w")
        except tk.TclError:
            pass

    def set_placeholder(self, text: str) -> None:
        self.placeholder = text
        self._hint.configure(text=text)


def toggle_button(master, text: str, variable: tk.BooleanVar, tooltip: str = "",
                  command: Optional[Callable[[], None]] = None) -> ttk.Checkbutton:
    """Small flat on/off button bound to a BooleanVar, with an optional tooltip."""
    btn = ttk.Checkbutton(master, text=text, variable=variable, style="Toggle.Toolbutton",
                          command=command, cursor="hand2")
    if tooltip:
        Tooltip(btn, tooltip)
    return btn


# ---------------------------------------------------------------------------
# Dialog chrome
# ---------------------------------------------------------------------------


class Dialog(tk.Toplevel):
    """Themed, transient, centred dialog with Enter = primary and Esc = cancel.

    Subclasses build into ``self.body`` (grid/pack), call ``add_buttons`` and
    finally ``present(first_focus)``.
    """

    def __init__(self, parent, title: str, resizable: bool = False) -> None:
        super().__init__(parent)
        self.withdraw()
        self.title(title)
        try:
            self.transient(parent.winfo_toplevel())
        except tk.TclError:
            pass
        self.resizable(resizable, resizable)
        self._parent = parent
        self._primary: Optional[Callable[[], None]] = None
        self._cancel: Callable[[], None] = self.destroy
        ensure_styles(self)
        register_themed(self)
        self._apply_colors()
        self._chrome = ttk.Frame(self, style="Dialog.TFrame", padding=design.SP_4)
        self._chrome.pack(fill="both", expand=True)
        self.body = ttk.Frame(self._chrome, style="Dialog.TFrame")  # free for grid/pack
        self.body.pack(side="top", fill="both", expand=True)
        self.bind("<Escape>", self._on_escape)
        self.bind("<Return>", self._on_return)
        self.bind("<KP_Enter>", self._on_return)

    def _apply_colors(self) -> None:
        self.configure(background=design.current(self)["elevated_bg"])

    def title_label(self, text: str, parent=None) -> ttk.Label:
        lbl = ttk.Label(parent or self.body, text=text, style="DialogTitle.TLabel")
        return lbl

    def add_buttons(self, primary: Optional[Tuple[str, Callable[[], None]]],
                    secondary=(), cancel: Optional[Callable[[], None]] = None,
                    left=()) -> ttk.Frame:
        """Bottom button bar: ``primary`` Accent at far right, ``secondary`` to its left."""
        bar = ttk.Frame(self._chrome, style="Dialog.TFrame")
        bar.pack(side="bottom", fill="x", pady=(design.SP_4, 0), before=self.body)
        self.button_bar = bar
        self.buttons = {}
        for text, cmd in left:
            b = ttk.Button(bar, text=text, command=cmd, style="DialogGhost.TButton")
            b.pack(side="left")
            self.buttons[text] = b
        if primary:
            text, cmd = primary
            self._primary = cmd
            b = ttk.Button(bar, text=text, command=cmd, style="Accent.TButton")
            b.pack(side="right")
            self.buttons[text] = b
            self.primary_button = b
        for text, cmd in secondary:
            b = ttk.Button(bar, text=text, command=cmd)
            b.pack(side="right", padx=(0, design.SP_2))
            self.buttons[text] = b
        if cancel is not None:
            self._cancel = cancel
        return bar

    def present(self, focus: Optional[tk.Misc] = None) -> None:
        """Centre over the parent, show, and focus the first field."""
        self.update_idletasks()
        top = self._parent.winfo_toplevel()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        x = top.winfo_rootx() + (top.winfo_width() - w) // 2
        y = top.winfo_rooty() + (top.winfo_height() - h) // 2
        x = max(0, min(x, self.winfo_screenwidth() - w))
        y = max(0, min(y, self.winfo_screenheight() - h))
        self.geometry(f"+{x}+{y}")
        self.deiconify()
        if focus is not None:
            focus.focus_force()
            if isinstance(focus, (ttk.Entry, tk.Entry)) and str(focus.cget("state")) != "readonly":
                focus.select_range(0, tk.END)
                focus.icursor(tk.END)

    def _on_escape(self, _event=None) -> str:
        self._cancel()
        return "break"

    def _on_return(self, event=None):
        w = self.focus_get()
        if isinstance(w, tk.Text):
            return None
        if isinstance(w, ttk.Button):
            w.invoke()
            return "break"
        if self._primary is not None:
            self._primary()
            return "break"
        return None


def tint(color: str, base: str, amount: float) -> str:
    """Blend ``color`` over ``base`` (both #RRGGBB) by ``amount`` in 0..1."""
    c, b = color.lstrip("#"), base.lstrip("#")
    mixed = [round(int(c[i:i + 2], 16) * amount + int(b[i:i + 2], 16) * (1 - amount))
             for i in (0, 2, 4)]
    return "#%02X%02X%02X" % tuple(mixed)

"""Debug panel widget."""

import os
import tkinter as tk
from tkinter import ttk
from typing import Optional, Callable, Dict, List

from idlenext.services.debugger.debugger import DebugEvent, StackFrame
from idlenext.ui import design


class Tooltip:
    """Small flat tooltip shown after hovering a widget for a moment."""

    DELAY_MS = 500

    def __init__(self, widget: tk.Misc, text: str):
        self.widget = widget
        self.text = text
        self._after: Optional[str] = None
        self._tip: Optional[tk.Toplevel] = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")
        widget.bind("<Destroy>", self._hide, add="+")

    def _schedule(self, _event=None) -> None:
        self._hide()
        self._after = self.widget.after(self.DELAY_MS, self._show)

    def _show(self) -> None:
        self._after = None
        try:
            if not self.widget.winfo_exists() or self._tip is not None:
                return
            t = design.current(self.widget)
            tip = tk.Toplevel(self.widget)
            tip.wm_overrideredirect(True)
            tip.configure(background=t["border_strong"])
            tk.Label(tip, text=self.text, font=design.font(self.widget, "ui_small"),
                     background=t["elevated_bg"], foreground=t["text"],
                     padx=design.SP_2, pady=design.SP_1, borderwidth=0).pack(
                         padx=1, pady=1)
            x = self.widget.winfo_rootx()
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + design.SP_1
            tip.wm_geometry(f"+{x}+{y}")
            self._tip = tip
        except tk.TclError:
            self._tip = None

    def _hide(self, _event=None) -> None:
        if self._after is not None:
            try:
                self.widget.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
        if self._tip is not None:
            try:
                self._tip.destroy()
            except tk.TclError:
                pass
            self._tip = None


class DebugPanel(ttk.Frame):
    """Debug panel showing variables, call stack, and breakpoints."""

    def __init__(self, parent, **kwargs):
        kwargs.setdefault("style", "Sidebar.TFrame")
        super().__init__(parent, **kwargs)

        # Callbacks
        self._on_step: Optional[Callable[[], None]] = None
        self._on_step_over: Optional[Callable[[], None]] = None
        self._on_step_out: Optional[Callable[[], None]] = None
        self._on_continue: Optional[Callable[[], None]] = None
        self._on_stop: Optional[Callable[[], None]] = None
        self._on_stack_select: Optional[Callable[[int], None]] = None
        self._stack: List[StackFrame] = []
        self._state = "stopped"

        self._create_widgets()
        self._set_state("stopped")
        self._apply_colors()
        self.winfo_toplevel().bind(design.APPEARANCE_EVENT, self._on_appearance,
                                   add="+")

    def _section(self, title: str, expand: bool):
        """A SidebarHeading header over a body frame; returns (body, empty label)."""
        wrap = ttk.Frame(self, style="Sidebar.TFrame")
        wrap.pack(fill="both" if expand else "x", expand=expand)
        ttk.Label(wrap, text=title, style="SidebarHeading.TLabel").pack(
            anchor="w", padx=design.SP_3, pady=(design.SP_3, design.SP_1))
        body = ttk.Frame(wrap, style="Sidebar.TFrame")
        body.pack(fill="both", expand=expand, padx=(design.SP_3 - 2, 0))
        return body

    def _empty_label(self, body: tk.Misc, text: str) -> ttk.Label:
        label = ttk.Label(body, text=text, style="Muted.TLabel")
        label.place(x=design.SP_2, y=design.SP_1)
        return label

    def _listbox(self, body: tk.Misc, height: int) -> tk.Listbox:
        box = tk.Listbox(body, height=height, activestyle="none",
                         exportselection=False, borderwidth=0,
                         highlightthickness=0, relief="flat")
        scroll = ttk.Scrollbar(body, orient="vertical", command=box.yview)
        box.configure(yscrollcommand=scroll.set)
        box.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        return box

    def _tool_button(self, parent, glyph: str, tip: str, command) -> ttk.Button:
        btn = ttk.Button(parent, text=glyph, style="Ghost.TButton", width=3,
                         command=command, cursor="hand2")
        btn.pack(side="left", padx=(0, design.SP_1))
        Tooltip(btn, tip)
        return btn

    def _create_widgets(self) -> None:
        """Create debug panel widgets."""
        controls = ttk.Frame(self, style="Sidebar.TFrame")
        controls.pack(fill="x", padx=design.SP_2, pady=(design.SP_2, 0))
        self.btn_continue = self._tool_button(
            controls, "\u25B6", "Continue (F5)", self._on_continue_click)
        self.btn_step_over = self._tool_button(
            controls, "\u21B7", "Step over (F10)", self._on_step_over_click)
        self.btn_step = self._tool_button(
            controls, "\u2193", "Step into (F11)", self._on_step_click)
        self.btn_step_out = self._tool_button(
            controls, "\u2191", "Step out (Shift+F11)", self._on_step_out_click)
        self.btn_stop = self._tool_button(
            controls, "\u25A0", "Stop (Shift+F5)", self._on_stop_click)

        self.status_label = ttk.Label(self, text="Not debugging",
                                      style="Small.TLabel")
        self.status_label.pack(fill="x", padx=design.SP_3, pady=(design.SP_1, 0))

        # Call stack
        body = self._section("Call stack", expand=False)
        self.stack_list = self._listbox(body, height=5)
        self.stack_list.bind("<<ListboxSelect>>", self._on_stack_item_select)
        self._stack_empty = self._empty_label(body, "Not debugging")

        # Variables
        body = self._section("Variables", expand=True)
        tree_box = ttk.Frame(body, style="Sidebar.TFrame")
        tree_box.pack(fill="both", expand=True)
        self.variables_tree = ttk.Treeview(
            tree_box, columns=("value", "type"), show="tree headings")
        self.variables_tree.heading("#0", text="Name", anchor="w")
        self.variables_tree.heading("value", text="Value", anchor="w")
        self.variables_tree.heading("type", text="Type", anchor="w")
        self.variables_tree.column("#0", width=80, minwidth=50)
        self.variables_tree.column("value", width=100, minwidth=50)
        self.variables_tree.column("type", width=50, minwidth=36)
        var_scroll = ttk.Scrollbar(tree_box, orient="vertical",
                                   command=self.variables_tree.yview)
        self.variables_tree.configure(yscrollcommand=var_scroll.set)
        self.variables_tree.pack(side="left", fill="both", expand=True)
        var_scroll.pack(side="right", fill="y")
        self._vars_empty = self._empty_label(tree_box, "Not debugging")
        self._vars_empty.lift()

        # Breakpoints
        body = self._section("Breakpoints", expand=False)
        self.breakpoints_list = self._listbox(body, height=4)
        self._bp_empty = self._empty_label(body, "No breakpoints")
        ttk.Frame(self, height=design.SP_2, style="Sidebar.TFrame").pack()

    def _on_appearance(self, _event=None) -> None:
        try:
            if self.winfo_exists():
                self._apply_colors()
        except tk.TclError:
            pass

    def _apply_colors(self) -> None:
        t = design.current(self)
        for box in (self.stack_list, self.breakpoints_list):
            box.configure(background=t["sidebar_bg"], foreground=t["text"],
                          selectbackground=t["selection_bg"],
                          selectforeground=t["selection_fg"],
                          font=design.font(self, "code_small"))
        self.variables_tree.tag_configure("var", font=design.font(self, "code_small"))
        self.variables_tree.tag_configure("group", font=design.font(self, "ui_medium"),
                                          foreground=t["text_muted"])

    def _refresh_empty(self) -> None:
        """Show each section's muted empty-state message while it has no rows."""
        debugging = self._state != "stopped"
        pairs = (
            (self._stack_empty, self.stack_list.size() == 0,
             "No call stack" if debugging else "Not debugging"),
            (self._vars_empty, not self.variables_tree.get_children(),
             "No variables" if debugging else "Not debugging"),
            (self._bp_empty, self.breakpoints_list.size() == 0, "No breakpoints"),
        )
        for label, empty, text in pairs:
            if empty:
                label.configure(text=text)
                label.place(x=design.SP_2, y=design.SP_1)
                label.lift()
            else:
                label.place_forget()

    def _set_state(self, state: str) -> None:
        """Set the debug panel state.

        Args:
            state: 'stopped', 'running', 'paused'
        """
        self._state = state
        if state == "stopped":
            self.btn_continue.configure(state="disabled")
            self.btn_step.configure(state="disabled")
            self.btn_step_over.configure(state="disabled")
            self.btn_step_out.configure(state="disabled")
            self.btn_stop.configure(state="disabled")
            self.status_label.configure(text="Not debugging")
        elif state == "running":
            self.btn_continue.configure(state="disabled")
            self.btn_step.configure(state="disabled")
            self.btn_step_over.configure(state="disabled")
            self.btn_step_out.configure(state="disabled")
            self.btn_stop.configure(state="normal")
            self.status_label.configure(text="Running...")
        elif state == "paused":
            self.btn_continue.configure(state="normal")
            self.btn_step.configure(state="normal")
            self.btn_step_over.configure(state="normal")
            self.btn_step_out.configure(state="normal")
            self.btn_stop.configure(state="normal")
            self.status_label.configure(text="Paused")
        self._refresh_empty()

    def _on_continue_click(self) -> None:
        if self._on_continue:
            self._on_continue()

    def _on_step_click(self) -> None:
        if self._on_step:
            self._on_step()

    def _on_step_over_click(self) -> None:
        if self._on_step_over:
            self._on_step_over()

    def _on_step_out_click(self) -> None:
        if self._on_step_out:
            self._on_step_out()

    def _on_stop_click(self) -> None:
        if self._on_stop:
            self._on_stop()

    def _on_stack_item_select(self, event) -> None:
        """Handle stack frame selection."""
        selection = self.stack_list.curselection()
        if selection and 0 <= selection[0] < len(self._stack):
            # Listbox is innermost-first; self._stack is outermost-first.
            self._update_variables(self._stack[len(self._stack) - 1 - selection[0]])
        if selection and self._on_stack_select:
            self._on_stack_select(selection[0])

    # Public API

    def set_callbacks(self, on_step: Callable = None, on_step_over: Callable = None,
                      on_step_out: Callable = None, on_continue: Callable = None,
                      on_stop: Callable = None, on_stack_select: Callable = None) -> None:
        """Set debug action callbacks."""
        self._on_step = on_step
        self._on_step_over = on_step_over
        self._on_step_out = on_step_out
        self._on_continue = on_continue
        self._on_stop = on_stop
        self._on_stack_select = on_stack_select

    def on_debug_event(self, event: DebugEvent) -> None:
        """Handle a debug event.

        Args:
            event: The debug event
        """
        if event.type == 'line':
            self._set_state("paused")
            self.status_label.configure(
                text=f"Paused at {os.path.basename(event.filename or '') or '?'}:{event.lineno}"
            )
            self._update_stack(event.stack)
            if event.stack:
                self._update_variables(event.stack[-1])

        elif event.type == 'exception' and not event.stack:
            # Uncaught error outside any frame: execution is already over.
            self.status_label.configure(text=f"Exception: {event.exception}")

        elif event.type == 'exception':
            self._set_state("paused")
            self.status_label.configure(
                text=f"Exception: {event.exception}"
            )
            self._update_stack(event.stack)
            if event.stack:
                self._update_variables(event.stack[-1])

        elif event.type == 'output':
            pass  # routed to the shell panel by the owner

        elif event.type == 'finished':
            self._set_state("stopped")
            self.status_label.configure(text="Execution finished")
            self._clear_views()

        elif event.type == 'stopped':
            self._set_state("stopped")
            self.status_label.configure(text="Debugging stopped")
            self._clear_views()

    def on_debug_start(self) -> None:
        """Called when debugging starts."""
        self._set_state("running")
        self._clear_views()

    def _update_variables(self, frame: StackFrame) -> None:
        """Update variables view from a stack frame.

        Frame variables are (repr, type_name) pairs produced by the debuggee
        process; callables are already filtered out of globals there.
        """
        self.variables_tree.delete(*self.variables_tree.get_children())

        locals_node = self.variables_tree.insert("", "end", text="Locals", open=True,
                                                tags=("group",))
        for name, (value, type_name) in sorted(frame.locals.items()):
            if not name.startswith('__'):
                self._add_variable(locals_node, name, value, type_name)

        globals_node = self.variables_tree.insert("", "end", text="Globals", open=False,
                                                 tags=("group",))
        for name, (value, type_name) in sorted(frame.globals.items()):
            if not name.startswith('__'):
                self._add_variable(globals_node, name, value, type_name)
        self._refresh_empty()

    def _add_variable(self, parent: str, name: str, value: str, type_name: str) -> None:
        """Add a variable (already a repr string) to the tree."""
        if len(value) > 100:
            value = value[:100] + "..."
        self.variables_tree.insert(parent, "end", text=name,
                                   values=(value, type_name), tags=("var",))

    def _update_stack(self, stack: List[StackFrame]) -> None:
        """Update call stack view."""
        self.stack_list.delete(0, tk.END)
        self._stack = list(stack)

        for frame in reversed(stack):
            # Format: function (file:line)
            filename = os.path.basename(frame.filename) or frame.filename
            text = f"{frame.function} ({filename}:{frame.lineno})"
            self.stack_list.insert(tk.END, text)

        # Select top frame
        if stack:
            self.stack_list.selection_set(0)
        self._refresh_empty()

    def _clear_views(self) -> None:
        """Clear all debug views."""
        self.variables_tree.delete(*self.variables_tree.get_children())
        self.stack_list.delete(0, tk.END)
        self._stack = []
        self._refresh_empty()

    def update_breakpoints(self, breakpoints: Dict[str, List[int]]) -> None:
        """Update breakpoints list.

        Args:
            breakpoints: Dict of filepath -> list of line numbers
        """
        self.breakpoints_list.delete(0, tk.END)

        for filepath, lines in sorted(breakpoints.items()):
            filename = os.path.basename(filepath) or filepath
            for line in sorted(lines):
                self.breakpoints_list.insert(tk.END, f"{filename}:{line}")
        self._refresh_empty()

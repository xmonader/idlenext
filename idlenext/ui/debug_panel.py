"""Debug panel widget."""

import os
import tkinter as tk
from tkinter import ttk
from typing import Optional, Callable, Dict, List

from idlenext.services.debugger.debugger import DebugEvent, StackFrame
from idlenext.ui import design
from idlenext.ui.widgets import Tooltip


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
        self._on_pause: Optional[Callable[[], None]] = None
        self._on_evaluate: Optional[Callable[[str, Optional[int]], None]] = None
        self._on_breakpoint_menu: Optional[Callable[[str, int, int, int], None]] = None
        self._bp_rows: List[tuple] = []  # (filepath, line) per breakpoint list row
        self._bp_disabled_rows: set = set()
        self._pause_pending = False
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
        self.btn_pause = self._tool_button(
            controls, "\u2016", "Pause (F6)", self._on_pause_click)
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
            tree_box, columns=("value", "type"), show="tree headings", height=6)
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

        # Evaluate
        body = self._section("Evaluate", expand=False)
        self.eval_var = tk.StringVar(master=self)
        self.eval_entry = ttk.Entry(body, textvariable=self.eval_var,
                                    font=design.font(self, "code_small"))
        self.eval_entry.pack(fill="x", padx=(0, design.SP_2))
        self.eval_entry.bind("<Return>", self._on_evaluate_submit)
        self.eval_result = ttk.Label(body, text="", style="Muted.TLabel", anchor="w",
                                     justify="left")
        self.eval_result.pack(fill="x", padx=(design.SP_1, design.SP_2), pady=(design.SP_1, 0))
        self.eval_result.bind(
            "<Configure>", lambda e: self.eval_result.configure(wraplength=max(60, e.width)))

        # Breakpoints
        body = self._section("Breakpoints", expand=False)
        self.breakpoints_list = self._listbox(body, height=4)
        self.breakpoints_list.bind("<Button-3>", self._on_breakpoint_context)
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
        self._color_breakpoint_rows()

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
        self.eval_entry.configure(state="normal" if state == "paused" else "disabled")
        if state != "running":
            self._pause_pending = False
        self.btn_pause.configure(
            state="normal" if state == "running" and not self._pause_pending else "disabled")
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
            self.status_label.configure(text="Running\u2026")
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

    def _on_pause_click(self) -> None:
        if self._on_pause:
            self._on_pause()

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

    def _on_evaluate_submit(self, _event=None) -> None:
        expr = self.eval_var.get().strip()
        if not expr or self._state != "paused" or not self._on_evaluate:
            return
        self.eval_result.configure(text=f"Evaluating {expr}\u2026", style="Muted.TLabel")
        self._on_evaluate(expr, self.selected_frame_index())

    def _on_breakpoint_context(self, event) -> None:
        """Right-click on a breakpoint row: select it and ask the owner for a menu."""
        row = self.breakpoints_list.nearest(event.y)
        bbox = self.breakpoints_list.bbox(row) if row >= 0 else None
        if bbox is None or not 0 <= row < len(self._bp_rows) or event.y > bbox[1] + bbox[3]:
            return
        self.breakpoints_list.selection_clear(0, tk.END)
        self.breakpoints_list.selection_set(row)
        if self._on_breakpoint_menu:
            filepath, line = self._bp_rows[row]
            self._on_breakpoint_menu(filepath, line, event.x_root, event.y_root)

    # Public API

    def selected_frame_index(self) -> Optional[int]:
        """Index of the selected call stack row in the event's stack (outermost first)."""
        selection = self.stack_list.curselection()
        if selection and 0 <= selection[0] < len(self._stack):
            return len(self._stack) - 1 - selection[0]
        return None

    def selected_frame(self) -> Optional[StackFrame]:
        """The selected call stack frame, if any."""
        index = self.selected_frame_index()
        return None if index is None else self._stack[index]

    def set_callbacks(self, on_step: Callable = None, on_step_over: Callable = None,
                      on_step_out: Callable = None, on_continue: Callable = None,
                      on_stop: Callable = None, on_stack_select: Callable = None,
                      on_pause: Callable = None, on_evaluate: Callable = None,
                      on_breakpoint_menu: Callable = None) -> None:
        """Set debug action callbacks.

        on_evaluate(expression, frame_index) must not block; the answer comes
        back through on_debug_event as an 'evaluated' event. on_breakpoint_menu(
        filepath, line, x_root, y_root) shows the breakpoint context menu.
        """
        self._on_pause = on_pause
        self._on_evaluate = on_evaluate
        self._on_breakpoint_menu = on_breakpoint_menu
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
            text = f"Paused at {os.path.basename(event.filename or '') or '?'}:{event.lineno}"
            if event.condition_error:
                text += f". Breakpoint condition failed: {event.condition_error}"
            self.status_label.configure(text=text)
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
            if event.post_mortem:
                # The frames are gone: only Continue (let the program end) and Stop apply.
                for btn in (self.btn_step, self.btn_step_over, self.btn_step_out):
                    btn.configure(state="disabled")
            self._update_stack(event.stack)
            if event.stack:
                self._update_variables(event.stack[-1])

        elif event.type == 'output':
            pass  # routed to the shell panel by the owner

        elif event.type == 'resumed':
            self._set_state("running")

        elif event.type == 'evaluated':
            if event.exception:
                self.eval_result.configure(text=f"{event.expression}: {event.exception}",
                                           style="Error.TLabel")
            else:
                self.eval_result.configure(text=f"{event.expression} = {event.text}",
                                           style="Muted.TLabel")

        elif event.type == 'finished':
            self._set_state("stopped")
            self.status_label.configure(text="Execution finished")
            self._clear_views()

        elif event.type == 'stopped':
            self._set_state("stopped")
            self.status_label.configure(text="Debugging stopped")
            self._clear_views()

    def set_pause_pending(self) -> None:
        """A pause was requested but the program has not reached a Python line yet."""
        if self._state == "running":
            self._pause_pending = True
            self.btn_pause.configure(state="disabled")
            self.status_label.configure(
                text="Pausing\u2026 (waiting for the program to run Python code)")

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
            value = value[:100] + "\u2026"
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

    def update_breakpoints(self, breakpoints: Dict[str, List[int]],
                           details: Optional[Dict[tuple, tuple]] = None) -> None:
        """Update breakpoints list.

        Args:
            breakpoints: Dict of filepath -> list of line numbers
            details: Optional (filepath, line) -> (condition, enabled); adds the
                condition to the row and marks disabled breakpoints.
        """
        self.breakpoints_list.delete(0, tk.END)
        self._bp_rows = []
        self._bp_disabled_rows = set()

        for filepath, lines in sorted(breakpoints.items()):
            filename = os.path.basename(filepath) or filepath
            for line in sorted(lines):
                condition, enabled = (details or {}).get((filepath, line), (None, True))
                text = f"{filename}:{line}"
                if condition:
                    text += f"  if {condition}"
                if not enabled:
                    text += "  (disabled)"
                    self._bp_disabled_rows.add(len(self._bp_rows))
                self.breakpoints_list.insert(tk.END, text)
                self._bp_rows.append((filepath, line))
        self._color_breakpoint_rows()
        self._refresh_empty()

    def _color_breakpoint_rows(self) -> None:
        t = design.current(self)
        for row in range(self.breakpoints_list.size()):
            muted = row in self._bp_disabled_rows
            self.breakpoints_list.itemconfigure(
                row, foreground=t["text_muted"] if muted else t["text"])

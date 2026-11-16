"""Debug panel widget."""

import os
import reprlib
import tkinter as tk
from tkinter import ttk
from typing import Optional, Callable, Dict, Any, List

from idlenext.services.debugger.debugger import DebugEvent, StackFrame


_repr = reprlib.Repr()
_repr.maxstring = _repr.maxother = 100
_repr.maxlist = _repr.maxtuple = _repr.maxset = _repr.maxdict = 10
_repr.maxlevel = 2


class DebugPanel(ttk.Frame):
    """Debug panel showing variables, call stack, and breakpoints."""

    def __init__(self, parent, **kwargs):
        super().__init__(parent, **kwargs)

        # Callbacks
        self._on_step: Optional[Callable[[], None]] = None
        self._on_step_over: Optional[Callable[[], None]] = None
        self._on_step_out: Optional[Callable[[], None]] = None
        self._on_continue: Optional[Callable[[], None]] = None
        self._on_stop: Optional[Callable[[], None]] = None
        self._on_stack_select: Optional[Callable[[int], None]] = None
        self._stack: List[StackFrame] = []

        self._create_widgets()
        self._set_state("stopped")

    def _create_widgets(self) -> None:
        """Create debug panel widgets."""
        # Control buttons frame
        controls = ttk.Frame(self)
        controls.pack(fill="x", padx=5, pady=5)

        self.btn_continue = ttk.Button(controls, text="▶ Continue", width=10,
                                        command=self._on_continue_click)
        self.btn_continue.pack(side="left", padx=2)

        self.btn_step = ttk.Button(controls, text="⏭ Step", width=8,
                                    command=self._on_step_click)
        self.btn_step.pack(side="left", padx=2)

        self.btn_step_over = ttk.Button(controls, text="⏩ Over", width=8,
                                         command=self._on_step_over_click)
        self.btn_step_over.pack(side="left", padx=2)

        self.btn_step_out = ttk.Button(controls, text="⏫ Out", width=8,
                                        command=self._on_step_out_click)
        self.btn_step_out.pack(side="left", padx=2)

        self.btn_stop = ttk.Button(controls, text="⏹ Stop", width=8,
                                    command=self._on_stop_click)
        self.btn_stop.pack(side="left", padx=2)

        # Notebook for different views
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=5, pady=5)

        # Variables tab
        variables_frame = ttk.Frame(self.notebook)
        self.notebook.add(variables_frame, text="Variables")

        self.variables_tree = ttk.Treeview(
            variables_frame,
            columns=("value", "type"),
            show="tree headings"
        )
        self.variables_tree.heading("#0", text="Name")
        self.variables_tree.heading("value", text="Value")
        self.variables_tree.heading("type", text="Type")
        self.variables_tree.column("#0", width=120)
        self.variables_tree.column("value", width=200)
        self.variables_tree.column("type", width=80)

        var_scroll = ttk.Scrollbar(variables_frame, orient="vertical",
                                    command=self.variables_tree.yview)
        self.variables_tree.configure(yscrollcommand=var_scroll.set)
        self.variables_tree.pack(side="left", fill="both", expand=True)
        var_scroll.pack(side="right", fill="y")

        # Call Stack tab
        stack_frame = ttk.Frame(self.notebook)
        self.notebook.add(stack_frame, text="Call Stack")

        self.stack_list = tk.Listbox(stack_frame, font=("Monospace", 10))
        stack_scroll = ttk.Scrollbar(stack_frame, orient="vertical",
                                      command=self.stack_list.yview)
        self.stack_list.configure(yscrollcommand=stack_scroll.set)
        self.stack_list.pack(side="left", fill="both", expand=True)
        stack_scroll.pack(side="right", fill="y")
        self.stack_list.bind("<<ListboxSelect>>", self._on_stack_item_select)

        # Breakpoints tab
        breakpoints_frame = ttk.Frame(self.notebook)
        self.notebook.add(breakpoints_frame, text="Breakpoints")

        self.breakpoints_list = tk.Listbox(breakpoints_frame, font=("Monospace", 10))
        bp_scroll = ttk.Scrollbar(breakpoints_frame, orient="vertical",
                                   command=self.breakpoints_list.yview)
        self.breakpoints_list.configure(yscrollcommand=bp_scroll.set)
        self.breakpoints_list.pack(side="left", fill="both", expand=True)
        bp_scroll.pack(side="right", fill="y")

        # Status label
        self.status_label = ttk.Label(self, text="Not debugging",
                                       font=("Sans", 9))
        self.status_label.pack(fill="x", padx=5, pady=2)

    def _set_state(self, state: str) -> None:
        """Set the debug panel state.

        Args:
            state: 'stopped', 'running', 'paused'
        """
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
                text=f"Paused at {event.filename}:{event.lineno}"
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
        """Update variables view from a stack frame."""
        self.variables_tree.delete(*self.variables_tree.get_children())

        # Local variables
        locals_node = self.variables_tree.insert("", "end", text="Locals", open=True)
        for name, value in sorted(frame.locals.items()):
            if not name.startswith('__'):
                self._add_variable(locals_node, name, value)

        # Global variables (subset)
        globals_node = self.variables_tree.insert("", "end", text="Globals", open=False)
        for name, value in sorted(frame.globals.items()):
            if not name.startswith('__') and not callable(value):
                self._add_variable(globals_node, name, value)

    def _add_variable(self, parent: str, name: str, value: Any) -> None:
        """Add a variable to the tree."""
        try:
            # reprlib bounds the work: repr() of a huge container would
            # freeze the UI thread.
            value_str = _repr.repr(value)
            if len(value_str) > 100:
                value_str = value_str[:100] + "..."
            type_str = type(value).__name__
        except Exception:
            value_str = "<error>"
            type_str = "?"

        self.variables_tree.insert(
            parent, "end",
            text=name,
            values=(value_str, type_str)
        )

    def _update_stack(self, stack: List[StackFrame]) -> None:
        """Update call stack view."""
        self.stack_list.delete(0, tk.END)
        self._stack = list(stack)

        for frame in reversed(stack):
            # Format: function (file:line)
            filename = frame.filename
            if len(filename) > 30:
                filename = "..." + filename[-27:]
            text = f"{frame.function} ({filename}:{frame.lineno})"
            self.stack_list.insert(tk.END, text)

        # Select top frame
        if stack:
            self.stack_list.selection_set(0)

    def _clear_views(self) -> None:
        """Clear all debug views."""
        self.variables_tree.delete(*self.variables_tree.get_children())
        self.stack_list.delete(0, tk.END)
        self._stack = []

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

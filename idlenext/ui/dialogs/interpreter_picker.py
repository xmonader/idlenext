"""Dialog for choosing the Python interpreter that runs user code."""

import logging
import queue
import threading
import tkinter as tk
from tkinter import filedialog, ttk
from typing import Callable, Dict, List, Optional

from idlenext.core import interpreter_discovery
from idlenext.core import interpreters as ip
from idlenext.ui import design
from idlenext.ui.widgets import Dialog

logger = logging.getLogger(__name__)

_POLL_MS = 40


class InterpreterPickerDialog(Dialog):
    """Lists Automatic, project venvs, interpreters on PATH and "Browse...".

    Discovery and validation run on worker threads; their results reach Tk
    through a queue polled with ``after``. A picked interpreter is run once
    to check it is Python 3.8 or newer before ``on_select`` is called.
    """

    def __init__(self, parent, current_choice: str, project_root: Optional[str],
                 on_select: Callable[[str, Optional[tuple]], None],
                 discover_fn: Optional[Callable[[Optional[str]], List[ip.Interpreter]]] = None,
                 validate_timeout: float = 10.0):
        super().__init__(parent, "Select Python interpreter", resizable=True)
        self._current = current_choice or ip.AUTO
        self._project_root = project_root
        self._on_select = on_select
        self._discover = discover_fn or interpreter_discovery.discover
        self._timeout = validate_timeout
        self._results: "queue.Queue" = queue.Queue()
        self._rows: Dict[str, str] = {}     # tree item id -> choice
        self._busy = False

        self._build()
        self.add_buttons(("Select", self._select), [("Cancel", self.destroy)],
                         left=[("Browse\u2026", self._browse)])
        self.present(self.tree)
        self._add_auto_row()
        self._start(lambda: self._discover(self._project_root), self._on_discovered)
        self.after(_POLL_MS, self._poll)

    def _build(self) -> None:
        body = self.body
        body.columnconfigure(0, weight=1)
        body.rowconfigure(1, weight=1)
        self.title_label("Python interpreter for Run, shell, debugger and completion").grid(
            row=0, column=0, sticky="w", pady=(0, design.SP_2))
        self.tree = ttk.Treeview(body, columns=("name", "version", "path"),
                                 show="headings", selectmode="browse", height=9)
        for col, text, width in (("name", "Name", 170), ("version", "Version", 70),
                                 ("path", "Path", 420)):
            self.tree.heading(col, text=text, anchor="w")
            self.tree.column(col, width=width, anchor="w")
        self.tree.grid(row=1, column=0, sticky="nsew")
        self.tree.bind("<Double-1>", lambda e: self._select())
        self.status_var = tk.StringVar(master=self, value="Searching for interpreters\u2026")
        ttk.Label(body, textvariable=self.status_var, style="DialogMuted.TLabel").grid(
            row=2, column=0, sticky="w", pady=(design.SP_2, 0))
        self.error_var = tk.StringVar(master=self)
        ttk.Label(body, textvariable=self.error_var, style="DialogError.TLabel",
                  wraplength=640, justify="left").grid(row=3, column=0, sticky="w")

    # Rows

    def _add_row(self, choice: str, name: str, version: str, path: str) -> str:
        item = self.tree.insert("", "end", values=(name, version, path))
        self._rows[item] = choice
        if choice == self._current:
            self.tree.selection_set(item)
            self.tree.see(item)
        return item

    def _add_auto_row(self) -> None:
        try:
            interp = ip.resolve(ip.AUTO, self._project_root)
            self._add_row(ip.AUTO, "Automatic", interp.version_text, interp.path)
        except ip.InterpreterMissing as e:
            self._add_row(ip.AUTO, "Automatic", "", f"(missing: {e.path})")
        if not self.tree.selection():
            first = self.tree.get_children()
            if first:
                self.tree.selection_set(first[0])

    def _on_discovered(self, found) -> None:
        if isinstance(found, BaseException):
            logger.warning("Interpreter discovery failed: %s", found)
            self.status_var.set("Could not search for interpreters.")
            return
        known = set(self._rows.values())
        for interp in found:
            if interp.path not in known:
                self._add_row(interp.path, interp.name or interp.path,
                              interp.version_text, interp.path)
                known.add(interp.path)
        if self._current not in known and self._current != ip.AUTO:
            self._add_row(self._current, "Current choice", "", self._current)
        self.status_var.set(f"{len(found)} interpreter(s) found.")

    # Background work

    def _start(self, work: Callable, done: Callable) -> None:
        def run() -> None:
            try:
                result = work()
            except BaseException as e:      # reported to the Tk thread, not lost
                result = e
            self._results.put((done, result))
        threading.Thread(target=run, daemon=True).start()

    def _poll(self) -> None:
        try:
            if not self.winfo_exists():
                return
            while True:
                try:
                    done, result = self._results.get_nowait()
                except queue.Empty:
                    break
                done(result)
            self.after(_POLL_MS, self._poll)
        except tk.TclError:
            pass

    # Actions

    def _browse(self) -> None:
        path = filedialog.askopenfilename(parent=self, title="Choose a Python interpreter")
        if not path:
            return
        item = next((i for i, c in self._rows.items() if c == path), None)
        if item is None:
            item = self._add_row(path, "Custom", "", path)
        self.tree.selection_set(item)
        self.tree.see(item)
        self._select()

    def _select(self) -> None:
        if self._busy:
            return
        sel = self.tree.selection()
        if not sel:
            self.error_var.set("Pick an interpreter from the list.")
            return
        choice = self._rows[sel[0]]
        self.error_var.set("")
        if choice == ip.AUTO:
            self._finish(choice, None)
            return
        self._busy = True
        self.status_var.set(f"Checking {choice}\u2026")
        self._start(lambda: ip.validate_interpreter(choice, self._timeout),
                    lambda result: self._validated(choice, result))

    def _validated(self, choice: str, result) -> None:
        self._busy = False
        if isinstance(result, ip.InterpreterError):
            self.status_var.set("")
            self.error_var.set(str(result))
        elif isinstance(result, BaseException):
            logger.warning("Checking %s failed: %s", choice, result)
            self.status_var.set("")
            self.error_var.set(f"Could not check {choice}: {result}")
        else:
            self._finish(choice, result)

    def _finish(self, choice: str, version: Optional[tuple]) -> None:
        callback = self._on_select
        self.destroy()
        callback(choice, version)

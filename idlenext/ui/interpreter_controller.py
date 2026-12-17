"""Connects the interpreter choice to the shell, debugger, completion and UI.

One object per main window. It owns the ``InterpreterSelection`` and is the
only place that decides what happens when the choice (or the project that
supplies it) changes.
"""

from tkinter import messagebox
from typing import Optional

from idlenext.core import interpreters as ip
from idlenext.core.interpreter_selection import InterpreterSelection
from idlenext.services.completion import environment as completion_environment
from idlenext.ui.dialogs.interpreter_picker import InterpreterPickerDialog


class InterpreterController:
    def __init__(self, window):
        self._win = window
        self.selection = InterpreterSelection(window.settings, lambda: window.project)
        window.debugger.interpreter_provider = self.selection.resolve
        self._last_path: Optional[str] = None
        self._picker: Optional[InterpreterPickerDialog] = None
        self._picker_root: Optional[str] = None   # project the open picker is for

    def attach(self) -> None:
        """Wire the widgets (call once the shell and status bar exist)."""
        win = self._win
        win.shell.interpreter_provider = self.selection.resolve
        win.shell.on_choose_interpreter = self.show_picker
        win.shell.on_worker_ready = self._worker_ready
        win.status_bar.set_python_action(self.show_picker)
        self.refresh(announce=False)

    def refresh(self, announce: bool = True) -> None:
        """Re-read the effective interpreter and update everything that shows it.

        Nothing is run here: the status text comes from files (pyvenv.cfg).
        """
        sel = self.selection
        self._close_picker_of_other_project()
        try:
            interp = sel.resolve()
            label, tip, path = interp.label(), interp.path, interp.path
        except ip.InterpreterMissing as e:
            label, tip, path = "Python: not found", str(e), "missing:" + e.path
        self._win.status_bar.set_interpreter(label, tip)
        completion_environment.set_environment(
            completion_environment.environment_for(sel.choice, sel.project_root))
        previous, self._last_path = self._last_path, path
        if announce and previous is not None and previous != path:
            self._win.shell.apply_interpreter_change()

    def _worker_ready(self, path: str, version: tuple) -> None:
        self.selection.remember_version(path, version)
        self.refresh(announce=False)

    def show_picker(self) -> None:
        if self._picker is not None and self._picker.winfo_exists():
            self._picker.lift()
            return
        sel = self.selection
        opened_for = sel.project_root
        self._picker_root = opened_for
        self._picker = InterpreterPickerDialog(
            self._win.parent, sel.choice, opened_for,
            lambda choice, version: self._picked(opened_for, choice, version))

    def _picked(self, opened_for: Optional[str], choice: str, version: Optional[tuple]) -> None:
        """A picker's answer counts only for the project it was opened for."""
        if self.selection.project_root == opened_for:
            self.on_choice(choice, version)

    def _close_picker_of_other_project(self) -> None:
        """The project changed: an open picker would choose for the wrong one."""
        picker = self._picker
        if picker is not None and picker.winfo_exists() \
                and self._picker_root != self.selection.project_root:
            picker.destroy()

    def on_choice(self, choice: str, version: Optional[tuple]) -> None:
        """The user picked ``choice`` (already checked by the picker)."""
        if version:
            self.selection.remember_version(choice, version)
        self.selection.set_choice(choice)
        self.refresh()

    def offer_choice_after_missing(self, err: ip.InterpreterMissing) -> None:
        """Debug could not start: say why and offer to pick another interpreter."""
        if messagebox.askyesno("Python interpreter not found",
                               f"{err}\n\nChoose another interpreter now?",
                               parent=self._win.parent):
            self.show_picker()

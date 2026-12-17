"""Connects the editors' live error checking to the window and its status bar."""

from idlenext.services.diagnostics.analyzer import DiagnosticSeverity
from idlenext.services.diagnostics.worker import DiagnosticsWorker


class EditorHelp:
    """Owns the one diagnostics worker of a window and mirrors results in the status bar."""

    def __init__(self, window) -> None:
        self._window = window
        self._worker = DiagnosticsWorker(window.diagnostic_analyzer)

    def attach(self, editor) -> None:
        """Start live checking for a newly created editor."""
        editor.diagnostics.attach(self._worker, lambda e=editor: self._changed(e))

    def show_for(self, editor) -> None:
        """Refresh the status bar for ``editor`` (the tab that is now current)."""
        bar = self._window.status_bar
        diag = editor.diagnostics
        if not diag.enabled:
            bar.set_problems(None)
            bar.set_problem_text(None)
            return
        bar.set_problems(diag.counts(), self.goto_next_problem)
        line = int(editor.text.index("insert").split(".")[0])
        problem = diag.problem_on_line(line)
        if problem is None:
            bar.set_problem_text(None)
        else:
            bar.set_problem_text(problem.message,
                                 problem.severity is DiagnosticSeverity.ERROR)

    def goto_next_problem(self) -> None:
        editor = self._window._get_current_editor()
        if editor is not None and not editor.diagnostics.goto_next():
            self._window.status_bar.set_message("No problems found", 2000)

    def shutdown(self) -> None:
        self._worker.shutdown()

    def _changed(self, editor) -> None:
        if editor is self._window._get_current_editor():
            self.show_for(editor)

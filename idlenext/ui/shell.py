"""Python REPL shell widget."""

import sys
import io
import code
import queue
import threading
import traceback
import tkinter as tk
from tkinter import ttk
from typing import Optional, Callable, List

from idlenext.services.syntax.themes import Theme, get_theme


class OutputRedirector:
    """Redirects stdout/stderr to a callback."""

    def __init__(self, callback: Callable[[str, str], None], stream_type: str):
        """Initialize redirector.

        Args:
            callback: Function to call with (text, stream_type)
            stream_type: 'stdout' or 'stderr'
        """
        self._callback = callback
        self._stream_type = stream_type

    def write(self, text: str) -> None:
        """Write text to the callback."""
        if text:
            self._callback(text, self._stream_type)

    def flush(self) -> None:
        """Flush (no-op for this redirector)."""
        pass


class PythonShell(ttk.Frame):
    """Interactive Python shell widget."""

    def __init__(self, parent, settings=None, **kwargs):
        super().__init__(parent, **kwargs)

        self.settings = settings
        self._history: List[str] = []
        self._history_index = 0
        self._current_command = ""
        self._multiline_buffer = ""
        self._running_code = False

        # Get theme
        theme_name = settings.theme if settings else "light"
        self._theme = get_theme(theme_name)

        # Create widgets
        self._create_widgets()

        # Apply theme
        self._apply_theme()

        # Set up Python interpreter
        self._setup_interpreter()

        # Display welcome message
        self._show_welcome()

    def _create_widgets(self) -> None:
        """Create shell widgets."""
        # Text widget with scrollbar
        container = ttk.Frame(self)
        container.pack(fill="both", expand=True)

        self.text = tk.Text(
            container,
            wrap="word",
            font=("Monospace", 11),
            padx=5,
            pady=5,
        )

        scrollbar = ttk.Scrollbar(container, orient="vertical",
                                   command=self.text.yview)
        scrollbar.pack(side="right", fill="y")

        self.text.pack(side="left", fill="both", expand=True)
        self.text.configure(yscrollcommand=scrollbar.set)

        # Bind events
        self.text.bind("<Return>", self._on_return)
        self.text.bind("<Key>", self._on_key)
        self.text.bind("<Up>", self._on_up)
        self.text.bind("<Down>", self._on_down)
        self.text.bind("<Control-c>", self._on_interrupt)
        self.text.bind("<Control-l>", self._on_clear)
        self.text.bind("<BackSpace>", self._on_backspace)
        self.text.bind("<Delete>", self._on_delete)

        # Mark where the prompt starts (can't edit before this)
        self.text.mark_set("prompt_end", "1.0")
        self.text.mark_gravity("prompt_end", "left")

    def _apply_theme(self) -> None:
        """Apply the current theme."""
        self.text.configure(
            background=self._theme.background,
            foreground=self._theme.foreground,
            insertbackground=self._theme.cursor,
            selectbackground=self._theme.selection,
        )

        # Configure text tags
        self.text.tag_configure("prompt", foreground=self._theme.shell_prompt)
        self.text.tag_configure("stdout", foreground=self._theme.shell_stdout)
        self.text.tag_configure("stderr", foreground=self._theme.shell_stderr)
        self.text.tag_configure("input", foreground=self._theme.foreground)

    def _setup_interpreter(self) -> None:
        """Set up the Python interpreter."""
        self._globals = {
            '__name__': '__main__',
            '__doc__': None,
            '__builtins__': __builtins__,
        }
        self._locals = self._globals

        # Create interactive interpreter
        self._interpreter = code.InteractiveConsole(self._locals)

        # Output queue for thread-safe output
        self._output_queue = queue.Queue()

    def _show_welcome(self) -> None:
        """Display welcome message."""
        welcome = f"Python {sys.version}\n"
        welcome += "Type 'help' for help, 'exit()' or Ctrl+D to exit.\n"
        self._write(welcome, "stdout")
        self._show_prompt()

    def _show_prompt(self, continuation: bool = False) -> None:
        """Show the command prompt."""
        prompt = "... " if continuation else ">>> "
        self._write(prompt, "prompt")
        self.text.mark_set("prompt_end", "insert")
        self.text.mark_gravity("prompt_end", "left")
        self.text.see("insert")

    def _write(self, text: str, tag: str = "stdout") -> None:
        """Write text to the shell.

        Args:
            text: Text to write
            tag: Tag to apply ('prompt', 'stdout', 'stderr', 'input')
        """
        self.text.configure(state="normal")
        self.text.insert("end", text, tag)
        self.text.see("end")

    def _get_current_command(self) -> str:
        """Get the current command being typed."""
        return self.text.get("prompt_end", "end-1c")

    def _on_return(self, event) -> str:
        """Handle return key."""
        command = self._get_current_command()

        # Move cursor to end
        self.text.mark_set("insert", "end")
        self._write("\n")

        # Add to history if non-empty
        if command.strip():
            self._history.append(command)
            self._history_index = len(self._history)

        # Check for multiline input
        if self._multiline_buffer:
            self._multiline_buffer += "\n" + command
            if self._needs_more_input(self._multiline_buffer):
                self._show_prompt(continuation=True)
            else:
                self._execute(self._multiline_buffer)
                self._multiline_buffer = ""
        else:
            if self._needs_more_input(command):
                self._multiline_buffer = command
                self._show_prompt(continuation=True)
            else:
                self._execute(command)

        return "break"

    def _needs_more_input(self, source: str) -> bool:
        """Check if the source code needs more input."""
        try:
            code.compile_command(source)
            return False
        except (OverflowError, SyntaxError, ValueError):
            return False

        # Check if it's an incomplete statement
        result = code.compile_command(source)
        return result is None

    def _execute(self, source: str) -> None:
        """Execute Python code."""
        if not source.strip():
            self._show_prompt()
            return

        self._running_code = True

        # Redirect stdout/stderr
        old_stdout = sys.stdout
        old_stderr = sys.stderr

        stdout_buffer = io.StringIO()
        stderr_buffer = io.StringIO()

        sys.stdout = stdout_buffer
        sys.stderr = stderr_buffer

        try:
            # Try to compile
            try:
                compiled = code.compile_command(source, "<shell>", "single")
                if compiled is None:
                    # Incomplete - shouldn't happen here
                    self._show_prompt(continuation=True)
                    return
            except (OverflowError, SyntaxError, ValueError) as e:
                # Syntax error
                sys.stderr = old_stderr
                self._write(f"{type(e).__name__}: {e}\n", "stderr")
                self._show_prompt()
                return

            # Execute
            try:
                exec(compiled, self._globals, self._locals)
            except SystemExit:
                self._write("SystemExit raised. Shell continues.\n", "stderr")
            except Exception:
                traceback.print_exc(file=stderr_buffer)

        finally:
            sys.stdout = old_stdout
            sys.stderr = old_stderr
            self._running_code = False

        # Display output
        stdout_text = stdout_buffer.getvalue()
        stderr_text = stderr_buffer.getvalue()

        if stdout_text:
            self._write(stdout_text, "stdout")
        if stderr_text:
            self._write(stderr_text, "stderr")

        self._show_prompt()

    def _on_key(self, event) -> Optional[str]:
        """Handle key press."""
        # Don't allow editing before prompt
        if self.text.compare("insert", "<", "prompt_end"):
            if event.keysym not in ('Left', 'Right', 'Up', 'Down', 'Home', 'End',
                                     'Control_L', 'Control_R', 'Shift_L', 'Shift_R'):
                self.text.mark_set("insert", "end")
                return None

        return None

    def _on_backspace(self, event) -> Optional[str]:
        """Handle backspace - don't delete past prompt."""
        if self.text.compare("insert", "<=", "prompt_end"):
            return "break"
        return None

    def _on_delete(self, event) -> Optional[str]:
        """Handle delete - don't delete selection past prompt."""
        try:
            if self.text.compare("sel.first", "<", "prompt_end"):
                return "break"
        except tk.TclError:
            pass
        return None

    def _on_up(self, event) -> str:
        """Handle up arrow for history."""
        if self._history and self._history_index > 0:
            # Save current command if at end of history
            if self._history_index == len(self._history):
                self._current_command = self._get_current_command()

            self._history_index -= 1
            self._set_command(self._history[self._history_index])

        return "break"

    def _on_down(self, event) -> str:
        """Handle down arrow for history."""
        if self._history_index < len(self._history):
            self._history_index += 1

            if self._history_index == len(self._history):
                self._set_command(self._current_command)
            else:
                self._set_command(self._history[self._history_index])

        return "break"

    def _set_command(self, command: str) -> None:
        """Set the current command text."""
        self.text.delete("prompt_end", "end")
        self.text.insert("prompt_end", command)
        self.text.mark_set("insert", "end")

    def _on_interrupt(self, event) -> str:
        """Handle Ctrl+C interrupt."""
        if self._running_code:
            # TODO: Actually interrupt running code
            pass

        self._multiline_buffer = ""
        self._write("\nKeyboardInterrupt\n", "stderr")
        self._show_prompt()
        return "break"

    def _on_clear(self, event) -> str:
        """Handle Ctrl+L to clear screen."""
        self.clear()
        return "break"

    # Public API

    def set_theme(self, theme: Theme) -> None:
        """Set the shell theme."""
        self._theme = theme
        self._apply_theme()

    def clear(self) -> None:
        """Clear the shell."""
        self.text.delete("1.0", "end")
        self._show_prompt()

    def run_code(self, code: str, show_code: bool = True) -> None:
        """Run code in the shell.

        Args:
            code: Python code to run
            show_code: Whether to display the code before running
        """
        if show_code:
            # Display as if typed
            for line in code.split('\n'):
                self._write(line + "\n", "input")

        self._execute(code)

    def run_file(self, filepath: str) -> None:
        """Run a Python file in the shell.

        Args:
            filepath: Path to the Python file
        """
        self._write(f">>> # Running {filepath}...\n", "prompt")

        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                source = f.read()

            # Set up __file__ and __name__
            old_file = self._globals.get('__file__')
            self._globals['__file__'] = filepath
            self._globals['__name__'] = '__main__'

            self._running_code = True

            # Redirect stdout/stderr
            old_stdout = sys.stdout
            old_stderr = sys.stderr

            stdout_buffer = io.StringIO()
            stderr_buffer = io.StringIO()

            sys.stdout = stdout_buffer
            sys.stderr = stderr_buffer

            try:
                # Compile as exec for full file
                compiled = compile(source, filepath, "exec")
                exec(compiled, self._globals, self._locals)
            except SystemExit as e:
                self._write(f"SystemExit({e.code})\n", "stderr")
            except Exception:
                traceback.print_exc(file=stderr_buffer)

            finally:
                sys.stdout = old_stdout
                sys.stderr = old_stderr
                self._running_code = False
                # Restore __file__
                if old_file:
                    self._globals['__file__'] = old_file

            # Display output
            stdout_text = stdout_buffer.getvalue()
            stderr_text = stderr_buffer.getvalue()

            if stdout_text:
                self._write(stdout_text, "stdout")
            if stderr_text:
                self._write(stderr_text, "stderr")

            self._show_prompt()

        except Exception as e:
            self._write(f"Error: {e}\n", "stderr")
            self._show_prompt()

    def run_selection(self, source: str) -> None:
        """Run selected code in the shell."""
        if not source.strip():
            return

        # Show what we're running
        lines = source.strip().split('\n')
        self._write(f">>> # Running {len(lines)} line(s)...\n", "prompt")

        self._running_code = True

        # Redirect stdout/stderr
        old_stdout = sys.stdout
        old_stderr = sys.stderr

        stdout_buffer = io.StringIO()
        stderr_buffer = io.StringIO()

        sys.stdout = stdout_buffer
        sys.stderr = stderr_buffer

        try:
            # Compile as exec (multi-statement) instead of single
            try:
                compiled = compile(source, "<selection>", "exec")
            except (OverflowError, SyntaxError, ValueError) as e:
                sys.stderr = old_stderr
                self._write(f"{type(e).__name__}: {e}\n", "stderr")
                self._show_prompt()
                return

            # Execute
            try:
                exec(compiled, self._globals, self._locals)
            except SystemExit:
                self._write("SystemExit raised. Shell continues.\n", "stderr")
            except Exception:
                traceback.print_exc(file=stderr_buffer)

        finally:
            sys.stdout = old_stdout
            sys.stderr = old_stderr
            self._running_code = False

        # Display output
        stdout_text = stdout_buffer.getvalue()
        stderr_text = stderr_buffer.getvalue()

        if stdout_text:
            self._write(stdout_text, "stdout")
        if stderr_text:
            self._write(stderr_text, "stderr")

        self._show_prompt()

    def reset(self) -> None:
        """Reset the interpreter state."""
        self._setup_interpreter()
        self.clear()
        self._write("Interpreter reset.\n", "stdout")
        self._show_prompt()

    def get_history(self) -> List[str]:
        """Get command history."""
        return self._history.copy()

    def focus(self) -> None:
        """Focus the shell."""
        self.text.focus_set()
        self.text.mark_set("insert", "end")

# IdleNext

A beginner-friendly Python IDE built with Tkinter, aimed at being a more
usable alternative to IDLE.

## Features

- Syntax highlighting with several themes (Light, Dark, Monokai, Solarized Light/Dark)
- Code completion with Jedi, in the editor and at the shell prompt
- Symbol browser (outline) and Go to Symbol
- Go to Definition (F12) and Find References (Shift+F12)
- Integrated debugger with breakpoints, stepping and a debug panel
- Python shell (REPL) and Run File / Run Selection
- Tabs, file tree sidebar, find/replace (with regex), find in files
- Regex tester and command palette (Ctrl+Shift+P)

## Requirements

- Python 3.10 or newer (tested on 3.10-3.14)
- Tkinter (on Debian/Ubuntu: `sudo apt install python3-tk`)
- Jedi (installed with the package), for completion and navigation

## Installation

From a local checkout of this repository:

```bash
cd idlenext
make install                   # creates .venv and installs the package
# or, into your own environment:
pip install -e .
```

## Usage

```bash
idlenext                       # launch
idlenext path/to/script.py     # open files on startup (missing paths are reported and skipped)
python -m idlenext
```

### Editing

- Save: Ctrl+S. Files keep their original encoding (a UTF-8 BOM, UTF-16, or
  Latin-1 fallback for non-UTF-8 files) and line endings (LF, CRLF, CR).
- Completion: Ctrl+Space, or type `.`.
- Escape exits Zen Mode (View > Zen Mode, F11 when no debug session is running).
- F5 and F11 are each shared by two commands: Run / Continue and Zen mode / Step
  into. A debug session picks which one runs. Each can be given its own key in
  Preferences > Keys, and then does its own thing at any time.

### Running code

- **Run File** (F5): runs the current file in a fresh child Python process,
  with the file's directory as working directory. The file is saved first if modified.
- **Run Selection**: runs the selected text in the shell's child process.
- **Stop Execution** (Run menu) kills the running Run File or Run Selection process.
- Shell input goes to the child; Ctrl+C interrupts running code. Ctrl+D only closes the input of a program being debugged.

User code never runs inside the IDE process.

### Debugging

- **Start Debugging** (F5 while the Debug panel is shown; View > Show Debug Panel): the
  debugger runs the file in a child process and runs to the first breakpoint
  (or to completion if none is set).
- **Step Into** (Debug menu, starts paused on the first line when no session is
  running). While a session runs, F11 steps into.
- **Step Over** (F10), **Step Out** (Shift+F11), **Continue** (F5), **Stop Debugging** (Shift+F5).
- **Toggle Breakpoint**: F9 or click the line-number margin.

While debugging, lines typed in the shell are sent to the debuggee's stdin, so `input()` reads from the shell; Ctrl+D closes it.

## Settings

Settings are stored in `~/.idlenext/settings.json`; edit them via View > Preferences.
Options include font family and size, tab width and tabs vs. spaces, line
numbers, current-line highlighting, auto-indent, auto-completion, theme, and
window/panel sizes.

## Development

```bash
make test       # creates .venv, installs dev extras (pytest, ruff), runs tests in parallel
make test-serial  # same tests in one process (WORKERS=8 make test changes the worker count)
make lint       # ruff check (bug-class rules, see pyproject.toml)
make build      # sdist + wheel
```

The test suite uses a display; on headless machines run it under `xvfb-run -a pytest -q`. Parallel runs (`-n`)
give each worker its own Xvfb server.

## License

MIT (see `license` in `pyproject.toml`).

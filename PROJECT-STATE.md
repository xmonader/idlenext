## Current State
- Done (2026-12-17): reliability audit, 25 of 27 items (file safety, shell, editor, debugger, live diagnostics, call tips, references list, interpreter choice, file tree operations); lint clean. Independent review done: nine reproduced defects, all fixed with tests.
- Next: bring `fix/reliability` and `main` up to date, then use the app by hand for a while. The review did not read the symbol browser, search in files, minimap, preferences, status bar, welcome screen or tab bar.
- On hold at the owner's request: Windows and macOS support (debugger pipes use `pass_fds`, Command key shortcuts, CI on those systems).

## Key Decisions
- Interpreter for user code: one owner, core/interpreters.py (resolve, child_env, validate), choice stored in Project.python_interpreter with settings["python_interpreter"] as global default, "auto" = project venv (.venv/venv/env with pyvenv.cfg) else IdleNext's Python. Resolving reads files only; an interpreter is run only for Run/shell/debug or after the user picks it. Jedi gets a venv's site-packages as added_sys_path, and environment_path only for a user-picked interpreter. Wiring lives in ui/interpreter_controller.py.
- User code never runs in the IDE process: shell REPL/Run File use child processes; debugger runs bdb in a child (`services/debugger/_child.py`, JSON-lines control pipes + separate stdin pipe fed by a writer thread). Reader-thread events are drained via a queue on the Tk thread.
- Debugger: runs to first breakpoint; Step Into with no session starts paused on entry (`stop_on_entry=True`).
- File I/O: `core/utils.atomic_write_text` everywhere; encoding/BOM/newline preserved per editor; open files identified by realpath.
- Jedi completion runs on one background worker; stale results dropped.
- Tk objects must be finalized on the main thread: `app.run()` collects after mainloop; tests disable auto-GC per module and collect at module end (tests/conftest.py).
- Regex Find/Replace uses Python `re` for both (consistent semantics, backrefs).
- Lint: project ruff config enforces bug-class rules only (E9,F,B,PLE).
- File safety: `core/filestamp.py` detects outside changes before a save; `core/recovery.py` keeps unsaved text in ~/.idlenext/recovery with one lock per running window; `ui/session_manager.py` restores tabs per project.
- Debugger child: tracing is never switched off, one thread is paused at a time, uncaught exceptions stop post-mortem. Rules are in the `_child.py` docstring.
- Diagnostics: one worker per window; ruff reads stdin with the project's config, else `E9,F` only. Results for an outdated buffer are dropped.
- Nothing on the Tk thread may take the Jedi lock: a lookup can hold it for seconds.
- File tree: delete always means the freedesktop trash; if that is impossible it refuses.
- Scripts that start the app must set HOME to a temporary folder, or they write to the real ~/.idlenext.

- UI: all colours/fonts come from design.py tokens; components re-theme on <<AppearanceChanged>>; shared widgets (Tooltip, PlaceholderEntry, Dialog) in ui/widgets.py. Tk Vars must pass master= explicitly.

## Known gaps
- No tab drag-to-reorder; command palette focus-out close untested without a window manager.
- Debugger values are bounded repr snapshots (no lazy container expansion).
- Breakpoints set in an untitled tab are refused (status message) until first save.
- Switching project or interpreter restarts an idle shell, so its variables are lost (announced in the shell).
- A file name within about 10 bytes of the 255-byte limit cannot be moved to the trash.
- The pyflakes fallback is tested only against a mocked subprocess.
- The shell worker keeps the folder IdleNext was started from on `sys.path`, as `python` does.

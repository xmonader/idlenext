## Current State
- Done (2026-12-17): reliability audit, 25 of 27 items (file safety, shell, editor, debugger, live diagnostics, call tips, references list, interpreter choice, file tree operations); lint clean. Independent review done: nine reproduced defects, all fixed with tests.
- Done (2026-12-28): gaps against CPython IDLE closed: large-file plain mode, F5 runs the file in the shell (variables stay), Run with arguments, session-only font zoom, F1 shortcuts window, shell output squeezing, code context bar, Format menu, custom key bindings (Preferences > Keys). Two independent reviews; all 15 reproduced defects fixed with tests.
- Done (2026-12-30): completion fixed (late answers no longer dropped, names first then details, Jedi warmed up and now a normal dependency, popup after 3 letters and a pause, shell completion from the worker namespace without running user code); separate Run/Continue and Zen/Step into commands; Ctrl+Plus spelling, keypad and shell zoom, full F1 key list; faster Format paragraph; plain-mode triple quotes; squeeze by block size; early Ctrl+D kept; Run File refuses what python cannot decode; `##` uncomment. Independent review: 4 defects plus a double cursor move, all fixed with tests.
- Next: bring `fix/reliability` and `main` up to date, then use the app by hand for a while. Not reviewed yet: symbol browser, search in files, minimap, status bar, welcome screen, tab bar.
- Tests: `make test` runs 4 xdist workers, each with its own Xvfb (tests/xdisplay.py), about 5 minutes under load; `make test-serial` runs one process. Hook script limits are 900 s and the harness hook timeout is 960 s in ~/.claude/settings.json (it was 600, which let commits through untested).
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

- Keys: core/keymap.py is the one table of command ids, default keys and labels; settings["key_bindings"] stores only overrides. Widget key handlers call editor.yields_to_app so an app shortcut on the same key plus Ctrl/Alt wins.
- Run File restarts the shell worker and runs the file there as __main__, decoded as python would (PEP 263 cookie or UTF-8, else the SyntaxError python prints). Ctrl+D sends one EOF only to a pending stdin read (numbered reads); the worker owns its SIGINT handler and acts on it only while a command runs.
- Large files: core/large_file.py decides plain mode (over 1.5M chars, 30,000 lines or a 20,000-char line); re-decided after about 20,000 chars of edits.

## Known gaps
- No tab drag-to-reorder; command palette focus-out close untested without a window manager.
- Debugger values are bounded repr snapshots (no lazy container expansion).
- Breakpoints set in an untitled tab are refused (status message) until first save.
- Switching project or interpreter restarts an idle shell, so its variables are lost (announced in the shell). F5 also restarts it, as in IDLE.
- F5 and F11 have context rules: debugger meaning only during a debug session. Debug panel tooltips show default keys after rebinding.
- Format paragraph on 200,000 lines takes about 0.55 s (busy cursor). Plain mode miscolours a triple quote opened on an on-screen line over 2,000 chars.
- A line typed ahead of a read then Ctrl+D before the read is reported can lose the EOF. Pytest collects 12 fewer tests with an empty HOME (cause unknown).
- A file name within about 10 bytes of the 255-byte limit cannot be moved to the trash.
- The pyflakes fallback is tested only against a mocked subprocess.
- The shell worker keeps the folder IdleNext was started from on `sys.path`, as `python` does.

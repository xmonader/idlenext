## Current State
- Done (2026-11-16): two hardening rounds + independent review; 363 tests green on Python 3.10–3.14; `make lint` clean; CI workflow (3.10–3.14 under xvfb) added, not yet run on GitHub.
- Done (2026-11-16): UI/UX polish — design system (idlenext/ui/design.py), custom tab bar, welcome screen, restyled sidebars/status/shell/debug/dialogs, app icon; 478 tests.
- Next: push and confirm CI; manual exploratory session in the real app.

## Key Decisions
- Interpreter for user code: one owner, core/interpreters.py (resolve, child_env, validate), choice stored in Project.python_interpreter with settings["python_interpreter"] as global default, "auto" = project venv (.venv/venv/env with pyvenv.cfg) else IdleNext's Python. Resolving reads files only; an interpreter is run only for Run/shell/debug or after the user picks it. Jedi gets a venv's site-packages as added_sys_path, and environment_path only for a user-picked interpreter. Wiring lives in ui/interpreter_controller.py.
- User code never runs in the IDE process: shell REPL/Run File use child processes; debugger runs bdb in a child (`services/debugger/_child.py`, JSON-lines control pipes + separate stdin pipe fed by a writer thread). Reader-thread events are drained via a queue on the Tk thread.
- Debugger: runs to first breakpoint; Step Into with no session starts paused on entry (`stop_on_entry=True`).
- File I/O: `core/utils.atomic_write_text` everywhere; encoding/BOM/newline preserved per editor; open files identified by realpath.
- Jedi completion runs on one background worker; stale results dropped.
- Tk objects must be finalized on the main thread: `app.run()` collects after mainloop; tests disable auto-GC per module and collect at module end (tests/conftest.py).
- Regex Find/Replace uses Python `re` for both (consistent semantics, backrefs).
- Lint: project ruff config enforces bug-class rules only (E9,F,B,PLE).

- UI: all colours/fonts come from design.py tokens; components re-theme on <<AppearanceChanged>>; shared widgets (Tooltip, PlaceholderEntry, Dialog) in ui/widgets.py. Tk Vars must pass master= explicitly.

## Known gaps
- No tab drag-to-reorder; command palette focus-out close untested without a window manager.
- Debugger values are bounded repr snapshots (no lazy container expansion).
- Breakpoints set in an untitled tab are refused (status message) until first save.

## Current State
- Done (2026-11-16): two hardening rounds + independent review; 363 tests green on Python 3.10–3.14; `make lint` clean; CI workflow (3.10–3.14 under xvfb) added, not yet run on GitHub.
- Next: push and confirm CI; manual exploratory session in the real app.

## Key Decisions
- User code never runs in the IDE process: shell REPL/Run File use child processes; debugger runs bdb in a child (`services/debugger/_child.py`, JSON-lines control pipes + separate stdin pipe fed by a writer thread). Reader-thread events are drained via a queue on the Tk thread.
- Debugger: runs to first breakpoint; Step Into with no session starts paused on entry (`stop_on_entry=True`).
- File I/O: `core/utils.atomic_write_text` everywhere; encoding/BOM/newline preserved per editor; open files identified by realpath.
- Jedi completion runs on one background worker; stale results dropped.
- Tk objects must be finalized on the main thread: `app.run()` collects after mainloop; tests disable auto-GC per module and collect at module end (tests/conftest.py).
- Regex Find/Replace uses Python `re` for both (consistent semantics, backrefs).
- Lint: project ruff config enforces bug-class rules only (E9,F,B,PLE).

## Known gaps
- Debugger values are bounded repr snapshots (no lazy container expansion).
- Breakpoints set in an untitled tab are refused (status message) until first save.

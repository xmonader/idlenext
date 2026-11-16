## Current State
- Done (2026-11-16): hardening pass across all modules — 304 tests (from 105), `make lint` clean.
- Next: optional items under "Known gaps".

## Key Decisions
- User code never runs in the IDE process: shell REPL/Run File use child processes; debugger runs bdb in a child (`services/debugger/_child.py`, JSON-lines over pipes). Events arrive on reader threads; main_window drains a queue on the Tk thread.
- File I/O: `core/utils.atomic_write_text` (temp + fsync + os.replace) everywhere; encoding/BOM/newline style preserved per editor (`editor.file_encoding`, `editor.file_newline`).
- Lint: project ruff config enforces bug-class rules only (E9,F,B,PLE).

## Known gaps
- Debuggee stdin is /dev/null (`input()` raises EOFError); variable values are bounded repr snapshots, no lazy expansion.
- Jedi completion runs on the Tk thread (can stall on big files).
- Bracket matching scans whole doc per cursor move and ignores strings/comments.
- No "start debugging by stepping" entry point (debugger supports `stop_on_entry=True`).
- Symbol columns are UTF-8 byte offsets (off on non-ASCII lines for nested symbols).

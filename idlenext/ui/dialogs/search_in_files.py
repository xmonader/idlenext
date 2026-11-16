"""Search in files dialog for project-wide search."""

import fnmatch
import os
import re
import shutil
import tempfile
import tkinter as tk
from tkinter import ttk
from typing import Dict, Optional, Callable, List
from dataclasses import dataclass
import threading

from idlenext.ui import design
from idlenext.ui.widgets import Dialog, PlaceholderEntry, toggle_button


@dataclass
class SearchResult:
    """Represents a search result."""
    filepath: str
    line_num: int
    column: int
    line_text: str
    match_start: int
    match_end: int


MAX_RESULTS = 1000
MAX_FILE_SIZE = 5 * 1024 * 1024
SKIP_DIRS = frozenset(('__pycache__', 'node_modules', 'venv', '.venv', 'env', '.git'))


def build_search_regex(query: str, case_sensitive: bool, use_regex: bool,
                       whole_word: bool) -> "re.Pattern":
    """Compile the search pattern. Raises re.error on an invalid regex."""
    pattern = query if use_regex else re.escape(query)
    if whole_word:
        pattern = r'\b(?:' + pattern + r')\b'
    return re.compile(pattern, 0 if case_sensitive else re.IGNORECASE)


def build_file_matcher(file_filter: str) -> Callable[[str], bool]:
    """Return a predicate for comma-separated glob patterns (empty = all files)."""
    patterns = [p.strip() for p in file_filter.split(',') if p.strip()]
    if not patterns:
        return lambda name: True
    regexes = [re.compile(fnmatch.translate(p), re.IGNORECASE) for p in patterns]
    return lambda name: any(r.match(name) for r in regexes)


def _is_binary(filepath: str) -> bool:
    with open(filepath, 'rb') as f:
        return b'\0' in f.read(8192)


def search_files(root_path: str, regex, file_matcher: Callable[[str], bool],
                 cancel: Optional[threading.Event] = None):
    """Yield SearchResult for each match under root_path.

    Skips hidden/vendor directories, symlinked directories, binary files and
    files larger than MAX_FILE_SIZE. Unreadable files are skipped.
    """
    cancel = cancel or threading.Event()
    for root, dirs, files in os.walk(root_path, followlinks=False):
        if cancel.is_set():
            return
        dirs[:] = [d for d in dirs
                   if not d.startswith('.') and d not in SKIP_DIRS]
        for filename in files:
            if cancel.is_set():
                return
            if not file_matcher(filename):
                continue
            filepath = os.path.join(root, filename)
            try:
                if os.path.getsize(filepath) > MAX_FILE_SIZE or _is_binary(filepath):
                    continue
                with open(filepath, 'r', encoding='utf-8', errors='replace') as f:
                    for line_num, line in enumerate(f, 1):
                        if cancel.is_set():
                            return
                        for match in regex.finditer(line):
                            yield SearchResult(
                                filepath=filepath,
                                line_num=line_num,
                                column=match.start() + 1,
                                line_text=line.rstrip(),
                                match_start=match.start(),
                                match_end=match.end(),
                            )
            except OSError:
                continue


def replace_in_file(filepath: str, regex, replacement: str, use_regex: bool) -> int:
    """Replace matches in one file, line by line (as the search does).

    Preserves line endings, refuses undecodable files, and writes atomically.
    Returns the number of substitutions. Raises OSError, UnicodeDecodeError
    or re.error (bad replacement template) without modifying the file.
    """
    real = os.path.realpath(filepath)
    with open(real, 'r', encoding='utf-8', newline='') as f:
        content = f.read()

    total = 0
    out = []
    repl = replacement if use_regex else (lambda m: replacement)
    for line in content.splitlines(keepends=True):
        body = line.rstrip('\r\n')
        eol = line[len(body):]
        new_body, n = regex.subn(repl, body)
        total += n
        out.append(new_body + eol)
    if total == 0:
        return 0

    directory = os.path.dirname(real)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix='.idlenext-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as f:
            f.write(''.join(out))
        shutil.copymode(real, tmp)
        os.replace(tmp, real)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return total


class SearchInFilesDialog(Dialog):
    """Dialog for searching across all files in a project."""

    def __init__(self, parent, project_path: Optional[str] = None,
                 on_result_select: Optional[Callable[[str, int, int], None]] = None,
                 is_file_dirty: Optional[Callable[[str], Optional[bool]]] = None,
                 on_file_replaced: Optional[Callable[[str], None]] = None):
        """Initialize the search dialog.

        Args:
            parent: Parent window
            project_path: Root path to search in
            on_result_select: Callback (filepath, line, column) when result is selected
            is_file_dirty: Callback(filepath) -> None if the file is not open in
                an editor, else True when that editor has unsaved edits
            on_file_replaced: Callback(filepath) after a file was rewritten on
                disk, so an open (clean) editor can reload it
        """
        super().__init__(parent, "Search in Files", resizable=True)
        self.minsize(640, 420)

        self._project_path = project_path
        self._on_result_select = on_result_select
        self._is_file_dirty = is_file_dirty
        self._on_file_replaced = on_file_replaced
        self._results: List[SearchResult] = []
        self._row_results: Dict[int, int] = {}  # text line -> index into _results
        self._selected_line: Optional[int] = None
        self._search_thread: Optional[threading.Thread] = None
        self._cancel_event: Optional[threading.Event] = None
        # (key, regex, use_regex) of the search that produced self._results
        self._search_snapshot = None

        self._create_widgets()
        self._bind_events()
        self.add_buttons(("Search", self._do_search),
                         [("Replace all", self._do_replace_all)])
        self.search_btn = self.buttons["Search"]
        self.replace_btn = self.buttons["Replace all"]
        self.geometry("820x540")
        self.present(self.search_entry)

    def _create_widgets(self) -> None:
        """Create dialog widgets."""
        body = self.body
        pad = design.SP_2
        body.columnconfigure(1, weight=1)

        ttk.Label(body, text="Find", style="DialogMuted.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, design.SP_3), pady=(0, pad))
        self.search_var = tk.StringVar(master=self)
        self.search_entry = PlaceholderEntry(body, placeholder="Search text",
                                             textvariable=self.search_var)
        self.search_entry.grid(row=0, column=1, sticky="ew", pady=(0, pad))
        toggles = ttk.Frame(body, style="Dialog.TFrame")
        toggles.grid(row=0, column=2, sticky="e", padx=(pad, 0), pady=(0, pad))
        self.case_sensitive_var = tk.BooleanVar(master=self, value=False)
        self.whole_word_var = tk.BooleanVar(master=self, value=False)
        self.regex_var = tk.BooleanVar(master=self, value=False)
        for text, var, tip in (("Aa", self.case_sensitive_var, "Match case"),
                               ("ab", self.whole_word_var, "Whole word"),
                               (".*", self.regex_var, "Regular expression")):
            toggle_button(toggles, text, var, tip).pack(side="left", padx=(0, 2))

        ttk.Label(body, text="Replace", style="DialogMuted.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, design.SP_3), pady=(0, pad))
        self.replace_var = tk.StringVar(master=self)
        self.replace_entry = PlaceholderEntry(body, placeholder="Replacement",
                                              textvariable=self.replace_var)
        self.replace_entry.grid(row=1, column=1, sticky="ew", pady=(0, pad))

        files = ttk.Frame(body, style="Dialog.TFrame")
        files.grid(row=1, column=2, sticky="e", padx=(pad, 0), pady=(0, pad))
        ttk.Label(files, text="In", style="DialogMuted.TLabel").pack(side="left",
                                                                    padx=(0, design.SP_1))
        self.file_filter_var = tk.StringVar(master=self, value="*.py")
        self.file_filter_entry = ttk.Entry(files, textvariable=self.file_filter_var, width=10)
        self.file_filter_entry.pack(side="left")

        self.status_var = tk.StringVar(master=self, value="Enter a search term and press Enter")
        self.status_label = ttk.Label(body, textvariable=self.status_var,
                                      style="DialogSmall.TLabel", anchor="w")
        self.status_label.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(0, pad))

        # Results: a Text so file paths, line numbers and matches can be styled apart
        frame = tk.Frame(body, borderwidth=0)
        frame.grid(row=3, column=0, columnspan=3, sticky="nsew")
        self._results_frame = frame
        body.rowconfigure(3, weight=1)
        inner = ttk.Frame(frame, style="Dialog.TFrame")
        inner.pack(fill="both", expand=True, padx=1, pady=1)
        self.results = tk.Text(inner, wrap="none", cursor="arrow", borderwidth=0,
                               highlightthickness=0, insertwidth=0, exportselection=False,
                               font=design.font(self, "code_small"), state="disabled",
                               spacing1=2, spacing3=2, padx=design.SP_2, pady=design.SP_1)
        v_scroll = ttk.Scrollbar(inner, orient="vertical", command=self.results.yview)
        self.results.configure(yscrollcommand=v_scroll.set)
        v_scroll.pack(side="right", fill="y")
        self.results.pack(side="left", fill="both", expand=True)
        self._apply_colors()

    def _apply_colors(self) -> None:
        super()._apply_colors()
        if not hasattr(self, "results"):
            return  # called by Dialog.__init__ before the widgets exist
        t = design.current(self)
        self._results_frame.configure(background=t["border"])
        r = self.results
        r.configure(background=t["input_bg"], foreground=t["text"])
        r.tag_configure("file", foreground=t["text_muted"], font=design.font(self, "ui_medium"),
                        spacing1=design.SP_2)
        r.tag_configure("lineno", foreground=t["text_muted"], font=design.font(self, "code_small"))
        r.tag_configure("snippet", foreground=t["text"], font=design.font(self, "code_small"))
        r.tag_configure("hit", background=t["accent_subtle"], foreground=t["accent_text"])
        r.tag_configure("selected", background=t["selection_bg"], foreground=t["selection_fg"])
        r.tag_raise("hit")
        r.tag_raise("selected")

    def _bind_events(self) -> None:
        """Bind events."""
        self.results.bind("<Button-1>", self._on_result_click)
        self.results.bind("<Double-1>", self._on_result_double_click)
        self.results.bind("<Return>", self._on_result_double_click)
        self.results.bind("<Up>", lambda e: self._step(-1))
        self.results.bind("<Down>", lambda e: self._step(1))
        self.search_entry.bind("<Down>", lambda e: self._focus_results())

    def _set_status(self, text: str, error: bool = False) -> None:
        self.status_var.set(text)
        self.status_label.configure(style="DialogError.TLabel" if error else "DialogSmall.TLabel")

    def set_project_path(self, path: str) -> None:
        """Set the project path to search in."""
        self._project_path = path

    def destroy(self) -> None:
        """Stop any running search before tearing down the window."""
        if self._cancel_event is not None:
            self._cancel_event.set()
        super().destroy()

    def _search_key(self) -> tuple:
        """The query and options that define a search."""
        return (self.search_var.get(), self.case_sensitive_var.get(),
                self.regex_var.get(), self.whole_word_var.get(),
                self.file_filter_var.get())

    def _do_search(self) -> None:
        """Execute the search."""
        query = self.search_var.get()
        if not query:
            return

        if not self._project_path:
            self._set_status("No project folder open", error=True)
            return

        try:
            regex = build_search_regex(query, self.case_sensitive_var.get(),
                                       self.regex_var.get(), self.whole_word_var.get())
        except re.error as e:
            self._set_status(f"Invalid regex pattern: {e}", error=True)
            return

        file_matcher = build_file_matcher(self.file_filter_var.get())

        # Cancel any running search; it owns its own event so it can never
        # be revived by the flag reset below.
        if self._cancel_event is not None:
            self._cancel_event.set()

        cancel = threading.Event()
        self._cancel_event = cancel
        results: List[SearchResult] = []
        self._results = results
        self._search_snapshot = (self._search_key(), regex, self.regex_var.get())
        self._clear_results()
        self._set_status("Searching\u2026")
        self.search_btn.configure(state="disabled")

        # Run search in background thread (no Tk access inside the worker)
        self._search_thread = threading.Thread(
            target=self._search_worker,
            args=(self._project_path, regex, file_matcher, results, cancel),
            daemon=True)
        self._search_thread.start()

        self._poll_results(self._search_thread, results)

    @staticmethod
    def _search_worker(root_path: str, regex, file_matcher, results: list,
                       cancel: threading.Event) -> None:
        """Worker thread for searching files."""
        for result in search_files(root_path, regex, file_matcher, cancel):
            results.append(result)
            if len(results) >= MAX_RESULTS:
                cancel.set()
                break

    def _poll_results(self, thread: threading.Thread, results: list) -> None:
        """Poll for search results and update UI."""
        if thread is not self._search_thread:
            return  # superseded by a newer search
        if thread.is_alive():
            self._set_status(f"Searching\u2026 {len(results)} results found")
            self.after(100, self._poll_results, thread, results)
        else:
            self._display_results()
            self.search_btn.configure(state="normal")

    def _display_results(self) -> None:
        """Render results grouped by file."""
        r = self.results
        r.configure(state="normal")
        r.delete("1.0", "end")
        self._row_results = {}
        self._selected_line = None
        last_path = None
        counts: Dict[str, int] = {}
        for res in self._results:
            counts[res.filepath] = counts.get(res.filepath, 0) + 1
        for i, result in enumerate(self._results):
            if result.filepath != last_path:
                last_path = result.filepath
                rel_path = os.path.relpath(result.filepath, self._project_path)
                n = counts[result.filepath]
                r.insert("end", f"{rel_path}  ({n})\n", "file")
            line_idx = int(r.index("end-1c").split(".")[0])
            self._row_results[line_idx] = i
            r.insert("end", f"{result.line_num:>5}  ", "lineno")
            text = result.line_text
            lead = len(text) - len(text.lstrip())
            shown = text.strip()
            start = len("%5d  " % result.line_num)
            clipped = shown[:200] + ("…" if len(shown) > 200 else "")
            r.insert("end", clipped + "\n", "snippet")
            ms, me = result.match_start - lead, result.match_end - lead
            if 0 <= ms < me <= len(shown) and ms < 200:
                r.tag_add("hit", f"{line_idx}.{start + ms}", f"{line_idx}.{start + min(me, 200)}")
        r.configure(state="disabled")

        count = len(self._results)
        if count >= MAX_RESULTS:
            self._set_status(f"Found {count}+ results (limited)")
        else:
            self._set_status(f"Found {count} results")
        if self._results:
            self._select_line(min(self._row_results))
            self.results.yview_moveto(0)  # keep the first file header in view

    def _clear_results(self) -> None:
        self.results.configure(state="normal")
        self.results.delete("1.0", "end")
        self.results.configure(state="disabled")
        self._row_results = {}
        self._selected_line = None

    # -- result list interaction ---------------------------------------------
    def _select_line(self, line: int) -> None:
        r = self.results
        r.tag_remove("selected", "1.0", "end")
        self._selected_line = line
        r.tag_add("selected", f"{line}.0", f"{line}.end+1c")
        r.see(f"{line}.0")

    def _step(self, delta: int) -> str:
        lines = sorted(self._row_results)
        if not lines:
            return "break"
        cur = self._selected_line
        pos = lines.index(cur) if cur in self._row_results else (-1 if delta > 0 else len(lines))
        self._select_line(lines[max(0, min(len(lines) - 1, pos + delta))])
        return "break"

    def _focus_results(self) -> str:
        if self._row_results:
            self.results.focus_set()
        return "break"

    def _on_result_click(self, event) -> str:
        line = int(self.results.index(f"@{event.x},{event.y}").split(".")[0])
        if line in self._row_results:
            self._select_line(line)
        self.results.focus_set()
        return "break"

    def _on_result_double_click(self, event=None) -> str:
        """Open the selected result."""
        idx = self._row_results.get(self._selected_line)
        if idx is not None and 0 <= idx < len(self._results):
            result = self._results[idx]
            if self._on_result_select:
                self._on_result_select(result.filepath, result.line_num, result.column)
        return "break"

    def _do_replace_all(self) -> None:
        """Replace all occurrences in all files."""
        if not self._results:
            self._set_status("No search results to replace")
            return

        replace_text = self.replace_var.get()
        snapshot = self._search_snapshot
        if snapshot is None or snapshot[0] != self._search_key():
            self._set_status(
                "Search settings changed since the last search: search again before Replace All",
                error=True)
            return
        _, regex, use_regex = snapshot

        # Group results by file
        files_to_modify = {}
        for result in self._results:
            files_to_modify.setdefault(result.filepath, []).append(result)

        # Never overwrite a file whose open editor holds unsaved edits
        skipped_dirty = []
        if self._is_file_dirty:
            for filepath in list(files_to_modify):
                if self._is_file_dirty(filepath):
                    skipped_dirty.append(filepath)
                    del files_to_modify[filepath]
        if not files_to_modify:
            self._set_status("Nothing replaced: all matching files have unsaved changes", error=True)
            import tkinter.messagebox as messagebox
            messagebox.showwarning(
                "Replace skipped",
                "These files have unsaved changes in the editor:\n"
                + "\n".join(skipped_dirty[:15]), parent=self)
            return

        file_count = len(files_to_modify)
        result_count = sum(len(r) for r in files_to_modify.values())
        limited = " (results were limited; other matches may exist)" \
            if result_count >= MAX_RESULTS else ""

        import tkinter.messagebox as messagebox
        if not messagebox.askyesno(
                "Confirm Replace",
                f"Replace {result_count} occurrences in {file_count} files?{limited}\n"
                "This cannot be undone.", parent=self):
            return

        replaced_count = 0
        failed = []
        for filepath in files_to_modify:
            try:
                replaced_count += replace_in_file(filepath, regex, replace_text, use_regex)
                if self._on_file_replaced:
                    self._on_file_replaced(filepath)
            except (OSError, UnicodeDecodeError, re.error) as e:
                failed.append(f"{os.path.basename(filepath)}: {e}")

        msg = f"Replaced {replaced_count} occurrences in {file_count} files"
        if failed:
            msg += f" ({len(failed)} failed)"
            messagebox.showwarning("Replace failed for some files",
                                   "\n".join(failed[:15]), parent=self)
        if skipped_dirty:
            msg += f" ({len(skipped_dirty)} skipped: unsaved changes)"
            messagebox.showwarning(
                "Skipped files with unsaved changes",
                "Save or discard changes in these files, then replace again:\n"
                + "\n".join(skipped_dirty[:15]), parent=self)
        self._set_status(msg)

        # Re-run search to update results
        self._do_search()

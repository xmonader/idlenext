"""Search in files dialog for project-wide search."""

import fnmatch
import os
import re
import shutil
import tempfile
import tkinter as tk
from tkinter import ttk
from typing import Optional, Callable, List
from dataclasses import dataclass
import threading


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


class SearchInFilesDialog(tk.Toplevel):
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
        super().__init__(parent)

        self.title("Search in Files")
        self.geometry("800x500")
        self.transient(parent)

        self._project_path = project_path
        self._on_result_select = on_result_select
        self._is_file_dirty = is_file_dirty
        self._on_file_replaced = on_file_replaced
        self._results: List[SearchResult] = []
        self._search_thread: Optional[threading.Thread] = None
        self._cancel_event: Optional[threading.Event] = None
        # (key, regex, use_regex) of the search that produced self._results
        self._search_snapshot = None

        self._create_widgets()
        self._bind_events()

        # Center on parent
        self.update_idletasks()
        x = parent.winfo_x() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_y() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{x}+{y}")

        self.search_entry.focus_set()

    def _create_widgets(self) -> None:
        """Create dialog widgets."""
        main_frame = ttk.Frame(self, padding=10)
        main_frame.pack(fill="both", expand=True)

        # Search input row
        search_frame = ttk.Frame(main_frame)
        search_frame.pack(fill="x", pady=(0, 10))

        ttk.Label(search_frame, text="Search:").pack(side="left")
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(search_frame, textvariable=self.search_var, width=50)
        self.search_entry.pack(side="left", padx=(5, 10), fill="x", expand=True)

        self.search_btn = ttk.Button(search_frame, text="Search", command=self._do_search)
        self.search_btn.pack(side="left")

        # Options row
        options_frame = ttk.Frame(main_frame)
        options_frame.pack(fill="x", pady=(0, 10))

        self.case_sensitive_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(options_frame, text="Case sensitive",
                        variable=self.case_sensitive_var).pack(side="left")

        self.regex_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(options_frame, text="Regex",
                        variable=self.regex_var).pack(side="left", padx=(10, 0))

        self.whole_word_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(options_frame, text="Whole word",
                        variable=self.whole_word_var).pack(side="left", padx=(10, 0))

        # File filter
        ttk.Label(options_frame, text="Files:").pack(side="left", padx=(20, 5))
        self.file_filter_var = tk.StringVar(value="*.py")
        self.file_filter_entry = ttk.Entry(options_frame, textvariable=self.file_filter_var, width=15)
        self.file_filter_entry.pack(side="left")

        # Replace row
        replace_frame = ttk.Frame(main_frame)
        replace_frame.pack(fill="x", pady=(0, 10))

        ttk.Label(replace_frame, text="Replace:").pack(side="left")
        self.replace_var = tk.StringVar()
        self.replace_entry = ttk.Entry(replace_frame, textvariable=self.replace_var, width=50)
        self.replace_entry.pack(side="left", padx=(5, 10), fill="x", expand=True)

        self.replace_btn = ttk.Button(replace_frame, text="Replace All", command=self._do_replace_all)
        self.replace_btn.pack(side="left")

        # Status
        self.status_var = tk.StringVar(value="Enter search term and press Search")
        ttk.Label(main_frame, textvariable=self.status_var).pack(fill="x")

        # Results list
        results_frame = ttk.Frame(main_frame)
        results_frame.pack(fill="both", expand=True, pady=(10, 0))

        # Treeview for results
        columns = ("file", "line", "text")
        self.results_tree = ttk.Treeview(results_frame, columns=columns, show="headings",
                                          selectmode="browse")
        self.results_tree.heading("file", text="File")
        self.results_tree.heading("line", text="Line")
        self.results_tree.heading("text", text="Text")

        self.results_tree.column("file", width=200)
        self.results_tree.column("line", width=50)
        self.results_tree.column("text", width=500)

        # Scrollbars
        v_scroll = ttk.Scrollbar(results_frame, orient="vertical", command=self.results_tree.yview)
        h_scroll = ttk.Scrollbar(results_frame, orient="horizontal", command=self.results_tree.xview)
        self.results_tree.configure(yscrollcommand=v_scroll.set, xscrollcommand=h_scroll.set)

        self.results_tree.grid(row=0, column=0, sticky="nsew")
        v_scroll.grid(row=0, column=1, sticky="ns")
        h_scroll.grid(row=1, column=0, sticky="ew")

        results_frame.grid_rowconfigure(0, weight=1)
        results_frame.grid_columnconfigure(0, weight=1)

    def _bind_events(self) -> None:
        """Bind events."""
        self.search_entry.bind("<Return>", lambda e: self._do_search())
        self.results_tree.bind("<Double-1>", self._on_result_double_click)
        self.results_tree.bind("<Return>", self._on_result_double_click)
        self.bind("<Escape>", lambda e: self.destroy())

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
            self.status_var.set("No project folder open")
            return

        try:
            regex = build_search_regex(query, self.case_sensitive_var.get(),
                                       self.regex_var.get(), self.whole_word_var.get())
        except re.error as e:
            self.status_var.set(f"Invalid regex pattern: {e}")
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
        self.results_tree.delete(*self.results_tree.get_children())
        self.status_var.set("Searching...")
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
            self.status_var.set(f"Searching... {len(results)} results found")
            self.after(100, self._poll_results, thread, results)
        else:
            self._display_results()
            self.search_btn.configure(state="normal")

    def _display_results(self) -> None:
        """Display search results in the tree."""
        self.results_tree.delete(*self.results_tree.get_children())

        for i, result in enumerate(self._results):
            # Make path relative to project
            rel_path = os.path.relpath(result.filepath, self._project_path)

            # Truncate line text if too long
            line_text = result.line_text
            if len(line_text) > 200:
                line_text = line_text[:200] + "..."

            self.results_tree.insert("", "end", iid=str(i),
                                      values=(rel_path, result.line_num, line_text))

        count = len(self._results)
        if count >= MAX_RESULTS:
            self.status_var.set(f"Found {count}+ results (limited)")
        else:
            self.status_var.set(f"Found {count} results")

    def _on_result_double_click(self, event) -> None:
        """Handle double-click on a result."""
        selection = self.results_tree.selection()
        if not selection:
            return

        idx = int(selection[0])
        if 0 <= idx < len(self._results):
            result = self._results[idx]
            if result and self._on_result_select:
                self._on_result_select(result.filepath, result.line_num, result.column)

    def _do_replace_all(self) -> None:
        """Replace all occurrences in all files."""
        if not self._results:
            self.status_var.set("No search results to replace")
            return

        replace_text = self.replace_var.get()
        snapshot = self._search_snapshot
        if snapshot is None or snapshot[0] != self._search_key():
            self.status_var.set(
                "Search settings changed since the last search: search again before Replace All")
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
            self.status_var.set("Nothing replaced: all matching files have unsaved changes")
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
        self.status_var.set(msg)

        # Re-run search to update results
        self._do_search()

"""Search in files dialog for project-wide search."""

import os
import re
import tkinter as tk
from tkinter import ttk
from typing import Optional, Callable, List, Tuple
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


class SearchInFilesDialog(tk.Toplevel):
    """Dialog for searching across all files in a project."""

    def __init__(self, parent, project_path: Optional[str] = None,
                 on_result_select: Optional[Callable[[str, int, int], None]] = None):
        """Initialize the search dialog.

        Args:
            parent: Parent window
            project_path: Root path to search in
            on_result_select: Callback (filepath, line, column) when result is selected
        """
        super().__init__(parent)

        self.title("Search in Files")
        self.geometry("800x500")
        self.transient(parent)

        self._project_path = project_path
        self._on_result_select = on_result_select
        self._results: List[SearchResult] = []
        self._search_thread: Optional[threading.Thread] = None
        self._cancel_search = False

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

    def _do_search(self) -> None:
        """Execute the search."""
        query = self.search_var.get()
        if not query:
            return

        if not self._project_path:
            self.status_var.set("No project folder open")
            return

        # Cancel any running search
        self._cancel_search = True
        if self._search_thread and self._search_thread.is_alive():
            self._search_thread.join(timeout=0.5)

        self._cancel_search = False
        self._results = []
        self.results_tree.delete(*self.results_tree.get_children())
        self.status_var.set("Searching...")
        self.search_btn.configure(state="disabled")

        # Run search in background thread
        self._search_thread = threading.Thread(target=self._search_worker, args=(query,))
        self._search_thread.start()

        # Poll for results
        self._poll_results()

    def _search_worker(self, query: str) -> None:
        """Worker thread for searching files."""
        case_sensitive = self.case_sensitive_var.get()
        use_regex = self.regex_var.get()
        whole_word = self.whole_word_var.get()
        file_pattern = self.file_filter_var.get()

        # Build regex pattern
        if use_regex:
            pattern = query
        else:
            pattern = re.escape(query)

        if whole_word:
            pattern = r'\b' + pattern + r'\b'

        flags = 0 if case_sensitive else re.IGNORECASE

        try:
            regex = re.compile(pattern, flags)
        except re.error as e:
            self._results.append(None)  # Signal error
            return

        # Convert file pattern to regex
        file_patterns = [p.strip() for p in file_pattern.split(',')]
        file_regexes = []
        for fp in file_patterns:
            fp_regex = fp.replace('.', r'\.').replace('*', '.*').replace('?', '.')
            file_regexes.append(re.compile(fp_regex + '$', re.IGNORECASE))

        # Walk the project directory
        for root, dirs, files in os.walk(self._project_path):
            if self._cancel_search:
                break

            # Skip hidden and common non-code directories
            dirs[:] = [d for d in dirs if not d.startswith('.') and d not in
                       ('__pycache__', 'node_modules', 'venv', '.venv', 'env', '.git')]

            for filename in files:
                if self._cancel_search:
                    break

                # Check file pattern
                if not any(fr.match(filename) for fr in file_regexes):
                    continue

                filepath = os.path.join(root, filename)

                try:
                    with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
                        for line_num, line in enumerate(f, 1):
                            if self._cancel_search:
                                break

                            for match in regex.finditer(line):
                                result = SearchResult(
                                    filepath=filepath,
                                    line_num=line_num,
                                    column=match.start() + 1,
                                    line_text=line.rstrip(),
                                    match_start=match.start(),
                                    match_end=match.end(),
                                )
                                self._results.append(result)

                                # Limit results
                                if len(self._results) >= 1000:
                                    self._cancel_search = True
                                    break
                except (IOError, OSError):
                    continue

    def _poll_results(self) -> None:
        """Poll for search results and update UI."""
        if self._search_thread and self._search_thread.is_alive():
            # Update count while searching
            count = len(self._results)
            self.status_var.set(f"Searching... {count} results found")
            self.after(100, self._poll_results)
        else:
            # Search complete
            self._display_results()
            self.search_btn.configure(state="normal")

    def _display_results(self) -> None:
        """Display search results in the tree."""
        self.results_tree.delete(*self.results_tree.get_children())

        for i, result in enumerate(self._results):
            if result is None:
                self.status_var.set("Invalid regex pattern")
                return

            # Make path relative to project
            rel_path = os.path.relpath(result.filepath, self._project_path)

            # Truncate line text if too long
            line_text = result.line_text
            if len(line_text) > 200:
                line_text = line_text[:200] + "..."

            self.results_tree.insert("", "end", iid=str(i),
                                      values=(rel_path, result.line_num, line_text))

        count = len(self._results)
        if count >= 1000:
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
        query = self.search_var.get()

        if not query:
            return

        # Build pattern
        case_sensitive = self.case_sensitive_var.get()
        use_regex = self.regex_var.get()
        whole_word = self.whole_word_var.get()

        if use_regex:
            pattern = query
        else:
            pattern = re.escape(query)

        if whole_word:
            pattern = r'\b' + pattern + r'\b'

        flags = 0 if case_sensitive else re.IGNORECASE

        try:
            regex = re.compile(pattern, flags)
        except re.error:
            self.status_var.set("Invalid regex pattern")
            return

        # Group results by file
        files_to_modify = {}
        for result in self._results:
            if result:
                if result.filepath not in files_to_modify:
                    files_to_modify[result.filepath] = []
                files_to_modify[result.filepath].append(result)

        # Confirm
        file_count = len(files_to_modify)
        result_count = len(self._results)

        import tkinter.messagebox as messagebox
        if not messagebox.askyesno("Confirm Replace",
                                    f"Replace {result_count} occurrences in {file_count} files?"):
            return

        # Perform replacements
        replaced_count = 0
        for filepath, results in files_to_modify.items():
            try:
                with open(filepath, 'r', encoding='utf-8') as f:
                    content = f.read()

                new_content = regex.sub(replace_text, content)

                if new_content != content:
                    with open(filepath, 'w', encoding='utf-8') as f:
                        f.write(new_content)
                    replaced_count += len(results)

            except (IOError, OSError) as e:
                continue

        self.status_var.set(f"Replaced {replaced_count} occurrences in {file_count} files")

        # Re-run search to update results
        self._do_search()

"""Regex tester dialog."""

import json
import re
import subprocess
import sys
import tkinter as tk
from tkinter import ttk
from typing import Optional, List

from idlenext.services.syntax.themes import Theme, get_theme


MAX_MATCHES = 1000
MATCH_TIMEOUT = 2.0

_CHILD = r"""
import json, re, sys
d = json.load(sys.stdin)
rx = re.compile(d["pattern"], d["flags"])
names = {i: n for n, i in rx.groupindex.items()}
out = []
for m in rx.finditer(d["text"]):
    out.append({"start": m.start(), "end": m.end(),
                "groups": [[0, "(full match)", m.group(0)]] +
                          [[i, names.get(i, ""), g] for i, g in enumerate(m.groups(), 1)]})
    if len(out) >= d["max"]:
        break
json.dump(out, sys.stdout)
"""


class RegexTimeout(Exception):
    """The pattern took too long to evaluate (likely catastrophic backtracking)."""


def evaluate_regex(pattern: str, flags: int, text: str,
                   timeout: float = MATCH_TIMEOUT, max_matches: int = MAX_MATCHES) -> list:
    """Run finditer in a child process so a runaway pattern can be killed.

    Returns a list of {"start", "end", "groups": [[index, name, value|None], ...]}.
    Raises re.error for an invalid pattern and RegexTimeout on timeout.
    """
    re.compile(pattern, flags)  # surfaces re.error in-process
    payload = json.dumps({"pattern": pattern, "flags": int(flags), "text": text,
                          "max": max_matches})
    try:
        proc = subprocess.run([sys.executable, "-I", "-c", _CHILD], input=payload,
                              capture_output=True, text=True, encoding="utf-8",
                              timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise RegexTimeout(f"Timed out after {timeout:g}s (catastrophic backtracking?)") from e
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip().splitlines()[-1] if proc.stderr.strip()
                           else f"regex worker exited with {proc.returncode}")
    return json.loads(proc.stdout)


class RegexTesterDialog(tk.Toplevel):
    """Interactive regex testing dialog."""

    def __init__(self, parent, theme: Optional[Theme] = None):
        """Initialize the regex tester.

        Args:
            parent: Parent window
            theme: Optional theme for colors
        """
        super().__init__(parent)

        self.title("Regex Tester")
        self.transient(parent)
        self.geometry("700x500")
        self.minsize(500, 400)

        self._theme = theme or get_theme("light")
        self._matches: List[dict] = []
        self._test_pending = None

        self._create_widgets()
        self._bind_events()

        # Center on parent
        self.update_idletasks()
        x = parent.winfo_x() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_y() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{x}+{y}")

        self.bind("<Escape>", lambda e: self.destroy())

    def _create_widgets(self) -> None:
        """Create dialog widgets."""
        main_frame = ttk.Frame(self, padding=10)
        main_frame.pack(fill="both", expand=True)

        # Pattern frame
        pattern_frame = ttk.LabelFrame(main_frame, text="Pattern", padding=5)
        pattern_frame.pack(fill="x", pady=(0, 10))

        self.pattern_var = tk.StringVar()
        self.pattern_entry = ttk.Entry(pattern_frame, textvariable=self.pattern_var,
                                        font=("Monospace", 11))
        self.pattern_entry.pack(fill="x", pady=(0, 5))

        # Flags frame
        flags_frame = ttk.Frame(pattern_frame)
        flags_frame.pack(fill="x")

        self.ignore_case_var = tk.BooleanVar()
        ttk.Checkbutton(flags_frame, text="Ignore Case (re.I)",
                        variable=self.ignore_case_var).pack(side="left", padx=5)

        self.multiline_var = tk.BooleanVar()
        ttk.Checkbutton(flags_frame, text="Multiline (re.M)",
                        variable=self.multiline_var).pack(side="left", padx=5)

        self.dotall_var = tk.BooleanVar()
        ttk.Checkbutton(flags_frame, text="Dot All (re.S)",
                        variable=self.dotall_var).pack(side="left", padx=5)

        self.verbose_var = tk.BooleanVar()
        ttk.Checkbutton(flags_frame, text="Verbose (re.X)",
                        variable=self.verbose_var).pack(side="left", padx=5)

        # Test string frame
        test_frame = ttk.LabelFrame(main_frame, text="Test String", padding=5)
        test_frame.pack(fill="both", expand=True, pady=(0, 10))

        text_container = ttk.Frame(test_frame)
        text_container.pack(fill="both", expand=True)

        self.test_text = tk.Text(
            text_container,
            font=("Monospace", 11),
            wrap="word",
            height=8,
        )
        scrollbar = ttk.Scrollbar(text_container, orient="vertical",
                                   command=self.test_text.yview)
        self.test_text.configure(yscrollcommand=scrollbar.set)
        self.test_text.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        # Configure tags for highlighting
        self.test_text.tag_configure("match", background="#90EE90")
        self.test_text.tag_configure("group1", background="#FFB6C1")
        self.test_text.tag_configure("group2", background="#87CEEB")
        self.test_text.tag_configure("group3", background="#DDA0DD")
        self.test_text.tag_configure("current", background="#FFD700")

        # Results frame
        results_frame = ttk.LabelFrame(main_frame, text="Results", padding=5)
        results_frame.pack(fill="both", expand=True)

        # Results notebook with matches and groups tabs
        self.results_notebook = ttk.Notebook(results_frame)
        self.results_notebook.pack(fill="both", expand=True)

        # Matches tab
        matches_frame = ttk.Frame(self.results_notebook)
        self.results_notebook.add(matches_frame, text="Matches")

        self.matches_tree = ttk.Treeview(
            matches_frame,
            columns=("start", "end", "match"),
            show="headings",
            height=5
        )
        self.matches_tree.heading("start", text="Start")
        self.matches_tree.heading("end", text="End")
        self.matches_tree.heading("match", text="Match")
        self.matches_tree.column("start", width=60)
        self.matches_tree.column("end", width=60)
        self.matches_tree.column("match", width=400)

        matches_scroll = ttk.Scrollbar(matches_frame, orient="vertical",
                                        command=self.matches_tree.yview)
        self.matches_tree.configure(yscrollcommand=matches_scroll.set)
        self.matches_tree.pack(side="left", fill="both", expand=True)
        matches_scroll.pack(side="right", fill="y")

        # Groups tab
        groups_frame = ttk.Frame(self.results_notebook)
        self.results_notebook.add(groups_frame, text="Groups")

        self.groups_tree = ttk.Treeview(
            groups_frame,
            columns=("group", "name", "value"),
            show="headings",
            height=5
        )
        self.groups_tree.heading("group", text="Group #")
        self.groups_tree.heading("name", text="Name")
        self.groups_tree.heading("value", text="Value")
        self.groups_tree.column("group", width=60)
        self.groups_tree.column("name", width=100)
        self.groups_tree.column("value", width=300)

        groups_scroll = ttk.Scrollbar(groups_frame, orient="vertical",
                                       command=self.groups_tree.yview)
        self.groups_tree.configure(yscrollcommand=groups_scroll.set)
        self.groups_tree.pack(side="left", fill="both", expand=True)
        groups_scroll.pack(side="right", fill="y")

        # Status/Error frame
        self.status_var = tk.StringVar(value="Enter a pattern and test string")
        self.status_label = ttk.Label(main_frame, textvariable=self.status_var,
                                       font=("Sans", 9))
        self.status_label.pack(fill="x", pady=(5, 0))

        # Buttons
        buttons_frame = ttk.Frame(main_frame)
        buttons_frame.pack(fill="x", pady=(10, 0))

        ttk.Button(buttons_frame, text="Test", command=self._run_test).pack(side="left", padx=5)
        ttk.Button(buttons_frame, text="Clear", command=self._clear).pack(side="left", padx=5)
        ttk.Button(buttons_frame, text="Copy Pattern",
                   command=self._copy_pattern).pack(side="left", padx=5)

        # Quick reference
        ttk.Button(buttons_frame, text="Quick Reference",
                   command=self._show_reference).pack(side="right", padx=5)
        ttk.Button(buttons_frame, text="Close",
                   command=self.destroy).pack(side="right", padx=5)

    def _bind_events(self) -> None:
        """Bind events."""
        self.pattern_var.trace_add("write", lambda *args: self._schedule_test())
        self.test_text.bind("<KeyRelease>", lambda e: self._schedule_test())
        self.ignore_case_var.trace_add("write", lambda *args: self._run_test())
        self.multiline_var.trace_add("write", lambda *args: self._run_test())
        self.dotall_var.trace_add("write", lambda *args: self._run_test())
        self.verbose_var.trace_add("write", lambda *args: self._run_test())

        self.matches_tree.bind("<<TreeviewSelect>>", self._on_match_select)
        self.pattern_entry.bind("<Return>", lambda e: self._run_test())

    def destroy(self) -> None:
        """Cancel the pending debounced test before the widgets go away."""
        if self._test_pending:
            try:
                self.after_cancel(self._test_pending)
            except tk.TclError:
                pass
            self._test_pending = None
        super().destroy()

    def _schedule_test(self) -> None:
        """Schedule a test with debouncing."""
        if self._test_pending:
            self.after_cancel(self._test_pending)
        self._test_pending = self.after(300, self._run_test_debounced)

    def _run_test_debounced(self) -> None:
        self._test_pending = None
        self._run_test()

    def _get_flags(self) -> int:
        """Get regex flags from checkboxes."""
        flags = 0
        if self.ignore_case_var.get():
            flags |= re.IGNORECASE
        if self.multiline_var.get():
            flags |= re.MULTILINE
        if self.dotall_var.get():
            flags |= re.DOTALL
        if self.verbose_var.get():
            flags |= re.VERBOSE
        return flags

    def _run_test(self) -> None:
        """Run the regex test."""
        pattern = self.pattern_var.get()
        test_string = self.test_text.get("1.0", "end-1c")

        # Clear previous results
        self.test_text.tag_remove("match", "1.0", "end")
        self.test_text.tag_remove("group1", "1.0", "end")
        self.test_text.tag_remove("group2", "1.0", "end")
        self.test_text.tag_remove("group3", "1.0", "end")
        self.test_text.tag_remove("current", "1.0", "end")
        self.matches_tree.delete(*self.matches_tree.get_children())
        self.groups_tree.delete(*self.groups_tree.get_children())
        self._matches = []

        if not pattern:
            self.status_var.set("Enter a pattern")
            return

        try:
            matches = evaluate_regex(pattern, self._get_flags(), test_string)
        except re.error as e:
            self.status_var.set(f"Error: {e}")
            return
        except RegexTimeout as e:
            self.status_var.set(f"Error: {e}")
            return
        except (RuntimeError, OSError, ValueError) as e:
            self.status_var.set(f"Error: {e}")
            return

        if not matches:
            self.status_var.set("No matches found")
            return

        limited = "+" if len(matches) >= MAX_MATCHES else ""
        self.status_var.set(f"Found {len(matches)}{limited} match(es)")

        # Highlight matches and populate tree
        for m in matches:
            start, end = m["start"], m["end"]
            self._matches.append(m)
            self.test_text.tag_add("match", f"1.0+{start}c", f"1.0+{end}c")
            self.matches_tree.insert("", "end",
                                     values=(start, end, repr(m["groups"][0][2])))

        self._show_groups(matches[0])

    def _show_groups(self, match: dict) -> None:
        """Show groups for a match dict from evaluate_regex."""
        self.groups_tree.delete(*self.groups_tree.get_children())
        for idx, name, value in match["groups"]:
            self.groups_tree.insert("", "end", values=(idx, name, "None" if value is None else repr(value)))

    def _on_match_select(self, event) -> None:
        """Handle match selection in tree."""
        selection = self.matches_tree.selection()
        if not selection:
            return
        index = self.matches_tree.index(selection[0])
        if 0 <= index < len(self._matches):
            m = self._matches[index]
            start_idx, end_idx = f"1.0+{m['start']}c", f"1.0+{m['end']}c"
            self.test_text.tag_remove("current", "1.0", "end")
            self.test_text.tag_add("current", start_idx, end_idx)
            self.test_text.see(start_idx)
            self._show_groups(m)

    def _clear(self) -> None:
        """Clear all fields."""
        self.pattern_var.set("")
        self.test_text.delete("1.0", "end")
        self.matches_tree.delete(*self.matches_tree.get_children())
        self.groups_tree.delete(*self.groups_tree.get_children())
        self._matches = []
        self.status_var.set("Enter a pattern and test string")

    def _copy_pattern(self) -> None:
        """Copy pattern to clipboard."""
        pattern = self.pattern_var.get()
        if pattern:
            self.clipboard_clear()
            self.clipboard_append(pattern)
            self.status_var.set("Pattern copied to clipboard")

    def _show_reference(self) -> None:
        """Show regex quick reference."""
        ref_window = tk.Toplevel(self)
        ref_window.title("Regex Quick Reference")
        ref_window.geometry("400x500")
        ref_window.transient(self)

        text = tk.Text(ref_window, font=("Monospace", 10), wrap="word", padx=10, pady=10)
        scrollbar = ttk.Scrollbar(ref_window, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scrollbar.set)

        scrollbar.pack(side="right", fill="y")
        text.pack(fill="both", expand=True)

        reference = """REGEX QUICK REFERENCE

CHARACTER CLASSES
.       Any character except newline
\\d      Digit [0-9]
\\D      Non-digit
\\w      Word character [a-zA-Z0-9_]
\\W      Non-word character
\\s      Whitespace
\\S      Non-whitespace
[abc]   Character set (a, b, or c)
[^abc]  Negated set (not a, b, or c)
[a-z]   Range (a through z)

ANCHORS
^       Start of string/line
$       End of string/line
\\b      Word boundary
\\B      Non-word boundary

QUANTIFIERS
*       0 or more
+       1 or more
?       0 or 1
{n}     Exactly n
{n,}    n or more
{n,m}   Between n and m
*?      Non-greedy *
+?      Non-greedy +

GROUPS
(abc)   Capturing group
(?:abc) Non-capturing group
(?P<n>) Named group
\\1      Backreference to group 1
(?=...) Positive lookahead
(?!...) Negative lookahead
(?<=..) Positive lookbehind
(?<!..) Negative lookbehind

SPECIAL
|       Alternation (or)
\\       Escape special char

FLAGS
re.I    Ignore case
re.M    Multiline (^ and $ match line boundaries)
re.S    Dot matches newline
re.X    Verbose (allow comments)
"""
        text.insert("1.0", reference)
        text.configure(state="disabled")

        ttk.Button(ref_window, text="Close",
                   command=ref_window.destroy).pack(pady=10)

    def set_pattern(self, pattern: str) -> None:
        """Set the pattern (e.g., from selection)."""
        self.pattern_var.set(pattern)
        self._run_test()

    def set_test_string(self, text: str) -> None:
        """Set the test string."""
        self.test_text.delete("1.0", "end")
        self.test_text.insert("1.0", text)
        self._run_test()

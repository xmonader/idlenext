"""Regex tester dialog."""

import json
import re
import subprocess
import sys
import tkinter as tk
from tkinter import ttk
from typing import Optional, List

from idlenext.services.syntax.themes import Theme
from idlenext.ui import design
from idlenext.ui.widgets import Dialog, tint, toggle_button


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


class RegexTesterDialog(Dialog):
    """Interactive regex testing dialog."""

    def __init__(self, parent, theme: Optional[Theme] = None):
        """Initialize the regex tester.

        Args:
            parent: Parent window
            theme: Accepted for compatibility; colours follow the design system
        """
        super().__init__(parent, "Regex Tester", resizable=True)
        self.minsize(520, 460)

        self._matches: List[dict] = []
        self._test_pending = None

        self._create_widgets()
        self.add_buttons(("Test", self._run_test),
                         [("Close", self.destroy), ("Copy pattern", self._copy_pattern),
                          ("Clear", self._clear)],
                         left=[("Quick reference", self._show_reference)])
        self._bind_events()
        self._apply_colors()
        self.geometry("720x600")
        self.present(self.pattern_entry)

    def _heading(self, text: str, row: int) -> None:
        ttk.Label(self.body, text=text, style="DialogHeading.TLabel").grid(
            row=row, column=0, columnspan=2, sticky="w", pady=(0, design.SP_1))

    def _boxed_text(self, **kw) -> tk.Text:
        """A Text inside a 1px hairline frame (frame colour set in _apply_colors)."""
        frame = tk.Frame(self.body, borderwidth=0)
        self._frames.append(frame)
        text = tk.Text(frame, borderwidth=0, highlightthickness=0, **kw)
        text.pack(fill="both", expand=True, padx=1, pady=1)
        text._frame = frame
        return text

    def _create_widgets(self) -> None:
        """Create dialog widgets."""
        body = self.body
        body.columnconfigure(0, weight=1)
        self._frames: List[tk.Frame] = []
        sp = design.SP_2

        self._heading("Pattern", 0)
        self.pattern_var = tk.StringVar(master=self)
        self.pattern_entry = ttk.Entry(body, textvariable=self.pattern_var,
                                       font=design.font(self, "code"))
        self.pattern_entry.grid(row=1, column=0, sticky="ew")

        flags = ttk.Frame(body, style="Dialog.TFrame")
        flags.grid(row=1, column=1, sticky="e", padx=(sp, 0))
        self.ignore_case_var = tk.BooleanVar(master=self)
        self.multiline_var = tk.BooleanVar(master=self)
        self.dotall_var = tk.BooleanVar(master=self)
        self.verbose_var = tk.BooleanVar(master=self)
        for text, var, tip in (("i", self.ignore_case_var, "Ignore case (re.I)"),
                               ("m", self.multiline_var, "Multiline: ^ and $ match per line (re.M)"),
                               ("s", self.dotall_var, "Dot matches newline (re.S)"),
                               ("x", self.verbose_var, "Verbose: allow whitespace and comments (re.X)")):
            toggle_button(flags, text, var, tip).pack(side="left", padx=(0, 2))

        ttk.Label(body, text="Test string", style="DialogHeading.TLabel").grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(design.SP_3, design.SP_1))
        self.test_text = self._boxed_text(font=design.font(self, "code"), wrap="word",
                                          height=8, padx=sp, pady=sp)
        self.test_text._frame.grid(row=3, column=0, columnspan=2, sticky="nsew")
        body.rowconfigure(3, weight=1)

        ttk.Label(body, text="Results", style="DialogHeading.TLabel").grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(design.SP_3, design.SP_1))
        self.results_notebook = ttk.Notebook(body)
        self.results_notebook.grid(row=5, column=0, columnspan=2, sticky="nsew")
        body.rowconfigure(5, weight=1)

        matches_frame = ttk.Frame(self.results_notebook, style="Dialog.TFrame")
        self.results_notebook.add(matches_frame, text="Matches")
        self.matches_tree = ttk.Treeview(matches_frame, columns=("start", "end", "match"),
                                         show="headings", height=4, style="Dialog.Treeview")
        for col, label, width in (("start", "Start", 60), ("end", "End", 60), ("match", "Match", 400)):
            self.matches_tree.heading(col, text=label)
            self.matches_tree.column(col, width=width, anchor="e" if col != "match" else "w",
                                     stretch=col == "match")
        matches_scroll = ttk.Scrollbar(matches_frame, orient="vertical",
                                       command=self.matches_tree.yview)
        self.matches_tree.configure(yscrollcommand=matches_scroll.set)
        self.matches_tree.pack(side="left", fill="both", expand=True)
        matches_scroll.pack(side="right", fill="y")

        groups_frame = ttk.Frame(self.results_notebook, style="Dialog.TFrame")
        self.results_notebook.add(groups_frame, text="Groups")
        self.groups_tree = ttk.Treeview(groups_frame, columns=("group", "name", "value"),
                                        show="headings", height=4, style="Dialog.Treeview")
        for col, label, width in (("group", "Group", 60), ("name", "Name", 100), ("value", "Value", 300)):
            self.groups_tree.heading(col, text=label)
            self.groups_tree.column(col, width=width, anchor="e" if col == "group" else "w",
                                    stretch=col == "value")
        groups_scroll = ttk.Scrollbar(groups_frame, orient="vertical",
                                      command=self.groups_tree.yview)
        self.groups_tree.configure(yscrollcommand=groups_scroll.set)
        self.groups_tree.pack(side="left", fill="both", expand=True)
        groups_scroll.pack(side="right", fill="y")

        self.status_var = tk.StringVar(master=self, value="Enter a pattern and test string")
        self.status_label = ttk.Label(body, textvariable=self.status_var,
                                      style="DialogSmall.TLabel", anchor="w")
        self.status_label.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(design.SP_2, 0))

    def _apply_colors(self) -> None:
        super()._apply_colors()
        if not hasattr(self, "test_text"):
            return  # called by Dialog.__init__ before the widgets exist
        t = design.current(self)
        for frame in self._frames:
            frame.configure(background=t["border"])
        tt = self.test_text
        tt.configure(background=t["input_bg"], foreground=t["text"], insertbackground=t["text"],
                     selectbackground=t["selection_bg"], selectforeground=t["selection_fg"])
        base = t["input_bg"]
        tt.tag_configure("match", background=tint(t["accent"], base, 0.28))
        tt.tag_configure("group1", background=tint(t["success"], base, 0.40))
        tt.tag_configure("group2", background=tint(t["info"], base, 0.40))
        tt.tag_configure("group3", background=tint(t["warning"], base, 0.40))
        tt.tag_configure("current", background=t["accent"], foreground=t["text_on_accent"])
        tt.tag_raise("sel")

    def _bind_events(self) -> None:
        """Bind events."""
        self.pattern_var.trace_add("write", lambda *args: self._schedule_test())
        self.test_text.bind("<KeyRelease>", lambda e: self._schedule_test())
        self.ignore_case_var.trace_add("write", lambda *args: self._run_test())
        self.multiline_var.trace_add("write", lambda *args: self._run_test())
        self.dotall_var.trace_add("write", lambda *args: self._run_test())
        self.verbose_var.trace_add("write", lambda *args: self._run_test())

        self.matches_tree.bind("<<TreeviewSelect>>", self._on_match_select)

    def destroy(self) -> None:
        """Cancel the pending debounced test before the widgets go away."""
        if self._test_pending:
            try:
                self.after_cancel(self._test_pending)
            except tk.TclError:
                pass
            self._test_pending = None
        super().destroy()

    def _set_status(self, text: str, error: bool = False) -> None:
        self.status_var.set(text)
        self.status_label.configure(style="DialogError.TLabel" if error else "DialogSmall.TLabel")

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
            self._set_status("Enter a pattern")
            return

        try:
            matches = evaluate_regex(pattern, self._get_flags(), test_string)
        except re.error as e:
            self._set_status(f"Error: {e}", error=True)
            return
        except RegexTimeout as e:
            self._set_status(f"Error: {e}", error=True)
            return
        except (RuntimeError, OSError, ValueError) as e:
            self._set_status(f"Error: {e}", error=True)
            return

        if not matches:
            self._set_status("No matches found")
            return

        limited = "+" if len(matches) >= MAX_MATCHES else ""
        self._set_status(f"Found {len(matches)}{limited} match(es)")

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
        self._set_status("Enter a pattern and test string")

    def _copy_pattern(self) -> None:
        """Copy pattern to clipboard."""
        pattern = self.pattern_var.get()
        if pattern:
            self.clipboard_clear()
            self.clipboard_append(pattern)
            self._set_status("Pattern copied to clipboard")

    def _show_reference(self) -> None:
        """Show regex quick reference."""
        win = Dialog(self, "Regex quick reference", resizable=True)
        win.geometry("460x560")
        win.body.pack_configure(fill="both", expand=True)
        win.body.columnconfigure(0, weight=1)
        win.body.rowconfigure(0, weight=1)
        frame = tk.Frame(win.body, borderwidth=0)
        frame.grid(row=0, column=0, sticky="nsew")
        text = tk.Text(frame, font=design.font(win, "code_small"), wrap="word",
                       borderwidth=0, highlightthickness=0, padx=design.SP_3, pady=design.SP_2,
                       cursor="arrow", spacing3=2)
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y", padx=(0, 1), pady=1)
        text.pack(fill="both", expand=True, padx=(1, 0), pady=1)

        def colors() -> None:
            t = design.current(win)
            frame.configure(background=t["border"])
            text.configure(background=t["input_bg"], foreground=t["text"])
            text.tag_configure("heading", foreground=t["text_muted"],
                               font=design.font(win, "ui_heading"), spacing1=design.SP_3)
            text.tag_configure("token", foreground=t["accent_text"])
        base_apply = win._apply_colors

        def apply_all() -> None:
            base_apply()
            colors()
        win._apply_colors = apply_all
        colors()

        reference = """CHARACTER CLASSES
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
        for line in reference.strip("\n").split("\n"):
            if not line.strip():
                text.insert("end", "\n")
            elif line.upper() == line and line[0].isalpha():
                text.insert("end", line.capitalize() + "\n", "heading")
            elif len(line) > 8 and line[7] == " ":
                tok, rest_ = line[:8], line[8:]
                text.insert("end", tok, "token")
                text.insert("end", rest_ + "\n")
            else:
                text.insert("end", line + "\n")
        text.configure(state="disabled")
        win.add_buttons(("Close", win.destroy))
        win.present(win.primary_button)

    def set_pattern(self, pattern: str) -> None:
        """Set the pattern (e.g., from selection)."""
        self.pattern_var.set(pattern)
        self._run_test()

    def set_test_string(self, text: str) -> None:
        """Set the test string."""
        self.test_text.delete("1.0", "end")
        self.test_text.insert("1.0", text)
        self._run_test()

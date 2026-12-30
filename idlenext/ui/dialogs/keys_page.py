"""The Keys page of Preferences: every command and its key, with Change, Reset and Reset all.

The page edits a detached ``KeyMap`` (a staged copy). Preferences applies the
copy to the real key map when the user presses Apply or OK.
"""

import tkinter as tk
from tkinter import ttk
from typing import Dict, List, Optional

from idlenext.core.keymap import COMMANDS, KeyMap, normalize_key, tk_sequences
from idlenext.ui import design
from idlenext.ui.dialogs.key_capture import KeyCaptureDialog, tk_accepts
from idlenext.ui.widgets import Dialog, PlaceholderEntry

BUILT_IN = "Built in"


class _ConflictDialog(Dialog):
    """Asks whether to swap two commands' keys. ``answer`` is True only for Swap."""

    def __init__(self, parent, text: str):
        super().__init__(parent, "Key already in use")
        self.answer = False
        ttk.Label(self.body, text=text, style="Dialog.TLabel", wraplength=380,
                  justify="left").pack(anchor="w")
        self.add_buttons(("Swap keys", self._swap), [("Cancel", self.destroy)], cancel=self.destroy)
        self.present(self.primary_button)

    def _swap(self) -> None:
        self.answer = True
        self.destroy()


class KeysPage(ttk.Frame):
    """A filterable list of commands and their keys, with buttons to change them."""

    def __init__(self, master, keymap: KeyMap):
        super().__init__(master, style="Dialog.TFrame", padding=design.SP_3)
        self.keymap = keymap
        self.filter_var = tk.StringVar(master=self, value="")
        self.message_var = tk.StringVar(master=self, value="")
        self._shown: List[str] = []
        self._create_widgets()
        self.filter_var.trace_add("write", lambda *a: self.refresh())
        self.refresh()

    # -- layout -------------------------------------------------------------
    def _create_widgets(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.filter_entry = PlaceholderEntry(self, placeholder="Filter commands",
                                             textvariable=self.filter_var, width=40)
        self.filter_entry.grid(row=0, column=0, sticky="ew", pady=(0, design.SP_2))

        frame = ttk.Frame(self, style="Dialog.TFrame")
        frame.grid(row=1, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(frame, columns=("group", "key"), show="tree headings",
                                 selectmode="browse", height=14, style="Dialog.Treeview")
        self.tree.heading("#0", text="Command", anchor="w")
        self.tree.heading("group", text="Menu", anchor="w")
        self.tree.heading("key", text="Key", anchor="w")
        self.tree.column("#0", width=260, anchor="w")
        self.tree.column("group", width=80, anchor="w")
        self.tree.column("key", width=150, anchor="w")
        self.tree.tag_configure("changed", font=design.font(self, "ui_medium"))
        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._update_buttons())
        self.tree.bind("<Double-1>", lambda e: self.change_selected())

        self.message = ttk.Label(self, textvariable=self.message_var, style="DialogError.TLabel",
                                 wraplength=420, justify="left")
        self.message.grid(row=2, column=0, sticky="w", pady=(design.SP_2, 0))

        bar = ttk.Frame(self, style="Dialog.TFrame")
        bar.grid(row=3, column=0, sticky="ew", pady=(design.SP_2, 0))
        self.change_button = ttk.Button(bar, text="Change\u2026", command=self.change_selected)
        self.change_button.pack(side="left")
        self.reset_button = ttk.Button(bar, text="Reset to default", command=self.reset_selected)
        self.reset_button.pack(side="left", padx=(design.SP_2, 0))
        self.reset_all_button = ttk.Button(bar, text="Reset all", command=self.reset_all)
        self.reset_all_button.pack(side="right")

    # -- list ----------------------------------------------------------------
    def visible_ids(self) -> List[str]:
        """Command ids in the list now, in display order."""
        return list(self._shown)

    def selected_id(self) -> Optional[str]:
        picked = self.tree.selection()
        return picked[0] if picked else None

    def select(self, command_id: str) -> None:
        self.tree.selection_set(command_id)
        self.tree.see(command_id)

    def row_text(self, command_id: str) -> tuple:
        """(command label, menu, key) as the list shows the row."""
        label = self.tree.item(command_id, "text")
        group, key = self.tree.item(command_id, "values")
        return label, group, key

    def refresh(self) -> None:
        """Rebuild the list from the staged key map and the filter text."""
        keep = self.selected_id()
        terms = self.filter_var.get().lower().split()
        self.tree.delete(*self.tree.get_children())
        self._shown = []
        for command in COMMANDS:
            key = self.keymap.display(command.id)
            group = BUILT_IN if command.fixed else command.group
            haystack = f"{command.label} {command.group} {group} {key}".lower()
            if not all(term in haystack for term in terms):
                continue
            tags = ("changed",) if not self.keymap.is_default(command.id) else ()
            self.tree.insert("", "end", iid=command.id, text=command.label,
                             values=(group, key), tags=tags)
            self._shown.append(command.id)
        if keep in self._shown:
            self.tree.selection_set(keep)
        self._update_buttons()

    def _update_buttons(self) -> None:
        current = self.selected_id()
        self.change_button.state(["!disabled"] if current else ["disabled"])
        can_reset = current is not None and not self.keymap.is_default(current)
        self.reset_button.state(["!disabled"] if can_reset else ["disabled"])
        self.reset_all_button.state(["!disabled"] if self.keymap.overrides else ["disabled"])

    def show_staged(self, overrides: Dict[str, str]) -> None:
        """Replace the staged keys (after Preferences reset everything) and redraw."""
        self.keymap.replace(overrides)
        self.message_var.set("")
        self.refresh()

    # -- editing -------------------------------------------------------------
    def change_selected(self) -> None:
        """Open the capture dialog for the selected command."""
        command_id = self.selected_id()
        if command_id is None:
            return
        command = self.keymap.command(command_id)
        if command.fixed:
            self.message_var.set(self.keymap.problem(command_id, "Ctrl+K") or "")
            return
        self.message_var.set("")
        KeyCaptureDialog(self.winfo_toplevel(), command.label,
                         lambda key, cid=command_id: self.assign_key(cid, key))

    def assign_key(self, command_id: str, text: str) -> bool:
        """Give the command ``text``. Returns False, with a message, if it was refused or cancelled.

        A key another command uses brings up the swap question.
        """
        self.message_var.set("")
        error = self.keymap.problem(command_id, text)
        if error:
            self.message_var.set(error)
            return False
        text = normalize_key(text)
        if not all(tk_accepts(self, seq) for seq in tk_sequences(text)):
            self.message_var.set(f"{text} is not a key this system can use.")
            return False
        others = self.keymap.conflicts(command_id, text)
        if others:
            error = self.keymap.swap_problem(command_id, text)
            if error:
                self.message_var.set(error)
                return False
            if not self._ask_swap(self.keymap.command(command_id).label, text,
                                  self._labels(others)):
                self.message_var.set("No change.")
                return False
        self.keymap.assign(command_id, text, swap=bool(others))
        self.refresh()
        self.select(command_id)
        return True

    def _labels(self, command_ids: List[str]) -> str:
        return " and ".join(self.keymap.command(c).label for c in command_ids)

    def _ask_swap(self, label: str, text: str, other_label: str) -> bool:
        """Ask whether ``label`` may take ``text`` from ``other_label`` (which gets ``label``'s key)."""
        dialog = _ConflictDialog(
            self.winfo_toplevel(),
            f"{text} is already used by {other_label}.\n\n"
            f"Swap keys: {other_label} takes the key {label} has now, and {label} gets {text}.")
        self.wait_window(dialog)
        return dialog.answer

    def reset_selected(self) -> None:
        command_id = self.selected_id()
        if command_id is None:
            return
        self.message_var.set("")
        command = self.keymap.command(command_id)
        others = self.keymap.conflicts(command_id, command.default)
        if not others:
            self.keymap.reset(command_id)
        else:
            # Others took this default (a swap). They get this command's key in return.
            error = self.keymap.swap_problem(command_id, command.default)
            if error:
                self.message_var.set(error)
                return
            returned = self.keymap.display(command_id)
            if (any(self.keymap.command(o).default != returned for o in others)
                    and not self._ask_swap(command.label, command.default, self._labels(others))):
                self.message_var.set("No change.")
                return
            self.keymap.assign(command_id, command.default, swap=True)
        self.refresh()
        self.select(command_id)

    def reset_all(self) -> None:
        self.message_var.set("")
        self.keymap.reset_all()
        self.refresh()

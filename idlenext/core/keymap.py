"""Keyboard shortcut table: the one owner of command ids, default keys and labels.

Keys are written the way menus show them ("Ctrl+Shift+K", "F5", "Ctrl+/").
``tk_sequences`` turns one into the Tk event patterns that bind it.
The menus, the command palette, the F1 window and the key bindings all read
the table through ``KeyMap``, so a key is defined in exactly one place.
"""

import re
from dataclasses import dataclass
from typing import Dict, List, Tuple


@dataclass(frozen=True)
class KeyCommand:
    """One bindable command.

    ``default`` is the key shown in menus ("" for none). ``extra`` are further
    default keys bound to the same command and not shown. ``fixed`` marks a key
    Tk's Text widget handles itself (copy, undo, Tab): it is listed but not bound
    by the app and cannot be changed.
    """

    id: str
    label: str
    group: str
    default: str = ""
    extra: Tuple[str, ...] = ()
    fixed: bool = False


# Order is the order of the menus.
COMMANDS: Tuple[KeyCommand, ...] = (
    KeyCommand("new_file", "New file", "File", "Ctrl+N"),
    KeyCommand("open_file", "Open file", "File", "Ctrl+O"),
    KeyCommand("save", "Save", "File", "Ctrl+S"),
    KeyCommand("save_as", "Save as", "File", "Ctrl+Shift+S"),
    KeyCommand("close_tab", "Close tab", "File", "Ctrl+W"),
    KeyCommand("quit", "Quit", "File", "Ctrl+Q"),

    KeyCommand("undo", "Undo", "Edit", "Ctrl+Z", fixed=True),
    KeyCommand("redo", "Redo", "Edit", "Ctrl+Y", extra=("Ctrl+Shift+Z",)),
    KeyCommand("cut", "Cut", "Edit", "Ctrl+X", fixed=True),
    KeyCommand("copy", "Copy", "Edit", "Ctrl+C", fixed=True),
    KeyCommand("paste", "Paste", "Edit", "Ctrl+V", fixed=True),
    KeyCommand("select_all", "Select all", "Edit", "Ctrl+A"),
    KeyCommand("find", "Find", "Edit", "Ctrl+F"),
    KeyCommand("replace", "Replace", "Edit", "Ctrl+H"),
    KeyCommand("find_in_files", "Find in files", "Edit", "Ctrl+Shift+F"),
    KeyCommand("goto_line", "Go to line", "Edit", "Ctrl+G"),
    KeyCommand("goto_symbol", "Go to symbol", "Edit", "Ctrl+Shift+O"),
    KeyCommand("goto_definition", "Go to definition", "Edit", "F12"),
    KeyCommand("find_references", "Find references", "Edit", "Shift+F12"),
    KeyCommand("indent", "Indent", "Edit", "Tab", fixed=True),
    KeyCommand("dedent", "Dedent", "Edit", "Shift+Tab", fixed=True),
    KeyCommand("toggle_comment", "Toggle comment", "Edit", "Ctrl+/"),

    # F11 steps into while a debug session runs, else toggles Zen mode.
    KeyCommand("zen_or_step_into", "Zen mode / Step into", "View", "F11"),
    KeyCommand("command_palette", "Command palette", "View", "Ctrl+Shift+P"),
    KeyCommand("next_tab", "Next tab", "View", "Ctrl+Tab"),
    KeyCommand("previous_tab", "Previous tab", "View", "Ctrl+Shift+Tab"),
    KeyCommand("zoom_in", "Zoom in", "View", "Ctrl+="),
    KeyCommand("zoom_out", "Zoom out", "View", "Ctrl+-"),
    KeyCommand("zoom_reset", "Reset zoom", "View", "Ctrl+0"),

    KeyCommand("regex_tester", "Regex tester", "Tools", "Ctrl+Shift+R"),

    # F5 runs the file, starts a debug session, or continues a running one.
    KeyCommand("run_or_debug", "Run file / Start debugging / Continue", "Run", "F5"),

    KeyCommand("stop_debug", "Stop debugging", "Debug", "Shift+F5"),
    KeyCommand("step_over", "Step over", "Debug", "F10"),
    KeyCommand("step_out", "Step out", "Debug", "Shift+F11"),
    KeyCommand("pause", "Pause", "Debug", "F6"),
    KeyCommand("toggle_breakpoint", "Toggle breakpoint", "Debug", "F9"),

    KeyCommand("shortcuts", "Keyboard shortcuts", "Help", "F1"),
)

BY_ID: Dict[str, KeyCommand] = {c.id: c for c in COMMANDS}

MODIFIERS = ("Ctrl", "Alt", "Shift")
_TK_MODIFIER = {"Ctrl": "Control", "Alt": "Alt", "Shift": "Shift"}
_MODIFIER_NAMES = {"ctrl": "Ctrl", "control": "Ctrl", "alt": "Alt", "shift": "Shift"}

# Printable character -> Tk keysym name (letters and digits are their own keysym).
CHAR_KEYSYMS = {
    " ": "space", "!": "exclam", '"': "quotedbl", "#": "numbersign", "$": "dollar",
    "%": "percent", "&": "ampersand", "'": "apostrophe", "(": "parenleft", ")": "parenright",
    "*": "asterisk", "+": "plus", ",": "comma", "-": "minus", ".": "period", "/": "slash",
    ":": "colon", ";": "semicolon", "<": "less", "=": "equal", ">": "greater",
    "?": "question", "@": "at", "[": "bracketleft", "\\": "backslash", "]": "bracketright",
    "^": "asciicircum", "_": "underscore", "`": "grave", "{": "braceleft", "|": "bar",
    "}": "braceright", "~": "asciitilde",
}
KEYSYM_CHARS = {name: char for char, name in CHAR_KEYSYMS.items()}

# Display name -> Tk keysym for keys that are not one character.
NAMED_KEYS = {
    "Space": "space", "Tab": "Tab", "Return": "Return", "Escape": "Escape",
    "BackSpace": "BackSpace", "Delete": "Delete", "Insert": "Insert",
    "Home": "Home", "End": "End", "PageUp": "Prior", "PageDown": "Next",
    "Up": "Up", "Down": "Down", "Left": "Left", "Right": "Right",
}
_NAMED_BY_LOWER = {name.lower(): name for name in NAMED_KEYS}
_FUNCTION_KEY = re.compile(r"F([1-9]|1[0-9]|2[0-4])$")


def is_function_key(key: str) -> bool:
    """True for F1 to F24."""
    return bool(_FUNCTION_KEY.match(key))


def parse_key(text: str) -> Tuple[Tuple[str, ...], str]:
    """Split "Ctrl+Shift+K" into (("Ctrl", "Shift"), "K"). Raises ValueError if malformed.

    Modifier names are case-insensitive, a letter key is upper-cased, and a
    known key name takes its canonical spelling. The modifiers come back in the
    order Ctrl, Alt, Shift.
    """
    text = text.strip()
    if not text:
        raise ValueError("The key is empty.")
    if text == "+" or text.endswith("++"):
        key, head = "+", text[:-1]
    else:
        head, _, key = text.rpartition("+")
    key = key.strip()
    if not key:
        raise ValueError(f"{text!r} names no key.")
    found = set()
    for part in head.split("+"):
        part = part.strip()
        if not part:
            continue
        name = _MODIFIER_NAMES.get(part.lower())
        if name is None:
            raise ValueError(f"Unknown modifier {part!r} in {text!r}.")
        found.add(name)
    if len(key) == 1:
        key = key.upper()
    elif key.lower() in _NAMED_BY_LOWER:
        key = _NAMED_BY_LOWER[key.lower()]
    elif re.fullmatch(r"[fF]\d+", key):
        key = key.upper()
    if not re.fullmatch(r"[A-Za-z0-9_]+|[^\w\s]", key):
        raise ValueError(f"{key!r} is not a key name.")
    return tuple(m for m in MODIFIERS if m in found), key


def format_key(mods: Tuple[str, ...], key: str) -> str:
    """The display form of a parsed key: "Ctrl+Shift+K"."""
    return "+".join([m for m in MODIFIERS if m in mods] + [key])


def normalize_key(text: str) -> str:
    """The canonical display form of ``text``. Raises ValueError if malformed."""
    return format_key(*parse_key(text))


def _keysym(mods: Tuple[str, ...], key: str) -> str:
    if len(key) == 1:
        if key.isalpha():
            return key if "Shift" in mods else key.lower()
        return CHAR_KEYSYMS.get(key, key)
    return NAMED_KEYS.get(key, key)


def tk_sequences(text: str) -> List[str]:
    """The Tk event patterns that fire for the display key ``text``.

    Most keys give one pattern. Ctrl+= also binds the plus keysym, and any
    Shift+Tab also binds ISO_Left_Tab, the keysym X11 sends for it.
    Raises ValueError if ``text`` is malformed.
    """
    mods, key = parse_key(text)
    tk_mods = "".join(_TK_MODIFIER[m] + "-" for m in mods)
    seqs = [f"<{tk_mods}{_keysym(mods, key)}>"]
    if key == "=":
        seqs.append(f"<{tk_mods}plus>")
    if key == "Tab" and "Shift" in mods:
        plain = "".join(_TK_MODIFIER[m] + "-" for m in mods if m != "Shift")
        seqs.append(f"<{plain}ISO_Left_Tab>")
    return seqs


class KeyMap:
    """The effective keys: the table's defaults, read by menus, palette, F1 and the bindings."""

    def commands(self) -> Tuple[KeyCommand, ...]:
        return COMMANDS

    def command(self, command_id: str) -> KeyCommand:
        return BY_ID[command_id]

    def keys(self, command_id: str) -> List[str]:
        """Every display key bound to the command: the shown key first, then extras."""
        command = BY_ID[command_id]
        return [k for k in (command.default, *command.extra) if k]

    def display(self, command_id: str) -> str:
        """The key menus and the palette show for the command ("" if it has none)."""
        keys = self.keys(command_id)
        return keys[0] if keys else ""

    def sequences(self, command_id: str) -> List[str]:
        """The Tk event patterns that run the command."""
        return [seq for key in self.keys(command_id) for seq in tk_sequences(key)]

"""Keyboard shortcut table: the one owner of command ids, default keys and labels.

Keys are written the way menus show them ("Ctrl+Shift+K", "F5", "Ctrl+/").
``tk_sequences`` turns one into the Tk event patterns that bind it.
The menus, the command palette, the F1 window and the key bindings all read
the table through ``KeyMap``, so a key is defined in exactly one place.

Context rule: a key normally belongs to one command. Two commands may share a
key only when one is for an active debug session (``when="debugging"``) and the
other for no session (``when="idle"``); the key then runs whichever applies.
That is how F5 is both Run and Continue, and F11 both Zen mode and Step into.
A command on a key of its own always runs its own action.
"""

import itertools
import logging
import re
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class KeyCommand:
    """One bindable command.

    ``default`` is the key shown in menus ("" for none). ``extra`` are further
    default keys bound to the same command and not shown. ``fixed`` marks a key
    Tk's Text widget handles itself (copy, undo, Tab): it is listed but not bound
    by the app and cannot be changed. ``when`` is the context rule above: "",
    "debugging" or "idle".
    """

    id: str
    label: str
    group: str
    default: str = ""
    extra: Tuple[str, ...] = ()
    fixed: bool = False
    when: str = ""


def can_share(a: KeyCommand, b: KeyCommand) -> bool:
    """True if the two never compete, so one key can serve both.

    Two built-in keys belong to their widgets (Ctrl+C copies, and in the shell
    interrupts), and the debug contexts cannot both be true.
    """
    if a.fixed and b.fixed:
        return True
    return {a.when, b.when} == {"debugging", "idle"}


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

    KeyCommand("zen_mode", "Zen mode", "View", "F11", when="idle"),
    KeyCommand("command_palette", "Command palette", "View", "Ctrl+Shift+P"),
    KeyCommand("next_tab", "Next tab", "View", "Ctrl+Tab"),
    KeyCommand("previous_tab", "Previous tab", "View", "Ctrl+Shift+Tab"),
    # The keypad keys too; keypad 0 is KP_Insert when Num Lock is off.
    KeyCommand("zoom_in", "Zoom in", "View", "Ctrl+=", extra=("Ctrl+KP_Add",)),
    KeyCommand("zoom_out", "Zoom out", "View", "Ctrl+-", extra=("Ctrl+KP_Subtract",)),
    KeyCommand("zoom_reset", "Reset zoom", "View", "Ctrl+0",
               extra=("Ctrl+KP_0", "Ctrl+KP_Insert")),

    KeyCommand("regex_tester", "Regex tester", "Tools", "Ctrl+Shift+R"),

    # Starts debugging instead when the debug panel is shown.
    KeyCommand("run", "Run file / Start debugging", "Run", "F5", when="idle"),

    KeyCommand("stop_debug", "Stop debugging", "Debug", "Shift+F5"),
    KeyCommand("step_into", "Step into", "Debug", "F11", when="debugging"),
    KeyCommand("step_over", "Step over", "Debug", "F10"),
    KeyCommand("step_out", "Step out", "Debug", "Shift+F11"),
    KeyCommand("debug_continue", "Continue", "Debug", "F5", when="debugging"),
    KeyCommand("pause", "Pause", "Debug", "F6"),
    KeyCommand("toggle_breakpoint", "Toggle breakpoint", "Debug", "F9"),

    KeyCommand("shortcuts", "Keyboard shortcuts", "Help", "F1"),

    # Keys the editor, the shell and the window handle themselves. Listed so
    # they count as taken and show in the F1 window.
    KeyCommand("complete", "Code completion", "Editor", "Ctrl+Space", extra=(".",), fixed=True),
    KeyCommand("calltip", "Call tip for the function being typed", "Editor", "(",
               extra=(",",), fixed=True),
    KeyCommand("escape", "Close a popup / leave Zen mode", "Editor", "Escape", fixed=True),
    KeyCommand("shell_history", "Shell: previous / next command", "Shell", "Up",
               extra=("Down",), fixed=True),
    KeyCommand("shell_interrupt", "Shell: interrupt the running code", "Shell", "Ctrl+C",
               fixed=True),
    KeyCommand("shell_eof", "Shell: end of input", "Shell", "Ctrl+D", fixed=True),
    KeyCommand("shell_clear", "Shell: clear", "Shell", "Ctrl+L", fixed=True),
)

BY_ID: Dict[str, KeyCommand] = {c.id: c for c in COMMANDS}

# Saved key bindings may still name a command that has since been split in two.
_SPLIT_IDS = {"run_or_debug": ("run", "debug_continue"),
              "zen_or_step_into": ("zen_mode", "step_into")}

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
_TYPED_CHARS = frozenset(KEYSYM_CHARS) - {"space"}

# Display name -> Tk keysym for keys that are not one character.
NAMED_KEYS = {
    "Space": "space", "Tab": "Tab", "Return": "Return", "Escape": "Escape",
    "BackSpace": "BackSpace", "Delete": "Delete", "Insert": "Insert",
    "Home": "Home", "End": "End", "PageUp": "Prior", "PageDown": "Next",
    "Up": "Up", "Down": "Down", "Left": "Left", "Right": "Right",
}
_NAMED_BY_LOWER = {name.lower(): name for name in NAMED_KEYS}
# Other keysyms a key can have: the keypad and a few keys a capture can see.
# Anything outside these, the named keys, F1 to F24, letters, digits and
# CHAR_KEYSYMS is refused, so a Tk event word ("Key", "Button", "Enter",
# "Motion", ...) can never become a binding.
_OTHER_KEYSYMS = {name.lower(): name for name in (
    *(f"KP_{n}" for n in "0123456789"),
    "KP_Add", "KP_Subtract", "KP_Multiply", "KP_Divide", "KP_Enter", "KP_Decimal",
    "KP_Equal", "KP_Space", "KP_Tab", "KP_Insert", "KP_Delete", "KP_Home", "KP_End",
    "KP_Prior", "KP_Next", "KP_Up", "KP_Down", "KP_Left", "KP_Right", "KP_Begin",
    "Print", "Pause", "Menu", "Scroll_Lock")}
_TK_ALIASES = {"prior": "PageUp", "next": "PageDown"}
# "+" separates the parts of a key, so people also write these two as words.
_WORD_KEYS = {"plus": "+", "minus": "-"}
_FUNCTION_KEY = re.compile(r"F([1-9]|1[0-9]|2[0-4])$")


def is_function_key(key: str) -> bool:
    """True for F1 to F24."""
    return bool(_FUNCTION_KEY.match(key))


def parse_key(text: str) -> Tuple[Tuple[str, ...], str]:
    """Split "Ctrl+Shift+K" into (("Ctrl", "Shift"), "K"). Raises ValueError if malformed.

    Modifier names are case-insensitive, a letter key is upper-cased, a known
    key name takes its canonical spelling, and "Plus"/"Minus" become "+"/"-". The modifiers come back in the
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
    key = _WORD_KEYS.get(key.lower(), key)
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
        if not (key.isascii() and key.isalnum()) and key not in CHAR_KEYSYMS:
            raise ValueError(f"{key!r} is not a key name.")
    elif key.lower() in _NAMED_BY_LOWER:
        key = _NAMED_BY_LOWER[key.lower()]
    elif key.lower() in _TK_ALIASES:
        key = _TK_ALIASES[key.lower()]
    elif key.lower() in _OTHER_KEYSYMS:
        key = _OTHER_KEYSYMS[key.lower()]
    elif re.fullmatch(r"[fF]\d+", key) and is_function_key(key.upper()):
        key = key.upper()
    else:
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


def shadow_sequences(owned: List[str]) -> List[str]:
    """Tk patterns that would fire a pattern in ``owned`` only through extra modifiers.

    Tk lets ``<F5>`` also match Shift+F5, and ``<Control-s>`` match Ctrl+Alt+S.
    A key that no command owns would then run its neighbour's command, so the
    app binds these patterns to do nothing. Patterns in ``owned`` are never
    returned: a command that owns Shift+F5 keeps it.
    """
    extras = ("Control", "Alt", "Shift")

    def split(seq: str):
        parts = seq[1:-1].split("-")
        mods = frozenset(p for p in parts[:-1] if p in extras)
        return mods, parts[-1]

    taken = {split(seq) for seq in owned}
    found: Dict[Tuple[frozenset, str], str] = {}
    for seq in owned:
        mods, keysym = split(seq)
        free = [m for m in extras if m not in mods]
        for bits in range(1, 1 << len(free)):
            added = {m for i, m in enumerate(free) if bits >> i & 1}
            if "Shift" in added and (keysym == "ISO_Left_Tab" or keysym in _TYPED_CHARS
                                     or (len(keysym) == 1 and keysym.islower())):
                # X always sends Shift with ISO_Left_Tab, and typing a character
                # such as "+" may need it; a letter's keysym changes with it.
                continue
            variant = (mods | added, keysym)
            if variant in taken or variant in found:
                continue
            found[variant] = "<%s>" % "-".join([m for m in extras if m in variant[0]] + [keysym])
    return list(found.values())


class KeyMap:
    """The effective keys: the table's defaults with the user's overrides on top.

    Overrides map a command id to a display key and are stored in settings under
    ``key_bindings``; only keys that differ from the default are kept. A
    ``KeyMap`` built without settings is a detached copy, used to stage edits in
    a dialog before they are applied.
    """

    SETTING = "key_bindings"

    def __init__(self, settings=None, overrides: Optional[Dict[str, str]] = None):
        self._settings = settings
        self._overrides: Dict[str, str] = {}
        self._listeners: List[Callable[[], None]] = []
        if overrides is not None:
            self._overrides = self._clean(overrides)
        elif settings is not None:
            self._overrides = self._clean(settings.get(self.SETTING) or {})
            settings.set(self.SETTING, dict(self._overrides), save=False)

    # -- reading ----------------------------------------------------------
    @property
    def overrides(self) -> Dict[str, str]:
        """A copy of the user's overrides (command id -> display key)."""
        return dict(self._overrides)

    def commands(self) -> Tuple[KeyCommand, ...]:
        return COMMANDS

    def command(self, command_id: str) -> KeyCommand:
        return BY_ID[command_id]

    def is_default(self, command_id: str) -> bool:
        return command_id not in self._overrides

    def keys(self, command_id: str) -> List[str]:
        """Every display key bound to the command: the shown key first.

        An overridden command has just its new key; the table's extra keys go
        with the default.
        """
        if command_id in self._overrides:
            return [self._overrides[command_id]]
        command = BY_ID[command_id]
        return [k for k in (command.default, *command.extra) if k]

    def display(self, command_id: str) -> str:
        """The key menus and the palette show for the command ("" if it has none)."""
        keys = self.keys(command_id)
        return keys[0] if keys else ""

    def sequences(self, command_id: str) -> List[str]:
        """The Tk event patterns that run the command."""
        return [seq for key in self.keys(command_id) for seq in tk_sequences(key)]

    # -- checking a new key -------------------------------------------------
    def problem(self, command_id: str, text: str) -> Optional[str]:
        """Why ``text`` cannot be assigned to the command, or None if it can.

        Does not look at other commands: see ``conflict`` for that.
        """
        command = BY_ID.get(command_id)
        if command is None:
            return f"Unknown command {command_id!r}."
        if command.fixed:
            return f"{command.label} uses a built-in editing key and cannot be changed."
        try:
            mods, key = parse_key(text)
        except ValueError as e:
            return str(e)
        if "Shift" in mods and len(key) == 1 and not key.isalpha():
            return (f"Shift changes {key} into another character, so {format_key(mods, key)} "
                    "never fires. Press the shifted character itself (for example Ctrl+?).")
        if "Ctrl" not in mods and "Alt" not in mods and not is_function_key(key):
            return (f"{format_key(mods, key)} is needed for typing. "
                    "Add Ctrl or Alt, or use a function key (F1 to F24).")
        return None

    def conflicts(self, command_id: str, text: str) -> List[str]:
        """Ids of the other commands that would compete with it for ``text``."""
        mine = BY_ID[command_id]
        wanted = set(tk_sequences(text))
        return [c.id for c in COMMANDS
                if c.id != command_id and not can_share(mine, c)
                and wanted & set(self.sequences(c.id))]

    def conflict(self, command_id: str, text: str) -> Optional[str]:
        """The first of ``conflicts``, or None."""
        others = self.conflicts(command_id, text)
        return others[0] if others else None

    def swap_problem(self, command_id: str, text: str) -> Optional[str]:
        """Why the owners of ``text`` cannot take this command's key in exchange, or None."""
        others = self.conflicts(command_id, text)
        for other in others:
            if BY_ID[other].fixed:
                return f"{normalize_key(text)} is a built-in editing key ({BY_ID[other].label})."
        if not others:
            return None
        returned = self.display(command_id)
        new = self._swapped(command_id, normalize_key(text), others)
        for first, second in self._clashes(new):
            if {first, second} & {command_id, *others}:
                return (f"Cannot swap: {returned} would then run both {BY_ID[first].label} "
                        f"and {BY_ID[second].label}. Change one of them first.")
        return None

    def _swapped(self, command_id: str, text: str, others: List[str]) -> Dict[str, str]:
        new = dict(self._overrides)
        for other in others:
            new[other] = self.display(command_id)
        new[command_id] = text
        return {cid: key for cid, key in new.items() if key != BY_ID[cid].default}

    # -- changing -----------------------------------------------------------
    def assign(self, command_id: str, text: str, swap: bool = False) -> None:
        """Give the command a new key. Raises ValueError if it cannot be assigned.

        If other commands use the key, ``swap=True`` hands them this command's
        current key; otherwise the call raises ValueError. A command that is
        built in (fixed) can never give its key up.
        """
        error = self.problem(command_id, text)
        if error:
            raise ValueError(error)
        text = normalize_key(text)
        others = self.conflicts(command_id, text)
        if others:
            if not swap:
                raise ValueError(f"{text} is already used by {BY_ID[others[0]].label}.")
            error = self.swap_problem(command_id, text)
            if error:
                raise ValueError(error)
        self._commit(self._clean(self._swapped(command_id, text, others), strict=True))

    def reset(self, command_id: str) -> None:
        """Put the command back on its default key, and any command on that key back to its own."""
        if command_id in self._overrides:
            new = dict(self._overrides)
            del new[command_id]
            # The default key may now be taken by a command that was moved onto
            # it; that command goes back to its own default (with a warning).
            self._commit(self._clean(new))

    def reset_all(self) -> None:
        self._commit({})

    def replace(self, overrides: Dict[str, str]) -> None:
        """Make ``overrides`` the user's keys (bad entries are dropped with a warning)."""
        self._commit(self._clean(overrides))

    def reload(self) -> None:
        """Re-read the overrides from settings (after settings were reset or loaded)."""
        if self._settings is not None:
            self._commit(self._clean(self._settings.get(self.SETTING) or {}))

    def sanitize(self, accepts: Callable[[str], bool]) -> bool:
        """Drop overrides whose Tk patterns ``accepts`` rejects. Returns True if any was dropped."""
        keep = {}
        for command_id, text in self._overrides.items():
            if all(accepts(seq) for seq in tk_sequences(text)):
                keep[command_id] = text
            else:
                logger.warning("Ignoring key %r for %s: Tk rejects it", text, command_id)
        if len(keep) == len(self._overrides):
            return False
        self._commit(self._clean(keep))
        return True

    # -- listeners ----------------------------------------------------------
    def subscribe(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Call ``callback`` after every change. Returns a function that unsubscribes."""
        self._listeners.append(callback)

        def unsubscribe() -> None:
            if callback in self._listeners:
                self._listeners.remove(callback)
        return unsubscribe

    # -- internals ----------------------------------------------------------
    def _commit(self, overrides: Dict[str, str]) -> None:
        changed = overrides != self._overrides
        self._overrides = overrides
        if self._settings is not None:
            self._settings.set(self.SETTING, dict(overrides), save=False)
        if changed:
            for callback in list(self._listeners):
                callback()

    def _clean(self, raw, strict: bool = False) -> Dict[str, str]:
        """Valid overrides from ``raw``: unknown ids, bad keys and clashes are dropped with a warning.

        Overrides equal to the default are dropped silently. When several
        commands end up on one key, the overridden ones lose and go back to
        their defaults. ``strict`` is for edits already checked by ``assign``.
        """
        if not isinstance(raw, dict):
            logger.warning("Ignoring key bindings: expected an object, got %s", type(raw).__name__)
            return {}
        for old, parts in _SPLIT_IDS.items():
            if old in raw:
                raw = {**{part: raw[old] for part in parts}, **raw}
                del raw[old]
        good: Dict[str, str] = {}
        for command_id, text in raw.items():
            command = BY_ID.get(command_id)
            if command is None:
                logger.warning("Ignoring key for unknown command %r", command_id)
                continue
            if not isinstance(text, str):
                logger.warning("Ignoring key for %s: %r is not text", command_id, text)
                continue
            error = self.problem(command_id, text)
            if error:
                logger.warning("Ignoring key %r for %s: %s", text, command_id, error)
                continue
            text = normalize_key(text)
            if text != command.default:
                good[command_id] = text
        if not strict:
            good = self._drop_clashes(good)
        return good

    @staticmethod
    def _clashes(good: Dict[str, str]) -> List[Tuple[str, str]]:
        """Pairs of commands that would compete for a key under these overrides."""
        owners: Dict[str, List[str]] = {}
        for command in COMMANDS:
            keys = [good[command.id]] if command.id in good else [
                k for k in (command.default, *command.extra) if k]
            for key in keys:
                for seq in tk_sequences(key):
                    owners.setdefault(seq, []).append(command.id)
        return [pair for ids in owners.values() for pair in itertools.combinations(ids, 2)
                if not can_share(BY_ID[pair[0]], BY_ID[pair[1]])]

    @classmethod
    def _drop_clashes(cls, good: Dict[str, str]) -> Dict[str, str]:
        while True:
            losers = {cid for pair in cls._clashes(good) for cid in pair if cid in good}
            if not losers:
                return good
            for cid in sorted(losers):
                logger.warning("Ignoring key %r for %s: another command uses it", good[cid], cid)
                del good[cid]

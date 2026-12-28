"""The key table drives menus, palette and bindings: pin what each one showed before it existed.

These values were captured from the hard-coded version, so the refactor to a single key table
must keep them identical.
"""

import tkinter as tk

import pytest

from idlenext.core.settings import Settings
from idlenext.ui.editor import APP_SHORTCUT_TAG
from idlenext.ui.main_window import MainWindow

TOPLEVEL_BINDINGS = ['<Control-Key-0>',
 '<Control-Key-ISO_Left_Tab>',
 '<Control-Key-Tab>',
 '<Control-Key-a>',
 '<Control-Key-equal>',
 '<Control-Key-f>',
 '<Control-Key-g>',
 '<Control-Key-h>',
 '<Control-Key-minus>',
 '<Control-Key-n>',
 '<Control-Key-o>',
 '<Control-Key-plus>',
 '<Control-Key-q>',
 '<Control-Key-s>',
 '<Control-Key-slash>',
 '<Control-Key-w>',
 '<Control-Key-y>',
 '<Control-Shift-Key-F>',
 '<Control-Shift-Key-O>',
 '<Control-Shift-Key-P>',
 '<Control-Shift-Key-R>',
 '<Control-Shift-Key-S>',
 '<Control-Shift-Key-Tab>',
 '<Control-Shift-Key-Z>',
 '<Key-Escape>',
 '<Key-F10>',
 '<Key-F11>',
 '<Key-F12>',
 '<Key-F1>',
 '<Key-F5>',
 '<Key-F6>',
 '<Key-F9>',
 '<Shift-Key-F11>',
 '<Shift-Key-F12>',
 '<Shift-Key-F5>']

TAG_BINDINGS = ['<Control-Key-0>',
 '<Control-Key-ISO_Left_Tab>',
 '<Control-Key-Tab>',
 '<Control-Key-a>',
 '<Control-Key-equal>',
 '<Control-Key-f>',
 '<Control-Key-g>',
 '<Control-Key-h>',
 '<Control-Key-minus>',
 '<Control-Key-n>',
 '<Control-Key-o>',
 '<Control-Key-plus>',
 '<Control-Key-q>',
 '<Control-Key-s>',
 '<Control-Key-slash>',
 '<Control-Key-w>',
 '<Control-Key-y>',
 '<Control-Shift-Key-F>',
 '<Control-Shift-Key-O>',
 '<Control-Shift-Key-P>',
 '<Control-Shift-Key-R>',
 '<Control-Shift-Key-S>',
 '<Control-Shift-Key-Tab>',
 '<Control-Shift-Key-Z>']

MENU_ACCELERATORS = {'File/New file': 'Ctrl+N',
 'File/Open file…': 'Ctrl+O',
 'File/Save': 'Ctrl+S',
 'File/Save as…': 'Ctrl+Shift+S',
 'File/Close tab': 'Ctrl+W',
 'File/Quit': 'Ctrl+Q',
 'Edit/Undo': 'Ctrl+Z',
 'Edit/Redo': 'Ctrl+Y',
 'Edit/Cut': 'Ctrl+X',
 'Edit/Copy': 'Ctrl+C',
 'Edit/Paste': 'Ctrl+V',
 'Edit/Select all': 'Ctrl+A',
 'Edit/Find…': 'Ctrl+F',
 'Edit/Replace…': 'Ctrl+H',
 'Edit/Find in files…': 'Ctrl+Shift+F',
 'Edit/Go to line…': 'Ctrl+G',
 'Edit/Go to symbol…': 'Ctrl+Shift+O',
 'Edit/Go to definition': 'F12',
 'Edit/Find references': 'Shift+F12',
 'Edit/Indent': 'Tab',
 'Edit/Dedent': 'Shift+Tab',
 'Edit/Toggle comment': 'Ctrl+/',
 'View/Zen mode': 'F11',
 'View/Command palette…': 'Ctrl+Shift+P',
 'View/Next tab': 'Ctrl+Tab',
 'View/Previous tab': 'Ctrl+Shift+Tab',
 'View/Zoom in': 'Ctrl+=',
 'View/Zoom out': 'Ctrl+-',
 'View/Reset zoom': 'Ctrl+0',
 'Tools/Regex tester…': 'Ctrl+Shift+R',
 'Run/Run file': 'F5',
 'Debug/Stop debugging': 'Shift+F5',
 'Debug/Step into': 'F11',
 'Debug/Step over': 'F10',
 'Debug/Step out': 'Shift+F11',
 'Debug/Continue': 'F5',
 'Debug/Pause': 'F6',
 'Debug/Toggle breakpoint': 'F9',
 'Help/Keyboard shortcuts…': 'F1'}

PALETTE_SHORTCUTS = {'New file': 'Ctrl+N',
 'Open file…': 'Ctrl+O',
 'Save': 'Ctrl+S',
 'Save as…': 'Ctrl+Shift+S',
 'Close tab': 'Ctrl+W',
 'Undo': 'Ctrl+Z',
 'Redo': 'Ctrl+Y',
 'Cut': 'Ctrl+X',
 'Copy': 'Ctrl+C',
 'Paste': 'Ctrl+V',
 'Select all': 'Ctrl+A',
 'Toggle comment': 'Ctrl+/',
 'Find…': 'Ctrl+F',
 'Replace…': 'Ctrl+H',
 'Find in files…': 'Ctrl+Shift+F',
 'Go to line…': 'Ctrl+G',
 'Go to symbol…': 'Ctrl+Shift+O',
 'Go to definition': 'F12',
 'Find references': 'Shift+F12',
 'Zen mode': 'F11',
 'Zoom in': 'Ctrl+=',
 'Zoom out': 'Ctrl+-',
 'Reset zoom': 'Ctrl+0',
 'Run file': 'F5',
 'Start debugging': 'F5',
 'Stop debugging': 'Shift+F5',
 'Pause debugging': 'F6',
 'Step into': 'F11',
 'Step over': 'F10',
 'Step out': 'Shift+F11',
 'Toggle breakpoint': 'F9',
 'Regex tester…': 'Ctrl+Shift+R',
 'Keyboard shortcuts…': 'F1'}


@pytest.fixture
def env(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.geometry("1000x700")
    win = MainWindow(root, Settings(tmp_path / "settings.json"))
    root.update()
    yield root, win
    try:
        win.shell.shutdown()
        root.destroy()
    except tk.TclError:
        pass


def menu_accelerators(menu, path):
    found = {}
    last = menu.index("end")
    if last is None:
        return found
    for i in range(last + 1):
        kind = menu.type(i)
        if kind == "cascade":
            sub = menu.nametowidget(menu.entrycget(i, "menu"))
            found.update(menu_accelerators(sub, path + [menu.entrycget(i, "label")]))
        elif kind == "command" and menu.entrycget(i, "accelerator"):
            found["/".join(path + [menu.entrycget(i, "label")])] = menu.entrycget(i, "accelerator")
    return found


def test_toplevel_bindings_unchanged(env):
    root, _ = env
    got = sorted(s for s in root.bind() if s not in ("<<AppearanceChanged>>", "<FocusIn>"))
    # The app also binds do-nothing patterns for modifier variants of its keys
    # (see shadow_sequences); the keys themselves must all still be there.
    assert set(TOPLEVEL_BINDINGS) <= set(got)
    assert len(got) > len(TOPLEVEL_BINDINGS)


def test_shortcut_tag_keeps_every_binding_it_had(env):
    root, _ = env
    assert set(TAG_BINDINGS) <= set(root.bind_class(APP_SHORTCUT_TAG))


def test_menu_accelerators_unchanged(env):
    _, win = env
    assert menu_accelerators(win.menubar, []) == MENU_ACCELERATORS


def test_palette_shortcuts_unchanged(env):
    _, win = env
    got = {c.name: c.shortcut for c in win._get_all_commands() if c.shortcut}
    assert got == PALETTE_SHORTCUTS

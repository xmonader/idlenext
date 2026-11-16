"""Command palette: fuzzy matching, ranking and keyboard behaviour."""

import tkinter as tk

import pytest

from idlenext.ui import design
from idlenext.ui.dialogs.command_palette import (Command, CommandPalette, fuzzy_match,
                                                 rank_commands)


def test_fuzzy_match_positions_and_misses():
    assert fuzzy_match("", "Anything") == (0.0, [])
    assert fuzzy_match("xyz", "Save File") is None
    assert fuzzy_match("toolong", "abc") is None
    _, pos = fuzzy_match("sf", "Save File")
    assert pos == [0, 5]  # word starts beat any other alignment


def test_fuzzy_prefers_consecutive_run():
    _, pos = fuzzy_match("fil", "Save File As")
    assert pos == [5, 6, 7]
    _, pos = fuzzy_match("SAVE", "Save File")
    assert pos == [0, 1, 2, 3]


def _cmds(log=None):
    mk = lambda n, d="", c="General", s="": Command(n, d, s, (lambda n=n: log.append(n)) if log is not None else (lambda: None), c)  # noqa: E731,E501
    return [mk("Open File…", "open a file", "File", "Ctrl+O"),
            mk("Save File", "write to disk", "File", "Ctrl+S"),
            mk("Toggle Theme", "light or dark", "View"),
            mk("Find in Files…", "search folder", "Search", "Ctrl+Shift+F")]


def test_rank_orders_by_match_quality_and_falls_back_to_description():
    cmds = _cmds()
    names = [c.name for c, _ in rank_commands(cmds, "save")]
    assert names[0] == "Save File"
    # word only present in the description still matches, without highlight
    hit = rank_commands(cmds, "dark")
    assert [c.name for c, _ in hit] == ["Toggle Theme"] and hit[0][1] == []
    assert rank_commands(cmds, "zzzz") == []
    assert len(rank_commands(cmds, "")) == 4


@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    design.apply_appearance(r, "light")
    r.geometry("900x600+100+80")
    r.update()
    done = []
    r.after(150, lambda: done.append(1))  # let the window manager place the window
    while not done:
        r.update()
    yield r
    r.destroy()


def _ranges(pal, tag):
    r = pal.list.tag_ranges(tag)
    return [(str(r[i]), str(r[i + 1])) for i in range(0, len(r), 2)]


def test_palette_highlights_matched_chars_and_shows_chip(root):
    pal = CommandPalette(root, _cmds())
    pal.search_var.set("sf")
    pal.update()
    assert pal._filtered_commands[0].name == "Save File"
    assert _ranges(pal, "match") == [("1.3", "1.4"), ("1.8", "1.9")]
    assert "Ctrl+S" in pal.list.get("1.0", "end")
    assert _ranges(pal, "selected")[0][0] == "1.0"
    pal.close()


def test_palette_keyboard_navigation_and_enter_executes(root):
    log = []
    pal = CommandPalette(root, _cmds(log))
    pal.update()
    pal.search_entry.event_generate("<Down>")
    pal.search_entry.event_generate("<Down>")
    pal.search_entry.event_generate("<Up>")
    assert pal._selected == 1
    pal.search_entry.event_generate("<Return>")
    root.update()
    root.update()
    assert log == ["Save File"]
    assert not pal.winfo_exists()


def test_palette_escape_closes_without_running(root):
    log = []
    pal = CommandPalette(root, _cmds(log))
    pal.update()
    pal.search_entry.event_generate("<Escape>")
    root.update()
    assert not pal.winfo_exists() and log == []


def test_palette_caps_visible_rows_and_is_top_centered(root):
    many = [Command(f"Cmd {i}", "", "", lambda: None) for i in range(40)]
    pal = CommandPalette(root, many)
    pal.update()
    assert pal._list_frame.winfo_height() == 10 * pal._row_h
    assert pal.winfo_rooty() < root.winfo_rooty() + root.winfo_height() // 3
    pal.close()


def test_palette_recolours_on_theme_switch(root):
    pal = CommandPalette(root, _cmds())
    design.apply_appearance(root, "dark")
    root.update()
    assert pal.list.cget("background") == design.DARK["elevated_bg"]
    assert pal.list.tag_cget("selected", "background") == design.DARK["accent_subtle"]
    pal.close()

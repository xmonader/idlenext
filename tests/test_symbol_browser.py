import pytest

from idlenext.ui.symbol_browser import SymbolExtractor


def names(src):
    return [(s.type, s.name) for s in SymbolExtractor().extract(src)]


def test_syntax_error_keeps_surrounding_symbols():
    src = "def good():\n    pass\n\nx = = 3\n\nclass K:\n    def m(self): pass\n"
    got = names(src)
    assert ("function", "good") in got and ("class", "K") in got


def test_half_typed_def_keeps_earlier_symbols():
    src = "import os\n\ndef a():\n    pass\n\ndef b(:\n    return 1\n"
    got = names(src)
    assert ("function", "a") in got and ("import", "os") in got


def test_garbage_and_null_bytes_do_not_raise():
    assert SymbolExtractor().extract("\x00def f(): pass") is not None
    assert SymbolExtractor().extract("(" * 5000) == []
    assert SymbolExtractor().extract("") == []


def test_signature_kwonly_posonly_and_varargs():
    s = SymbolExtractor().extract("def f(a, /, b: int, *args, c, d=1, **kw): pass")[0]
    assert s.signature == "(a, /, b: int, *args, c, d, **kw)"
    s = SymbolExtractor().extract("def g(a, *, k): pass")[0]
    assert s.signature == "(a, *, k)"


def test_async_method_listed():
    cls = SymbolExtractor().extract("class A:\n    async def run(self): pass\n")[0]
    assert [(c.type, c.name) for c in cls.children] == [("method", "run")]


@pytest.fixture
def root():
    import tkinter as tk
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    r.withdraw()
    yield r
    r.destroy()


def test_select_symbol_at_line_picks_exact_symbol_not_substring(root):
    from idlenext.ui.symbol_browser import SymbolBrowser
    b = SymbolBrowser(root)
    b.update_symbols("def running(): pass\n\ndef run(): pass\n")
    b.select_symbol_at_line(3)
    sym = b.selected_symbol
    assert sym.name == "run"


def test_filter_matches_method_name_through_class(root):
    from idlenext.ui.symbol_browser import SymbolBrowser
    b = SymbolBrowser(root)
    b.update_symbols("class Foo:\n    def target(self): pass\n    def other(self): pass\n")
    b.filter_var.set("target")
    shown = [s.name for s in b._node_to_symbol.values()]
    assert shown == ["Foo", "target"]


def test_column_is_character_offset_with_non_ascii_before_symbol():
    src = "é = 1; import os\ns = 'ü✓'; x = 1\nclass K: pass\n"
    syms = {s.name: s for s in SymbolExtractor().extract(src)}
    # `import os` starts at character column 7 (byte offset would be 8)
    assert syms["os"].column == 7
    assert syms["K"].column == 0


def test_method_column_with_non_ascii_class_body():
    src = "class K:\n    x: int = 1\n    def é(self): pass\n"
    k = SymbolExtractor().extract(src)[0]
    assert [(c.name, c.column) for c in k.children] == [("x", 4), ("é", 4)]


def test_non_ascii_same_line_assign_column():
    src = "'héllo'; y = 2\n"
    s = SymbolExtractor().extract(src)[0]
    assert (s.name, s.column) == ("y", 9)  # assignment starts after "'héllo'; "


def test_class_annotated_assignments_and_nested_classes():
    src = ("class Outer:\n    a: int = 1\n    b: str\n    class Inner:\n"
           "        c: float = 2.0\n        def m(self): pass\n    def f(self): pass\n")
    outer = SymbolExtractor().extract(src)[0]
    assert [(c.type, c.name) for c in outer.children] == [
        ("variable", "a"), ("variable", "b"), ("class", "Inner"), ("method", "f")]
    inner = outer.children[2]
    assert inner.parent == "Outer"
    assert [(c.type, c.name) for c in inner.children] == [("variable", "c"), ("method", "m")]
    assert [d.name for d in outer.descendants()] == ["a", "b", "Inner", "c", "m", "f"]


def test_module_level_annotated_assignment():
    got = names("MAX: int = 3\nname: str = 'x'\n")
    assert got == [("constant", "MAX"), ("variable", "name")]


# --- outline UI ---------------------------------------------------------------

SRC = ("import os\nMAX = 1\nname = 2\n\ndef fn(a, b) -> int:\n    return a\n\n"
       "class K:\n    x: int = 0\n    def meth(self): pass\n")


@pytest.fixture
def browser(root):
    from idlenext.ui import design
    from idlenext.ui.symbol_browser import SymbolBrowser
    design.apply_appearance(root, "light")
    b = SymbolBrowser(root)
    b.pack(fill="both", expand=True)
    root.update()
    yield b
    b.destroy()


def badge_kinds(b):
    """Kind of each badge image in display order."""
    by_name = {img.name: kind for kind, img in b._badges.items()}
    return [by_name[v[1].split("#")[0]] for v in b.text.dump("1.0", "end", image=True)]


def row_text(b):
    return b.text.get("1.0", "end-1c")


def test_every_kind_gets_its_own_badge(browser):
    b = browser
    b.update_symbols(SRC)
    b._toggle(b._rows[0])  # expand Imports
    kinds = badge_kinds(b)
    assert kinds == ["import", "constant", "variable", "function", "class", "variable",
                     "method"]
    assert len({b._badges[k].name for k in b._badges}) == len(b._badges)


def test_no_text_prefixes_and_signature_is_muted(browser):
    b = browser
    b.update_symbols(SRC)
    text = row_text(b)
    assert "[f]" not in text and "[C]" not in text
    assert "fn(a, b)" in text
    sig_ranges = b.text.tag_ranges("sig")
    assert sig_ranges and b.text.get(sig_ranges[0], sig_ranges[1]).startswith("(a, b)")
    assert b.text.tag_cget("sig", "foreground") == b._tokens["text_muted"]
    assert b.text.tag_cget("name", "foreground") == b._tokens["text"]


def test_imports_group_collapsed_and_muted_by_default(browser):
    b = browser
    b.update_symbols(SRC)
    assert "os" not in row_text(b).replace("Imports", "")
    assert b._rows[0].label.startswith("Imports") and b._rows[0].muted
    b._toggle(b._rows[0])
    assert "os" in row_text(b)


def test_empty_states(browser):
    b = browser
    b.update_symbols("")
    assert b.empty_label.winfo_manager() == "place"
    assert b.empty_label.cget("text") == "No symbols"
    b.update_symbols("def a(): pass\n")
    assert b.empty_label.winfo_manager() == ""
    b.filter_var.set("zzz")
    assert b.empty_label.cget("text") == "No matching symbols"


def test_placeholder_is_not_a_filter(browser, root):
    b = browser
    # Focus events come from the window manager; drive the state explicitly
    # so the result does not depend on the display's real focus.
    b._on_filter_focus_out()
    b.update_symbols("def filter_symbols(): pass\ndef other(): pass\n")
    assert b.filter_entry.get() == "Filter symbols"
    assert b.filter_var.get() == ""
    assert len(b._rows) == 2
    # focusing clears the placeholder without filtering anything
    b._on_filter_focus_in()
    assert b.filter_entry.get() == "" and len(b._rows) == 2
    # typing filters; clearing restores placeholder when unfocused
    b.filter_entry.insert(0, "oth")
    assert b.filter_var.get() == "oth" and len(b._rows) == 1
    b._on_filter_focus_out()
    b._clear_filter()
    assert b.filter_var.get() == "" and len(b._rows) == 2
    b._on_filter_focus_out()
    assert b.filter_entry.get() == "Filter symbols" and b.filter_var.get() == ""


def test_clear_button_visible_only_with_text(browser):
    b = browser
    assert b.clear_button.winfo_manager() == ""
    b.filter_var.set("x")
    assert b.clear_button.winfo_manager() == "pack"
    b.filter_var.set("")
    assert b.clear_button.winfo_manager() == ""


def test_current_symbol_highlight_follows_cursor(browser):
    b = browser
    b.update_symbols(SRC)
    b.select_symbol_at_line(10)  # inside K.meth
    assert b.selected_symbol.name == "meth"
    r = b.text.tag_ranges("selected")
    assert len(r) == 2 and "meth" in b.text.get(r[0], r[1])


def test_collapsed_class_reopens_to_show_current_member(browser):
    b = browser
    b.update_symbols(SRC)
    cls = next(r for r in b._rows if r.symbol and r.symbol.name == "K")
    b._toggle(cls, False)
    assert "meth" not in row_text(b)
    b.select_symbol_at_line(10)
    assert b.selected_symbol.name == "meth"


def test_long_rows_are_ellipsized_to_panel_width(browser, root):
    from idlenext.ui import design
    b = browser
    long = "def " + "very_long_function_name_" * 4 + "(" + ", ".join(f"arg{i}" for i in range(12)) + "): pass\n"
    b.update_symbols(long)
    root.update()
    line = b.text.get("1.0", "1.end")
    assert "\u2026" in line
    ui = design.font(b, "ui")
    assert ui.measure(line.strip()) <= b.text.winfo_width()


def test_theme_switch_recolours_rows(browser, root):
    from idlenext.ui import design
    b = browser
    b.update_symbols(SRC)
    old_badge = b._badges["function"].name
    old_text = b.text.tag_cget("name", "foreground")
    old_bg = b.text.cget("background")
    design.apply_appearance(root, "dark")
    root.update()
    assert b._badges["function"].name != old_badge
    assert b.text.tag_cget("name", "foreground") != old_text
    assert b.text.cget("background") != old_bg
    assert b.text.cget("background") == design.current(b)["sidebar_bg"]
    assert b.filter_box.cget("background") == design.current(b)["input_bg"]
    assert badge_kinds(b) == ["constant", "variable", "function", "class", "variable", "method"]


def test_filter_border_turns_accent_on_focus(browser, root):
    b = browser
    t = b._tokens
    assert b.filter_border.cget("background") == t["border"]
    root.deiconify()
    root.update()
    b.filter_entry.focus_force()
    root.update()
    b._paint_filter_state()
    assert b.filter_border.cget("background") == t["accent"]


def test_class_rows_do_not_show_bases(browser):
    b = browser
    b.update_symbols("import tk\nclass Foo(tk.Canvas):\n    def m(self): pass\n")
    b.update()
    shown = b.text.get("1.0", "end")
    assert "Foo" in shown and "tk.Canvas" not in shown
    assert "(self)" in shown

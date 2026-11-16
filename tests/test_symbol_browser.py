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
    sym = b._node_to_symbol[b.tree.selection()[0]]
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

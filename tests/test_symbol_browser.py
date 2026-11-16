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

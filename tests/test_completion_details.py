"""Names show at once; signatures and docstrings are fetched later, for visible rows only."""

import pytest

from idlenext.core.settings import Settings
from idlenext.services.completion.completer import Completer
from idlenext.services.completion.popup import MAX_ROWS
from idlenext.ui.editor import CodeEditor
from tests.test_completion_dismiss import pump

pytest.importorskip("jedi")


def test_the_name_list_comes_without_signatures_or_docstrings():
    found = Completer().get_completions("import os\nos.getcw", 2, 8)
    assert [c.name for c in found] == ["getcwd", "getcwdb"]
    assert [(c.signature, c.docstring) for c in found] == [("", ""), ("", "")]


@pytest.fixture
def editor(root, tmp_path):
    root.geometry("700x500")
    ed = CodeEditor(root, settings=Settings(tmp_path / "s.json"))
    ed.pack(fill="both", expand=True)
    root.deiconify()
    root.update()
    ed.text.focus_force()
    root.update()
    yield root, ed
    if ed.winfo_exists():
        ed.destroy()


def test_visible_rows_get_details_and_so_do_rows_scrolled_to(editor):
    root, ed = editor
    ed.set_text("import os\nos.")
    ed.text.mark_set("insert", "end-1c")
    ed.text.event_generate("<Control-space>")
    popup = ed._completion_popup
    pump(root, popup.is_visible, 20)
    rows = popup._completions
    assert len(rows) > 100
    pump(root, lambda: all(c.docstring for c in rows[:3]), 20)
    assert rows[0].docstring and popup.docstring_label.cget("text")
    assert not any(c.docstring or c.signature for c in rows[MAX_ROWS + 1:])
    for _ in range(40):
        ed.text.event_generate("<KeyPress>", keysym="Down", when="now")
        root.update()
    chosen = popup.get_current_completion()
    assert chosen is rows[40]
    pump(root, lambda: all(c.resolve is None for c in rows[31:41]), 20)
    assert chosen.resolve is None
    described = [(i, c) for i, c in enumerate(rows[31:41], 32) if c.signature]
    assert described
    for line, comp in described:
        assert comp.signature in popup.listbox.get(f"{line}.0", f"{line}.end")
    assert popup.get_current_completion() is chosen


def test_the_app_warms_jedi_up_once_in_the_background(root, tmp_path, monkeypatch):
    from idlenext.ui.main_window import MainWindow

    monkeypatch.setattr(Completer, "_warmed", None, raising=False)
    window = MainWindow(root, Settings(tmp_path / "s.json"), start_empty=True)
    try:
        pump(root, lambda: Completer._warmed is not None, 5)
        thread = Completer._warmed
        assert thread is not None and thread.daemon
        thread.join(30)
        assert not thread.is_alive()
        Completer.warm_up()
        assert Completer._warmed is thread
    finally:
        window.destroy()

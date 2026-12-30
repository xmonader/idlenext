"""One arrow key press in the editor moves the cursor one step."""

import pytest

from idlenext.ui.editor import CodeEditor


@pytest.mark.parametrize("key, end", [
    ("Left", "2.2"), ("Right", "2.4"), ("Up", "1.3"), ("Down", "3.3"),
])
def test_an_arrow_key_moves_one_step(root, key, end):
    ed = CodeEditor(root)
    ed.pack(fill="both", expand=True)
    root.deiconify()
    root.update()
    ed.set_text("abcdef\nabcdef\nabcdef")
    ed.text.mark_set("insert", "2.3")
    ed.text.focus_force()
    root.update()
    ed.text.event_generate("<KeyPress>", keysym=key, when="now")
    assert ed.text.index("insert") == end
    ed.destroy()

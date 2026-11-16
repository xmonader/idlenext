import tkinter as tk

from idlenext.ui.minimap import Minimap
from tests.tk_fixtures import root  # noqa: F401


def setup(root, nlines):
    root.geometry("400x300")
    t = tk.Text(root, width=20)
    m = Minimap(root, t, width=80, height=200)
    m.pack(side="right")
    t.pack(side="left", fill="y")
    root.deiconify()
    root.update()
    t.insert("1.0", "\n".join(f"x = {i}" for i in range(nlines)))
    return t, m


def test_schedule_update_coalesces(root):
    t, m = setup(root, 10)
    calls = []
    m.update = lambda: calls.append(1)
    for _ in range(50):
        m.schedule_update(10)
    root.after(100, root.quit)
    root.mainloop()
    assert calls == [1]


def test_destroy_cancels_pending(root):
    t, m = setup(root, 10)
    m.schedule_update(10)
    pending = m._pending_update
    m.destroy()
    assert m._pending_update is None
    root.update()  # would raise/report if callback still fired


def test_large_file_spans_whole_document_and_is_bounded(root):
    t, m = setup(root, 50000)
    reads = []
    orig = t.get
    t.get = lambda *a: (reads.append(a), orig(*a))[1]
    m.update()
    h = m.winfo_height()
    assert len(reads) <= h + 1  # bounded by canvas height, not 50k lines
    ys = [m.coords(i)[1] for i in m.find_withtag("code")]
    assert max(ys) > h * 0.9  # draws all the way down, not just the first h lines


def test_small_file_draws_each_line(root):
    t, m = setup(root, 5)
    m.update()
    assert len(m.find_withtag("code")) == 5

import pytest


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


def test_old_timer_does_not_clear_newer_message(root):
    from idlenext.ui.status_bar import StatusBar
    sb = StatusBar(root)
    sb.set_message("first", duration=50)
    sb.set_message("second")  # persistent
    root.after(150, root.quit)
    root.mainloop()
    assert sb.message_var.get() == "second"


def test_timed_message_clears(root):
    from idlenext.ui.status_bar import StatusBar
    sb = StatusBar(root)
    sb.set_message("x", duration=30)
    root.after(120, root.quit)
    root.mainloop()
    assert sb.message_var.get() == ""

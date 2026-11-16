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


def test_item_updates_show_in_labels(root):
    from idlenext.ui.status_bar import StatusBar
    sb = StatusBar(root)
    sb.set_position(12, 5)
    sb.set_indent(False, 4)
    sb.set_encoding("utf-8")
    sb.set_newline("\r\n")
    assert sb.position_var.get() == "Ln 12, Col 5"
    assert sb.indent_var.get() == "Spaces: 4"
    assert sb.encoding_var.get() == "UTF-8"
    assert sb.newline_var.get() == "CRLF"
    sb.set_indent(True, 8)
    assert sb.indent_var.get() == "Tabs: 8"
    sb.set_newline("\n")
    assert sb.newline_var.get() == "LF"


def test_position_click_invokes_goto_callback(root):
    from idlenext.ui.status_bar import StatusBar
    sb = StatusBar(root)
    sb.pack(fill="x")
    root.geometry("700x60")
    calls = []
    sb.set_callbacks(on_goto_line=lambda: calls.append("goto"))
    root.deiconify()
    root.update()
    sb.position_label.event_generate("<Button-1>", x=2, y=2)
    assert calls == ["goto"]
    assert sb.position_label.clickable and not sb.encoding_label.clickable


def test_running_state_shows_stop_and_click_stops(root):
    from idlenext.ui.status_bar import StatusBar
    sb = StatusBar(root)
    sb.pack(fill="x")
    root.geometry("700x60")
    stopped = []
    sb.set_callbacks(on_stop=lambda: stopped.append(1))
    root.deiconify()
    root.update()
    assert not sb.run_label.winfo_manager() and not sb.stop_label.winfo_manager()
    sb.set_running("hello.py")
    root.update()
    assert sb.run_var.get() == "● Running hello.py"
    assert sb.stop_label.winfo_manager()
    sb.stop_label.event_generate("<Button-1>", x=2, y=2)
    assert stopped == [1]
    sb.set_running(None)
    assert not sb.run_label.winfo_manager() and not sb.stop_label.winfo_manager()


def test_debug_state_and_optional_items(root):
    from idlenext.ui.status_bar import StatusBar
    sb = StatusBar(root)
    sb.set_debug_state("Debugging — paused at line 7")
    assert sb.debug_label.winfo_manager()
    sb.set_debug_state(None)
    assert not sb.debug_label.winfo_manager()
    sb.set_mode(False)
    assert sb.mode_label.winfo_manager() and sb.mode_var.get() == "OVR"
    sb.set_mode(True)
    assert not sb.mode_label.winfo_manager()


def test_message_kind_colours_follow_theme(root):
    from idlenext.ui import design
    from idlenext.ui.status_bar import StatusBar
    design.apply_appearance(root, "light")
    sb = StatusBar(root)
    sb.set_message("Saved /x/a.py")
    assert sb.message_label.cget("foreground") == design.LIGHT["success"]
    assert sb.message_icon.cget("text") == "✓"
    sb.set_message("Could not open file")
    assert sb.message_label.cget("foreground") == design.LIGHT["error"]
    design.apply_appearance(root, "dark")
    root.update()
    assert sb.message_label.cget("foreground") == design.DARK["error"]
    assert sb.cget("background") == design.DARK["window_bg"]

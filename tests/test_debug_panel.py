"""Tk tests for DebugPanel."""

import tkinter as tk

import pytest

from idlenext.services.debugger.debugger import DebugEvent, StackFrame
from idlenext.ui.debug_panel import DebugPanel


@pytest.fixture
def panel():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    p = DebugPanel(root)
    p.pack()
    yield p
    root.destroy()


def frame(name, **loc):
    return StackFrame(filename="/x/" + name + ".py", lineno=1, function=name, locals={k: (repr(v), type(v).__name__) for k, v in loc.items()}, globals={})


def names(p):
    node = p.variables_tree.get_children()[0]
    return [p.variables_tree.item(c, "text") for c in p.variables_tree.get_children(node)]


def test_selecting_outer_frame_shows_its_variables(panel):
    stack = [frame("outer", a=1), frame("inner", b=2)]  # outermost first
    panel.on_debug_event(DebugEvent(type="line", stack=stack))
    assert names(panel) == ["b"]
    panel.stack_list.selection_clear(0, tk.END)
    panel.stack_list.selection_set(1)  # innermost-first listing: index 1 = outer
    panel._on_stack_item_select(None)
    assert names(panel) == ["a"]


def test_long_repr_is_truncated(panel):
    panel.on_debug_event(DebugEvent(type="line", stack=[frame("f", big="x" * 5000)]))
    node = panel.variables_tree.get_children()[0]
    child = panel.variables_tree.get_children(node)[0]
    assert len(panel.variables_tree.item(child, "values")[0]) <= 103


def test_output_event_does_not_change_state(panel):
    panel.on_debug_event(DebugEvent(type="line", stack=[frame("f", a=1)]))
    panel.on_debug_event(DebugEvent(type="output", stream="stdout", text="hi"))
    assert names(panel) == ["a"]
    assert str(panel.btn_step.cget("state")) == "normal"


def test_breakpoint_list_uses_basename(panel):
    panel.update_breakpoints({"/a/b/c.py": [3, 1]})
    assert panel.breakpoints_list.get(0, tk.END) == ("c.py:1", "c.py:3")


def test_buttons_disabled_until_paused_and_stop_after_start(panel):
    states = lambda: {n: str(getattr(panel, n).cget("state")) for n in
                      ("btn_continue", "btn_step", "btn_step_over", "btn_step_out", "btn_stop")}
    assert set(states().values()) == {"disabled"}
    panel.on_debug_start()
    assert states()["btn_stop"] == "normal" and states()["btn_continue"] == "disabled"
    panel.on_debug_event(DebugEvent(type="line", filename="/x/a.py", lineno=3,
                                    stack=[frame("main", a=1)]))
    assert set(states().values()) == {"normal"}
    panel.on_debug_event(DebugEvent(type="finished"))
    assert set(states().values()) == {"disabled"}


def test_toolbar_buttons_invoke_callbacks(panel):
    calls = []
    panel.set_callbacks(on_continue=lambda: calls.append("c"),
                        on_step=lambda: calls.append("i"),
                        on_step_over=lambda: calls.append("o"),
                        on_step_out=lambda: calls.append("u"),
                        on_stop=lambda: calls.append("s"))
    panel.on_debug_event(DebugEvent(type="line", filename="/x/a.py", lineno=1,
                                    stack=[frame("main")]))
    for b in (panel.btn_continue, panel.btn_step, panel.btn_step_over,
              panel.btn_step_out, panel.btn_stop):
        b.invoke()
    assert calls == ["c", "i", "o", "u", "s"]


def test_empty_states_follow_content(panel):
    panel.update()
    assert panel._stack_empty.winfo_manager() == "place"
    assert panel._vars_empty.cget("text") == "Not debugging"
    assert panel._bp_empty.cget("text") == "No breakpoints"
    panel.update_breakpoints({"/x/c.py": [2]})
    panel.on_debug_event(DebugEvent(type="line", filename="/x/a.py", lineno=1,
                                    stack=[frame("main", a=1)]))
    assert not panel._stack_empty.winfo_manager()
    assert not panel._vars_empty.winfo_manager()
    assert not panel._bp_empty.winfo_manager()
    panel.on_debug_event(DebugEvent(type="stopped"))
    assert panel._stack_empty.winfo_manager() == "place"
    assert not panel._bp_empty.winfo_manager()


def test_listbox_colours_follow_appearance(panel):
    from idlenext.ui import design
    root = panel.winfo_toplevel()
    design.apply_appearance(root, "dark")
    root.update()
    assert panel.stack_list.cget("background") == design.DARK["sidebar_bg"]
    assert panel.breakpoints_list.cget("selectbackground") == design.DARK["selection_bg"]
    design.apply_appearance(root, "light")
    root.update()
    assert panel.stack_list.cget("background") == design.LIGHT["sidebar_bg"]
    assert panel.stack_list.cget("foreground") == design.LIGHT["text"]

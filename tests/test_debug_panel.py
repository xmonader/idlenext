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
    return StackFrame(filename="/x/" + name + ".py", lineno=1, function=name, locals=loc, globals={})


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


def test_huge_container_repr_is_bounded(panel):
    panel.on_debug_event(DebugEvent(type="line", stack=[frame("f", big=list(range(5_000_000)))]))
    node = panel.variables_tree.get_children()[0]
    child = panel.variables_tree.get_children(node)[0]
    assert len(panel.variables_tree.item(child, "values")[0]) <= 103


def test_breakpoint_list_uses_basename(panel):
    panel.update_breakpoints({"/a/b/c.py": [3, 1]})
    assert panel.breakpoints_list.get(0, tk.END) == ("c.py:1", "c.py:3")

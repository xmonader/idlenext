"""Tab and Ctrl+Space at the shell prompt complete from the live worker, by key events."""

import gc

import pytest

from idlenext.core.settings import Settings
from idlenext.ui.shell import PythonShell
from tests.test_completion_dismiss import pump

TRAP = """\
ran = []
class Trap:
    plain_attr = 1
    @property
    def prop(self):
        ran.append('property'); return self
    def __getattr__(self, name):
        ran.append('getattr'); return self
    def __dir__(self):
        ran.append('dir'); return []
trap = Trap()
def make():
    ran.append('call'); return trap
"""


@pytest.fixture
def shell(root, tmp_path):
    root.geometry("700x500")
    sh = PythonShell(root, settings=Settings(tmp_path / "s.json"))
    sh.pack(fill="both", expand=True)
    root.deiconify()
    root.update()
    sh.text.focus_force()
    root.update()
    yield root, sh
    sh.shutdown()
    sh.destroy()
    # Dead Tk fonts must be finalized here: on the completion thread each one
    # waits a second for a main loop that tests do not run
    gc.collect()


def run(root, sh, source):
    sh.run_code(source, show_code=False)
    pump(root, lambda: not sh.is_running(), 20)
    assert not sh.is_running()


def press(root, sh, *keysyms, state=0):
    for keysym in keysyms:
        sh.text.event_generate("<KeyPress>", keysym=keysym, state=state, when="now")
        sh.text.event_generate("<KeyRelease>", keysym=keysym, state=state, when="now")
        root.update()


def type_text(root, sh, text):
    names = {".": "period", "_": "underscore", " ": "space", "(": "parenleft",
             ")": "parenright"}
    press(root, sh, *[names.get(c, c) for c in text])


def current(sh):
    return sh.text.get("prompt_end", "end-1c")


def offered(root, sh, text, key="Tab", state=0):
    """Type ``text``, press the completion key and return the names shown.

    Returns once the request is answered, also when the answer has no names
    and no popup opens.
    """
    completion = sh.completion
    sh._set_command("")
    type_text(root, sh, text)
    asked_before = completion._request_id
    press(root, sh, key, state=state)
    assert completion._request_id != asked_before, "the key asked for nothing"
    pump(root, lambda: completion._asked is None, 30)
    assert completion._asked is None, "no answer to the completion request"
    return [c.name for c in completion.popup._completions]


def test_tab_completes_attributes_of_an_object_that_lives_in_the_shell(shell):
    root, sh = shell
    run(root, sh, "class Box:\n    contents = 3\n    colour = 'red'\nmybox = Box()")
    assert offered(root, sh, "mybox.co") == ["colour", "contents"]
    press(root, sh, "n")
    assert [c.name for c in sh.completion.popup._completions] == ["contents"]
    press(root, sh, "Tab")
    assert current(sh) == "mybox.contents"
    assert not sh.completion.popup.is_visible()


def test_ctrl_space_completes_names_and_return_accepts_without_running(shell):
    root, sh = shell
    run(root, sh, "zebratotal = 1\nzebracount = 2")
    assert offered(root, sh, "zebra", "space", 0x4) == ["zebracount", "zebratotal"]
    press(root, sh, "Down", "Return")
    assert current(sh) == "zebratotal"
    assert not sh.is_running()


def test_escape_closes_the_popup_and_keeps_the_line(shell):
    root, sh = shell
    run(root, sh, "zebratotal = 1")
    assert offered(root, sh, "zebrat") == ["zebratotal"]
    press(root, sh, "Escape")
    assert not sh.completion.popup.is_visible()
    assert current(sh) == "zebrat"


@pytest.mark.parametrize("typed", ["", "    "])
def test_tab_on_a_blank_prefix_inserts_a_tab(shell, typed):
    root, sh = shell
    type_text(root, sh, typed)
    press(root, sh, "Tab")
    assert current(sh) == typed + "\t"
    assert not sh.completion.popup.is_visible()


def test_completing_never_runs_user_code(shell):
    root, sh = shell
    run(root, sh, TRAP)
    assert "plain_attr" in offered(root, sh, "trap.")
    for text in ("trap.prop.", "trap.missing.", "make()."):
        offered(root, sh, text)
        press(root, sh, "Escape")
    sh._set_command("")
    run(root, sh, "print('ran:', ran)")
    assert "ran: []" in sh.text.get("1.0", "end")


def test_a_busy_worker_falls_back_to_jedi_on_the_shell_history(shell):
    pytest.importorskip("jedi")
    root, sh = shell
    for line in ("import os", "import time; time.sleep(60)"):
        sh._set_command(line)
        press(root, sh, "Return")
        if "sleep" not in line:
            pump(root, lambda: not sh.is_running(), 20)
    assert sh.is_running()
    found = offered(root, sh, "os.getcw")
    assert found == ["getcwd", "getcwdb"], (sh.text.get("1.0", "end"), current(sh))


def test_tab_is_plain_input_while_a_program_reads(shell):
    root, sh = shell
    sh.run_code("print(repr(input()))", show_code=False)
    pump(root, lambda: sh._reading is not None, 20)
    type_text(root, sh, "ab")
    press(root, sh, "Tab")
    assert current(sh) == "ab\t"
    assert not sh.completion.popup.is_visible()


def test_tab_on_an_indented_continuation_line_indents(shell):
    root, sh = shell
    block = "for i in range(2):\n    print(i)\n    "
    sh._set_command(block)
    press(root, sh, "Tab")
    assert current(sh) == block + "\t"
    assert sh.completion._asked is None and not sh.completion.popup.is_visible()

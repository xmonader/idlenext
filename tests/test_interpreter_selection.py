"""Storage of the interpreter choice: per project, global fallback."""

import os

from idlenext.core import interpreters as ip
from idlenext.core.interpreter_selection import InterpreterSelection
from idlenext.core.project import Project
from idlenext.core.settings import Settings


def make(tmp_path, with_project=True):
    settings = Settings(tmp_path / "settings.json")
    holder = {"p": Project(tmp_path / "proj") if with_project else None}
    (tmp_path / "proj").mkdir(exist_ok=True)
    sel = InterpreterSelection(settings, lambda: holder["p"])
    return settings, holder, sel


def test_initial_value_is_automatic(tmp_path):
    _, _, sel = make(tmp_path)
    assert sel.choice == ip.AUTO


def test_project_choice_is_saved_with_the_project_not_globally(tmp_path):
    settings, holder, sel = make(tmp_path)
    sel.set_choice("/opt/py/bin/python3.11")
    assert settings.get("python_interpreter") == "auto"
    again = Project(tmp_path / "proj")
    assert again.python_interpreter == "/opt/py/bin/python3.11"
    holder["p"] = Project(tmp_path / "other")
    assert sel.choice == ip.AUTO


def test_no_project_uses_and_saves_the_global_default(tmp_path):
    settings, _, sel = make(tmp_path, with_project=False)
    sel.set_choice("/opt/py/bin/python3.9")
    assert Settings(tmp_path / "settings.json").get("python_interpreter") == \
        "/opt/py/bin/python3.9"
    assert sel.choice == "/opt/py/bin/python3.9"


def test_project_without_own_choice_follows_global_default(tmp_path):
    settings, _, sel = make(tmp_path)
    settings.set("python_interpreter", "/g/python")
    assert sel.choice == "/g/python"


def test_listeners_hear_changes_and_resolve_uses_project_root(tmp_path):
    _, _, sel = make(tmp_path)
    heard = []
    sel.add_listener(lambda: heard.append(sel.choice))
    sel.set_choice(os.path.realpath(os.sys.executable))
    assert heard == [os.path.realpath(os.sys.executable)]
    assert sel.resolve().path == os.path.realpath(os.sys.executable)


def test_unreadable_stored_value_falls_back_to_automatic(tmp_path):
    (tmp_path / "settings.json").write_text('{"python_interpreter": 5}')
    assert Settings(tmp_path / "settings.json").get("python_interpreter") == "auto"

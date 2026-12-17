"""Choosing a project must not wait for a running Jedi lookup."""

import threading

from idlenext.services.completion.completer import Completer


def test_set_project_path_returns_while_a_lookup_holds_jedi(tmp_path):
    c = Completer()
    held, release = threading.Event(), threading.Event()

    def long_lookup():
        with c._jedi_lock:
            held.set()
            release.wait(10)

    lookup = threading.Thread(target=long_lookup)
    lookup.start()
    assert held.wait(5)
    done = threading.Event()
    caller = threading.Thread(target=lambda: (c.set_project_path(str(tmp_path)), done.set()))
    caller.start()
    try:
        assert done.wait(2), "set_project_path waited for the lookup"
    finally:
        release.set()
        lookup.join(5)
        caller.join(5)


def test_project_change_applies_to_the_next_lookup(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    for folder, name in ((first, "only_first"), (second, "only_second")):
        folder.mkdir()
        (folder / "shared_mod.py").write_text(f"def {name}(): pass\n", encoding="utf-8")
    c = Completer()
    source = "import shared_mod\nshared_mod.only"

    def names():
        return [x.name for x in c.get_completions(source, 2, len("shared_mod.only"), None)]

    c.set_project_path(str(first))
    assert "only_first" in names()
    c.set_project_path(str(second))
    assert "only_second" in names() and "only_first" not in names()
    c.set_project_path(None)
    assert "only_second" not in names()

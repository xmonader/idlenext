"""Encoding handling: PEP 263 cookies, BOMs, unencodable text on save."""

import tkinter as tk
from tkinter import messagebox

import pytest

from idlenext.core import textio
from idlenext.core.settings import Settings
from idlenext.ui.main_window import MainWindow


@pytest.fixture
def env(tmp_path, monkeypatch):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    win = MainWindow(root, Settings(tmp_path / "settings.json"))
    win.warnings = []
    win.questions = []
    win.answer = True
    monkeypatch.setattr(messagebox, "showwarning", lambda *a, **k: win.warnings.append(a[1]))
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **k: win.warnings.append(a[1]))

    def ask(*a, **k):
        win.questions.append(a[1])
        return win.answer
    monkeypatch.setattr(messagebox, "askyesno", ask)
    yield root, win
    try:
        win.shell.shutdown()
        root.destroy()
    except tk.TclError:
        pass


def open_bytes(win, path, raw):
    path.write_bytes(raw)
    win._open_file(str(path))
    tab_id = win.tab_manager.get_current_tab_id()
    return tab_id, win._editors[tab_id]


def edit(win, tab_id, editor, text, index="end"):
    editor.text.insert(index, text)
    editor.modified = True
    win.tab_manager.set_modified(tab_id, True)


def test_cp1251_cookie_is_honoured_and_round_trips(env, tmp_path):
    root, win = env
    f = tmp_path / "ru.py"
    raw = '# -*- coding: cp1251 -*-\nname = "Привет"\n'.encode("cp1251")
    tab, ed = open_bytes(win, f, raw)

    assert 'name = "Привет"' in ed.get_text()
    assert ed.file_encoding == "cp1251"
    assert win.warnings == []
    edit(win, tab, ed, "x = 1\n")
    assert win._do_save(tab, str(f))
    assert f.read_bytes() == raw + b"x = 1\n"


def test_bom_wins_over_cookie(env, tmp_path):
    root, win = env
    f = tmp_path / "b.py"
    raw = b"\xef\xbb\xbf" + "# coding: cp1251\nname = 'é'\n".encode("utf-8")
    tab, ed = open_bytes(win, f, raw)

    assert "name = 'é'" in ed.get_text()
    assert ed.file_encoding == "utf-8-sig"
    edit(win, tab, ed, "y = 2\n")
    assert win._do_save(tab, str(f))
    assert f.read_bytes() == raw + b"y = 2\n"


def test_unknown_cookie_falls_back_with_warning(env, tmp_path):
    root, win = env
    f = tmp_path / "u.py"
    tab, ed = open_bytes(win, f, "# coding: klingon-9\nname = 'é'\n".encode("utf-8"))

    assert "name = 'é'" in ed.get_text()
    assert len(win.warnings) == 1 and "klingon-9" in win.warnings[0]


def test_wrong_cookie_falls_back_and_save_keeps_bytes(env, tmp_path):
    root, win = env
    f = tmp_path / "w.py"
    raw = "# coding: utf-8\nname = 'caf\xe9'\n".encode("latin-1")
    tab, ed = open_bytes(win, f, raw)

    assert "café" in ed.get_text()
    assert len(win.warnings) == 1 and "utf-8" in win.warnings[0]
    edit(win, tab, ed, "z = 3\n")
    assert win._do_save(tab, str(f))
    assert f.read_bytes() == raw + b"z = 3\n"


def test_latin1_file_with_arrow_offers_utf8(env, tmp_path):
    root, win = env
    f = tmp_path / "l.py"
    tab, ed = open_bytes(win, f, "name = 'caf\xe9'\n".encode("latin-1"))
    win.warnings.clear()
    edit(win, tab, ed, "# → next\n")

    assert win._do_save(tab, str(f)) is True

    assert len(win.questions) == 1 and "UTF-8" in win.questions[0]
    assert f.read_text(encoding="utf-8") == "name = 'café'\n# → next\n"
    assert ed.file_encoding == "utf-8"
    assert not win.tab_manager.is_modified(tab)
    # saving again no longer asks
    edit(win, tab, ed, "q = 1\n")
    assert win._do_save(tab, str(f))
    assert len(win.questions) == 1


def test_declining_utf8_keeps_file_and_dirty_tab(env, tmp_path):
    root, win = env
    f = tmp_path / "l.py"
    raw = "name = 'caf\xe9'\n".encode("latin-1")
    tab, ed = open_bytes(win, f, raw)
    edit(win, tab, ed, "# →\n")
    win.answer = False

    assert win._do_save(tab, str(f)) is False

    assert f.read_bytes() == raw
    assert win.tab_manager.is_modified(tab)


def test_cookie_updated_when_switching_to_utf8(env, tmp_path):
    root, win = env
    f = tmp_path / "c.py"
    tab, ed = open_bytes(win, f, "# -*- coding: latin-1 -*-\nname = 'caf\xe9'\n".encode("latin-1"))
    edit(win, tab, ed, "arrow = '→'\n")

    assert win._do_save(tab, str(f))

    saved = f.read_bytes()
    assert saved.startswith(b"# -*- coding: utf-8 -*-\n")
    compile(saved, str(f), "exec")  # Python reads the file with the cookie it now has
    assert "→" in saved.decode("utf-8")


def test_changing_cookie_in_buffer_changes_save_encoding(env, tmp_path):
    root, win = env
    f = tmp_path / "k.py"
    tab, ed = open_bytes(win, f, "# coding: utf-8\nname = 'Привет'\n".encode("utf-8"))
    ed.text.delete("1.0", "1.end")
    ed.text.insert("1.0", "# coding: cp1251")
    ed.modified = True
    win.tab_manager.set_modified(tab, True)

    assert win._do_save(tab, str(f))

    assert f.read_bytes() == "# coding: cp1251\nname = 'Привет'\n".encode("cp1251")
    assert ed.file_encoding == "cp1251"


class TestTextio:
    def test_find_cookie_rules(self):
        assert textio.find_cookie("# vim: set fileencoding=koi8-r :\n") == "koi8-r"
        assert textio.find_cookie("#!/usr/bin/python\n# coding: latin-1\n") == "latin-1"
        assert textio.find_cookie("x = 1\n# coding: latin-1\n") is None
        assert textio.find_cookie("x = 'coding: latin-1'\n") is None

    def test_set_cookie_only_touches_cookie_line(self):
        text = "#!/bin/py\n# -*- coding: latin-1 -*-\nx = 'coding: latin-1'\n"
        assert textio.set_cookie(text, "utf-8") == (
            "#!/bin/py\n# -*- coding: utf-8 -*-\nx = 'coding: latin-1'\n")

    def test_normalize_rejects_non_text_codecs(self):
        assert textio.normalize_encoding("rot13") is None
        assert textio.normalize_encoding("nope") is None
        assert textio.normalize_encoding("CP1251") == "cp1251"

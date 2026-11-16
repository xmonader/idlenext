"""Tests for CLI argument handling."""

import os

from idlenext.__main__ import resolve_cli_files


def test_skips_missing_and_directories(tmp_path, capsys, monkeypatch):
    (tmp_path / "a.py").write_text("x", encoding="utf-8")
    (tmp_path / "d").mkdir()
    monkeypatch.chdir(tmp_path)
    got = resolve_cli_files(["a.py", "missing.py", "d"])
    assert got == [str(tmp_path / "a.py")]
    err = capsys.readouterr().err
    assert "missing.py" in err and "directory" in err
    assert os.path.isabs(got[0])


def test_no_args():
    assert resolve_cli_files([]) == []

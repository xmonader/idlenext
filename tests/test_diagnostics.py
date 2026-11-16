"""Tests for the diagnostic analyzer."""

import os
import shutil
import threading

import pytest

from idlenext.services.diagnostics import analyzer as mod
from idlenext.services.diagnostics.analyzer import DiagnosticAnalyzer, DiagnosticSeverity


def make(ruff=False, pyflakes=False):
    a = DiagnosticAnalyzer.__new__(DiagnosticAnalyzer)
    a._ruff_available = ruff
    a._pyflakes_available = pyflakes
    return a


def test_syntax_fallback_reports_error_line():
    d = make()._analyze_syntax("x = 1\ndef f(:\n")
    assert len(d) == 1 and d[0].line == 2 and d[0].severity is DiagnosticSeverity.ERROR


def test_syntax_fallback_null_bytes_and_deep_nesting_do_not_raise():
    a = make()
    assert a._analyze_syntax("x = 1\0\n")  # reported as an error, no exception
    a._analyze_syntax("(" * 100000 + ")" * 100000)


def test_syntax_fallback_valid_code_clean():
    assert make()._analyze_syntax("x = 1\n") == []


@pytest.mark.skipif(not shutil.which("ruff"), reason="ruff not installed")
class TestRuff:
    def test_syntax_error_has_error_severity(self):
        d = make(ruff=True).analyze("def f(:\n")
        assert d and all(x.severity is DiagnosticSeverity.ERROR for x in d)

    def test_non_ascii_and_surrogates_are_analyzed(self):
        d = make(ruff=True).analyze("import os\nname = 'héllo \udcff'\n")
        assert any(x.code == "F401" and x.line == 1 for x in d)

    def test_temp_file_removed(self, monkeypatch):
        paths = []
        orig = mod._write_temp_source

        def spy(src):
            p = orig(src)
            paths.append(p)
            return p

        monkeypatch.setattr(mod, "_write_temp_source", spy)
        make(ruff=True).analyze("x = 1\n")
        assert paths and not os.path.exists(paths[0])

    def test_null_code_does_not_crash(self, monkeypatch):
        import subprocess
        out = '[{"code": null, "message": "m", "location": {"row": 1, "column": 1}}]'
        monkeypatch.setattr(mod.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, out, ""))
        d = make(ruff=True).analyze("x\n")
        assert d[0].message == "m"


@pytest.mark.skipif(not shutil.which("pyflakes"), reason="pyflakes not installed")
def test_pyflakes_message_with_colon_not_truncated(monkeypatch):
    import subprocess

    def fake(cmd, **k):
        return subprocess.CompletedProcess(cmd, 1, f"{cmd[1]}:3: foo: bar baz\n{cmd[1]}:4:2: u\n", "")

    monkeypatch.setattr(mod.subprocess, "run", fake)
    d = make(pyflakes=True).analyze("x\n")
    assert [(x.line, x.column, x.message) for x in d] == [(3, 1, "foo: bar baz"), (4, 2, "u")]


def test_analyze_async_calls_back_even_when_analysis_raises():
    a = make()
    a.analyze = lambda s, f=None: 1 / 0
    got = threading.Event()
    res = []
    a.analyze_async("x", None, lambda r: (res.append(r), got.set()))
    assert got.wait(5) and res == [[]]

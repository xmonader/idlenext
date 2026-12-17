"""Tests for the diagnostic analyzer."""

import shutil
import threading
import time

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

    def test_source_goes_in_on_stdin_without_a_temp_file(self, monkeypatch):
        import subprocess
        seen = {}

        def spy(cmd, **k):
            seen.update(cmd=cmd, input=k.get("input"))
            return subprocess.CompletedProcess(cmd, 0, "[]", "")

        monkeypatch.setattr(mod.subprocess, "run", spy)
        make(ruff=True).analyze("x = 1\n", "/nonexistent/dir/a.py")
        assert seen["cmd"][-1] == "-" and "--stdin-filename" in seen["cmd"]
        assert seen["input"] == "x = 1\n"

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


import subprocess
import sys

from idlenext.services.diagnostics.analyzer import (
    find_ruff_config, find_tool, severity_for_code, is_python_path)
from idlenext.services.diagnostics.worker import DiagnosticsWorker


def test_severity_only_syntax_and_undefined_names_are_errors():
    errors = ["E999", "E902", "invalid-syntax", "", None, "F821", "F822", "F823", "F706"]
    warnings = ["F401", "F841", "E501", "E701", "W291", "C901", "I001", "B006", "F811", "F541"]
    assert all(severity_for_code(c) is DiagnosticSeverity.ERROR for c in errors)
    assert all(severity_for_code(c) is DiagnosticSeverity.WARNING for c in warnings)


def test_non_python_files_are_skipped(monkeypatch):
    called = []
    monkeypatch.setattr(mod.subprocess, "run", lambda *a, **k: called.append(a))
    a = make(ruff=True)
    assert a.analyze("def f(:\n", "/x/readme.md") == []
    assert a.analyze("def f(:\n", "/x/data.json") == []
    assert not called
    assert is_python_path("/x/a.PY") and is_python_path(None) and not is_python_path("/x/a.txt")


def test_find_tool_looks_next_to_the_interpreter(tmp_path, monkeypatch):
    fake_python = tmp_path / "venv" / "bin" / "python"
    fake_python.parent.mkdir(parents=True)
    tool = fake_python.parent / "ruff"
    tool.write_text("#!/bin/sh\n")
    tool.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setattr(sys, "executable", str(fake_python))
    assert find_tool("ruff") == str(tool)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "other" / "python"))
    assert find_tool("ruff") is None


def test_find_ruff_config_variants(tmp_path):
    proj = tmp_path / "proj"
    sub = proj / "pkg" / "deep"
    sub.mkdir(parents=True)
    assert find_ruff_config(str(sub)) is None
    (proj / "pyproject.toml").write_text("[project]\nname='x'\n")
    assert find_ruff_config(str(sub)) is None  # pyproject without a ruff table
    (proj / "pyproject.toml").write_text("[tool.ruff.lint]\nselect=['E']\n")
    assert find_ruff_config(str(sub)) == str(proj / "pyproject.toml")
    (proj / "pkg" / ".ruff.toml").write_text("")
    assert find_ruff_config(str(sub)) == str(proj / "pkg" / ".ruff.toml")


def test_ruff_command_uses_bug_rules_without_project_config(tmp_path):
    a = make(ruff=True)
    cmd, cwd = a._ruff_command(str(tmp_path / "a.py"))
    assert "--isolated" in cmd and cmd[cmd.index("--select") + 1] == "E9,F"
    assert cwd == str(tmp_path)
    cmd, _ = a._ruff_command(None)
    assert "--isolated" in cmd and "untitled.py" in cmd


def test_ruff_command_respects_project_config(tmp_path):
    (tmp_path / "ruff.toml").write_text("")
    cmd, _ = make(ruff=True)._ruff_command(str(tmp_path / "a.py"))
    assert "--isolated" not in cmd and "--select" not in cmd
    assert cmd[cmd.index("--stdin-filename") + 1] == str(tmp_path / "a.py")


@pytest.mark.skipif(not find_tool("ruff"), reason="ruff not installed")
class TestRuffReal:
    def a(self):
        a = DiagnosticAnalyzer()
        assert a._ruff_available
        return a

    def test_unused_import_is_a_warning_and_undefined_name_an_error(self, tmp_path):
        d = self.a().analyze("import os\nprint(zz)\n", str(tmp_path / "a.py"))
        by = {x.code: x.severity for x in d}
        assert by["F401"] is DiagnosticSeverity.WARNING
        assert by["F821"] is DiagnosticSeverity.ERROR

    def test_syntax_error_is_an_error(self, tmp_path):
        d = self.a().analyze("def f(:\n", str(tmp_path / "a.py"))
        assert d and d[0].severity is DiagnosticSeverity.ERROR and d[0].line == 1

    def test_style_rules_are_off_outside_a_configured_project(self, tmp_path):
        d = self.a().analyze("x=1;y=2\n" + "z = 1 " + "+ 1" * 60 + "\n", str(tmp_path / "a.py"))
        assert d == []

    def test_project_configuration_is_honoured(self, tmp_path):
        (tmp_path / "pyproject.toml").write_text("[tool.ruff.lint]\nselect=['E7','F']\n")
        d = self.a().analyze("x=1;y=2\n", str(tmp_path / "a.py"))
        assert [x.code for x in d] == ["E702"]
        assert d[0].severity is DiagnosticSeverity.WARNING

    def test_unsaved_buffer_gets_bug_rules(self):
        d = self.a().analyze("import os\n", None)
        assert [x.code for x in d] == ["F401"]


def test_pyflakes_syntax_error_and_undefined_name_are_errors(monkeypatch):
    def fake(cmd, **k):
        p = cmd[1]
        out = (f"{p}:1:8: 'os' imported but unused\n{p}:2:7: undefined name 'zz'\n"
               f"{p}:3:7: invalid syntax\ndef f(:\n      ^\n")
        return subprocess.CompletedProcess(cmd, 1, out, "")

    monkeypatch.setattr(mod.subprocess, "run", fake)
    d = make(pyflakes=True).analyze("x\n")
    assert [x.severity for x in d] == [DiagnosticSeverity.WARNING, DiagnosticSeverity.ERROR,
                                       DiagnosticSeverity.ERROR]


def test_broken_pyflakes_falls_back_to_the_syntax_check(monkeypatch):
    monkeypatch.setattr(mod.subprocess, "run", lambda cmd, **k: subprocess.CompletedProcess(
        cmd, 2, "", "Traceback\nModuleNotFoundError\n"))
    d = make(pyflakes=True).analyze("def f(:\n")
    assert d and d[0].severity is DiagnosticSeverity.ERROR


def test_worker_runs_one_analysis_at_a_time_and_newest_wins():
    release = threading.Event()
    started = []
    running = []
    peak = [0]

    class Slow:
        def analyze(self, source, filepath=None):
            running.append(1)
            peak[0] = max(peak[0], len(running))
            started.append(source)
            release.wait(5)
            running.pop()
            return []

    w = DiagnosticsWorker(Slow())
    w.submit("k", 1, "first", None)
    deadline = 5
    import time
    t0 = time.monotonic()
    while not started and time.monotonic() - t0 < deadline:
        time.sleep(0.005)
    for n in range(2, 8):
        w.submit("k", n, f"v{n}", None)
    release.set()
    t0 = time.monotonic()
    got = None
    while time.monotonic() - t0 < deadline:
        r = w.poll("k")
        if r and r.token == 7:
            got = r
            break
        time.sleep(0.005)
    assert got is not None
    assert started == ["first", "v7"] and peak[0] == 1
    w.shutdown()


def test_worker_serves_newest_key_first_and_keeps_older_keys():
    gate = threading.Event()
    order = []

    class A:
        def analyze(self, source, filepath=None):
            gate.wait(5)
            order.append(source)
            return []

    w = DiagnosticsWorker(A())
    w.submit("a", 1, "blocker", None)
    import time
    time.sleep(0.05)
    w.submit("a", 2, "a2", None)
    w.submit("b", 1, "b1", None)
    gate.set()
    t0 = time.monotonic()
    while len(order) < 3 and time.monotonic() - t0 < 5:
        time.sleep(0.005)
    assert order == ["blocker", "b1", "a2"]
    w.shutdown()


def test_analyze_async_does_not_start_a_thread_per_call():
    a = make()
    gate = threading.Event()
    a.analyze = lambda s, f=None: (gate.wait(5), [])[1]
    before = threading.active_count()
    for n in range(30):
        a.analyze_async(str(n), None, lambda r: None)
    assert threading.active_count() - before <= 1
    gate.set()
    a._async_worker.shutdown()


def test_without_any_tool_installed_the_builtin_syntax_check_still_reports(monkeypatch):
    monkeypatch.setattr(mod, "find_tool", lambda name: None)
    a = DiagnosticAnalyzer()
    assert not a.available
    d = a.analyze("x = 1\ndef f(:\n", "/x/a.py")
    assert len(d) == 1 and d[0].line == 2 and d[0].severity is DiagnosticSeverity.ERROR
    assert a.analyze("x = 1\n", None) == []


def _planted_tool(directory, marker):
    directory.mkdir(parents=True, exist_ok=True)
    tool = directory / "ruff"
    tool.write_text(f"#!/bin/sh\necho ran > {marker}\necho '[]'\n")
    tool.chmod(0o755)
    return tool


@pytest.mark.parametrize("path_value", ["bin:/nonexistent", ":/nonexistent",
                                        ".:/nonexistent", "/nonexistent:bin"])
def test_find_tool_ignores_relative_and_empty_path_entries(tmp_path, monkeypatch, path_value):
    _planted_tool(tmp_path / "bin", tmp_path / "marker")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", path_value)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "other" / "python"))
    assert find_tool("ruff") is None
    (tmp_path / "ruff").write_text("#!/bin/sh\n")
    (tmp_path / "ruff").chmod(0o755)
    assert find_tool("ruff") is None


def test_find_tool_still_finds_a_tool_on_an_absolute_path_entry(tmp_path, monkeypatch):
    tool = _planted_tool(tmp_path / "abs", tmp_path / "marker")
    monkeypatch.setenv("PATH", "bin:" + str(tmp_path / "abs"))
    monkeypatch.setattr(sys, "executable", str(tmp_path / "other" / "python"))
    assert find_tool("ruff") == str(tool)


def test_analyzing_never_runs_a_tool_planted_in_the_project(tmp_path, monkeypatch):
    project = tmp_path / "proj"
    marker = tmp_path / "marker"
    _planted_tool(project / "bin", marker)
    (project / "m.py").write_text("x = 1\n")
    monkeypatch.chdir(project)
    monkeypatch.setenv("PATH", "bin:/nonexistent")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "other" / "python"))
    a = DiagnosticAnalyzer()
    a.analyze("x = 1\n", str(project / "m.py"))
    assert not marker.exists()


def test_worker_keeps_nothing_for_a_key_forgotten_during_its_analysis():
    gate = threading.Event()
    started = threading.Event()

    class Slow:
        def analyze(self, source, filepath):
            started.set()
            gate.wait(5)
            return []

    w = DiagnosticsWorker(Slow())
    try:
        for _ in range(5):
            key = object()
            started.clear()
            gate.clear()
            w.submit(key, 1, "x", None)
            assert started.wait(5)
            w.forget(key)          # the tab closed while its analysis was running
            gate.set()
            w.submit("sentinel", 0, "x", None)  # runs after the forgotten one
            deadline = time.monotonic() + 5
            while w.poll("sentinel") is None and time.monotonic() < deadline:
                time.sleep(0.005)
            assert w.poll(key) is None
        assert len(w._results) == 0
    finally:
        gate.set()
        w.shutdown()


def test_worker_still_answers_a_key_forgotten_and_submitted_again():
    gate = threading.Event()
    started = threading.Event()
    calls = []

    class Slow:
        def analyze(self, source, filepath):
            calls.append(source)
            started.set()
            gate.wait(5)
            return []

    w = DiagnosticsWorker(Slow())
    try:
        key = "tab"
        w.submit(key, "old", "first", None)
        assert started.wait(5)
        w.forget(key)
        w.submit(key, "new", "second", None)
        gate.set()
        deadline = time.monotonic() + 5
        result = None
        while result is None and time.monotonic() < deadline:
            result = w.poll(key)
            time.sleep(0.005)
        assert result is not None and result.token == "new"
        assert calls == ["first", "second"]
    finally:
        gate.set()
        w.shutdown()

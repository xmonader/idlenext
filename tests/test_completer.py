"""Tests for code completion."""

import pytest

from idlenext.services.completion.completer import Completer, Completion


class TestCompletion:
    """Tests for Completion dataclass."""

    def test_completion_attributes(self):
        """Test completion has required attributes."""
        comp = Completion(
            name="print",
            type="builtin",
            description="Print to stdout",
        )

        assert comp.name == "print"
        assert comp.type == "builtin"
        assert comp.description == "Print to stdout"

    def test_display_text_no_signature(self):
        """Test display text without signature."""
        comp = Completion(name="print", type="builtin")
        assert comp.display_text == "print"

    def test_display_text_with_signature(self):
        """Test display text with signature."""
        comp = Completion(
            name="print",
            type="function",
            signature="(*args, **kwargs)"
        )
        assert comp.display_text == "print(*args, **kwargs)"

    def test_icon(self):
        """Test icon property."""
        assert Completion(name="if", type="keyword").icon == "K"
        assert Completion(name="foo", type="function").icon == "f"
        assert Completion(name="Bar", type="class").icon == "C"
        assert Completion(name="os", type="module").icon == "M"
        assert Completion(name="x", type="variable").icon == "v"
        assert Completion(name="x", type="unknown").icon == "?"


class TestCompleter:
    """Tests for Completer class."""

    def test_has_jedi_property(self):
        """Test has_jedi property."""
        completer = Completer()
        # Should return boolean
        assert isinstance(completer.has_jedi, bool)

    def test_basic_keyword_completion(self):
        """Test basic keyword completion."""
        completer = Completer()

        # Source with partial keyword
        source = "de"
        completions = completer.get_completions(source, 1, 2)

        # Should find 'def' keyword
        names = [c.name for c in completions]
        assert "def" in names

    def test_basic_builtin_completion(self):
        """Test basic builtin completion."""
        completer = Completer()

        source = "pri"
        completions = completer.get_completions(source, 1, 3)

        names = [c.name for c in completions]
        assert "print" in names

    def test_empty_prefix(self):
        """Test completion with empty prefix."""
        completer = Completer()

        source = ""
        completions = completer.get_completions(source, 1, 0)

        # Should return empty list
        assert completions == []

    @pytest.mark.parametrize("use_jedi", [True, False])
    @pytest.mark.parametrize("source,line,col", [
        ("", 1, 0),
        ("x = 1\n", 2, 0),
        ("x = ", 1, 4),
        ("    ", 1, 4),
        ("pri", 1, 0),
        ("pri", 5, 0),
        ("pri", 0, 0),
    ])
    def test_no_popup_without_prefix(self, use_jedi, source, line, col):
        """No prefix and no preceding dot must not list every builtin."""
        completer = Completer()
        if use_jedi and not completer.has_jedi:
            pytest.skip("jedi not installed")
        completer._jedi_available = use_jedi
        assert completer.get_completions(source, line, col) == []

    def test_dot_still_completes_with_jedi(self):
        completer = Completer()
        if not completer.has_jedi:
            pytest.skip("jedi not installed")
        names = [c.name for c in completer.get_completions("import os\nos.", 2, 3)]
        assert "path" in names

    def test_no_match(self):
        """Test completion with no matches."""
        completer = Completer()

        source = "xyz123"
        completions = completer.get_completions(source, 1, 6)

        # Should return empty list (no Python keywords/builtins start with xyz)
        assert completions == []

    def test_completion_types(self):
        """Test completion types are set correctly."""
        completer = Completer()

        # Keyword
        source = "de"
        completions = completer.get_completions(source, 1, 2)
        def_comp = next((c for c in completions if c.name == "def"), None)
        if def_comp:
            assert def_comp.type == "keyword"

        # Builtin
        source = "pri"
        completions = completer.get_completions(source, 1, 3)
        print_comp = next((c for c in completions if c.name == "print"), None)
        if print_comp:
            assert print_comp.type in ("builtin", "function")

    def test_multiline_source(self):
        """Test completion in multiline source."""
        completer = Completer()

        source = """def foo():
    pass

pri"""
        completions = completer.get_completions(source, 4, 3)

        names = [c.name for c in completions]
        assert "print" in names

    def test_completion_after_dot(self):
        """Test completion after dot (attribute access)."""
        completer = Completer()

        # This tests basic completion; Jedi would provide better results
        source = "import os\nos."
        completions = completer.get_completions(source, 2, 3)

        # Basic completer won't have os attributes, but shouldn't crash
        assert isinstance(completions, list)


class TestCompleterSignatures:
    """Tests for signature/calltip functionality."""

    def test_get_signatures_without_jedi(self):
        """Test get_signatures returns empty without Jedi."""
        completer = Completer()
        completer._jedi_available = False

        source = "print("
        signatures = completer.get_signatures(source, 1, 6)

        assert signatures == []

    def test_get_docstring_without_jedi(self):
        """Test get_docstring returns None without Jedi."""
        completer = Completer()
        completer._jedi_available = False

        source = "print"
        docstring = completer.get_docstring(source, 1, 5)

        assert docstring is None

    def test_get_definition_without_jedi(self):
        """Test get_definition returns None without Jedi."""
        completer = Completer()
        completer._jedi_available = False

        source = "print"
        definition = completer.get_definition(source, 1, 5)

        assert definition is None

    def test_get_references_without_jedi(self):
        """Test get_references returns empty without Jedi."""
        completer = Completer()
        completer._jedi_available = False

        source = "x = 1\nprint(x)"
        references = completer.get_references(source, 1, 0)

        assert references == []


# --- background worker -------------------------------------------------------

def _drain(c, want, timeout=10.0):
    import time
    got = {}
    end = time.time() + timeout
    while len(got) < want and time.time() < end:
        for rid, res in c.poll_results():
            got[rid] = res
        time.sleep(0.005)
    return got


def test_worker_real_jedi_completes_os_pa():
    c = Completer()
    if not c.has_jedi:
        pytest.skip("jedi not installed")
    try:
        c.submit(1, "import os\nos.pa", 2, 5)
        got = _drain(c, 1)
    finally:
        c.shutdown()
    assert "path" in {x.name for x in got[1]}


def test_worker_does_not_block_submit_and_drops_superseded():
    import threading
    import time

    gate = threading.Event()
    started = []

    class Slow(Completer):
        def get_completions(self, source, line, column, filepath=None):
            started.append(source)
            gate.wait(5)
            return [Completion(name=source, type="variable")]

    c = Slow()
    try:
        t0 = time.perf_counter()
        c.submit(1, "a", 1, 1)
        deadline = time.time() + 5
        while not started and time.time() < deadline:
            time.sleep(0.005)
        c.submit(2, "b", 1, 1)  # queued behind running #1
        c.submit(3, "c", 1, 1)  # supersedes #2 before it starts
        assert time.perf_counter() - t0 < 1.0  # submit never waited on the slow job
        gate.set()
        got = _drain(c, 2)
    finally:
        gate.set()
        c.shutdown()
    assert set(got) == {1, 3}
    assert started == ["a", "c"]


def test_project_is_cached_per_root(tmp_path):
    c = Completer()
    if not c.has_jedi:
        pytest.skip("jedi not installed")
    (tmp_path / "pyproject.toml").write_text("")
    f = str(tmp_path / "m.py")
    assert c._get_project_for_file(f) is c._get_project_for_file(f)


class TestJediLock:
    """Every Jedi entry point of the Completer is serialized by one lock."""

    def test_no_two_threads_are_inside_jedi_at_once(self, monkeypatch):
        import threading
        import time
        from idlenext.services.completion import completer as mod

        inside = []
        peak = [0]
        guard = threading.Lock()

        class FakeName:
            module_path = "/x/a.py"
            line = 1
            column = 0
            name = "n"
            params = []
            index = None
            bracket_start = None

            def docstring(self):
                return "doc"

        class FakeScript:
            def __init__(self, *a, **k):
                pass

            def _enter(self):
                with guard:
                    inside.append(1)
                    peak[0] = max(peak[0], len(inside))
                time.sleep(0.05)
                with guard:
                    inside.pop()
                return [FakeName()]

            goto = lambda self, *a: self._enter()  # noqa: E731
            get_references = lambda self, *a: self._enter()  # noqa: E731
            get_signatures = lambda self, *a: self._enter()  # noqa: E731
            complete = lambda self, *a: []  # noqa: E731

        class FakeJedi:
            Script = FakeScript

            class Project:
                def __init__(self, path=None):
                    time.sleep(0.02)

        monkeypatch.setattr(mod, "jedi", FakeJedi, raising=False)
        c = mod.Completer()
        c._jedi_available = True
        calls = [
            lambda: c.get_docstring("x", 1, 0, "/x/a.py"),
            lambda: c.get_definition("x", 1, 0, "/x/a.py"),
            lambda: c.get_references("x", 1, 0, "/x/a.py"),
            lambda: c.get_signatures("x", 1, 0, "/x/a.py"),
            lambda: c.set_project_path("/tmp"),
        ]
        threads = [threading.Thread(target=f) for f in calls * 3]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        assert peak[0] == 1

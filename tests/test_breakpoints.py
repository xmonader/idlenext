"""Tests for breakpoint management."""

import pytest

from idlenext.services.debugger.breakpoints import Breakpoint, BreakpointManager


class TestBreakpoint:
    """Tests for Breakpoint dataclass."""

    def test_breakpoint_attributes(self):
        """Test breakpoint has required attributes."""
        bp = Breakpoint(filepath="/path/to/file.py", line=10)

        assert bp.filepath == "/path/to/file.py"
        assert bp.line == 10
        assert bp.enabled is True
        assert bp.condition is None
        assert bp.hit_count == 0
        assert bp.ignore_count == 0

    def test_breakpoint_with_condition(self):
        """Test breakpoint with condition."""
        bp = Breakpoint(
            filepath="/path/to/file.py",
            line=10,
            condition="x > 5"
        )

        assert bp.condition == "x > 5"


class TestBreakpointManager:
    """Tests for BreakpointManager class."""

    def test_add_breakpoint(self):
        """Test adding a breakpoint."""
        manager = BreakpointManager()

        bp = manager.add("/path/to/file.py", 10)

        assert bp.filepath == "/path/to/file.py"
        assert bp.line == 10
        assert manager.has("/path/to/file.py", 10)

    def test_remove_breakpoint(self):
        """Test removing a breakpoint."""
        manager = BreakpointManager()

        manager.add("/path/to/file.py", 10)
        assert manager.has("/path/to/file.py", 10)

        result = manager.remove("/path/to/file.py", 10)
        assert result is True
        assert not manager.has("/path/to/file.py", 10)

    def test_remove_nonexistent(self):
        """Test removing nonexistent breakpoint."""
        manager = BreakpointManager()

        result = manager.remove("/path/to/file.py", 10)
        assert result is False

    def test_toggle_breakpoint(self):
        """Test toggling a breakpoint."""
        manager = BreakpointManager()

        # Toggle on
        bp = manager.toggle("/path/to/file.py", 10)
        assert bp is not None
        assert manager.has("/path/to/file.py", 10)

        # Toggle off
        bp = manager.toggle("/path/to/file.py", 10)
        assert bp is None
        assert not manager.has("/path/to/file.py", 10)

    def test_get_breakpoint(self):
        """Test getting a breakpoint."""
        manager = BreakpointManager()

        manager.add("/path/to/file.py", 10)
        bp = manager.get("/path/to/file.py", 10)

        assert bp is not None
        assert bp.line == 10

    def test_get_nonexistent(self):
        """Test getting nonexistent breakpoint."""
        manager = BreakpointManager()

        bp = manager.get("/path/to/file.py", 10)
        assert bp is None

    def test_get_for_file(self):
        """Test getting all breakpoints for a file."""
        manager = BreakpointManager()

        manager.add("/path/to/file.py", 10)
        manager.add("/path/to/file.py", 20)
        manager.add("/path/to/other.py", 5)

        bps = manager.get_for_file("/path/to/file.py")

        assert len(bps) == 2
        assert 10 in bps
        assert 20 in bps

    def test_get_lines_for_file(self):
        """Test getting breakpoint lines for a file."""
        manager = BreakpointManager()

        manager.add("/path/to/file.py", 10)
        manager.add("/path/to/file.py", 20)

        lines = manager.get_lines_for_file("/path/to/file.py")

        assert lines == {10, 20}

    def test_get_all(self):
        """Test getting all breakpoints."""
        manager = BreakpointManager()

        manager.add("/path/to/file1.py", 10)
        manager.add("/path/to/file2.py", 20)

        all_bps = manager.get_all()

        assert "/path/to/file1.py" in all_bps
        assert "/path/to/file2.py" in all_bps

    def test_clear_all(self):
        """Test clearing all breakpoints."""
        manager = BreakpointManager()

        manager.add("/path/to/file1.py", 10)
        manager.add("/path/to/file2.py", 20)

        manager.clear()

        assert len(manager.get_all()) == 0

    def test_clear_file(self):
        """Test clearing breakpoints for a file."""
        manager = BreakpointManager()

        manager.add("/path/to/file1.py", 10)
        manager.add("/path/to/file2.py", 20)

        manager.clear("/path/to/file1.py")

        assert not manager.has("/path/to/file1.py", 10)
        assert manager.has("/path/to/file2.py", 20)

    def test_enable_disable(self):
        """Test enabling/disabling breakpoint."""
        manager = BreakpointManager()

        manager.add("/path/to/file.py", 10)

        manager.enable("/path/to/file.py", 10, False)
        bp = manager.get("/path/to/file.py", 10)
        assert bp.enabled is False

        manager.enable("/path/to/file.py", 10, True)
        bp = manager.get("/path/to/file.py", 10)
        assert bp.enabled is True

    def test_set_condition(self):
        """Test setting condition on breakpoint."""
        manager = BreakpointManager()

        manager.add("/path/to/file.py", 10)
        manager.set_condition("/path/to/file.py", 10, "x > 5")

        bp = manager.get("/path/to/file.py", 10)
        assert bp.condition == "x > 5"

    def test_should_break_enabled(self):
        """Test should_break with enabled breakpoint."""
        manager = BreakpointManager()

        manager.add("/path/to/file.py", 10)

        result = manager.should_break("/path/to/file.py", 10, {})
        assert result is True

    def test_should_break_disabled(self):
        """Test should_break with disabled breakpoint."""
        manager = BreakpointManager()

        manager.add("/path/to/file.py", 10)
        manager.enable("/path/to/file.py", 10, False)

        result = manager.should_break("/path/to/file.py", 10, {})
        assert result is False

    def test_should_break_with_condition(self):
        """Test should_break with condition."""
        manager = BreakpointManager()

        manager.add("/path/to/file.py", 10, condition="x > 5")

        # Condition true
        result = manager.should_break("/path/to/file.py", 10, {"x": 10})
        assert result is True

        # Condition false
        result = manager.should_break("/path/to/file.py", 10, {"x": 3})
        assert result is False

    def test_should_break_increments_hit_count(self):
        """Test that should_break increments hit count."""
        manager = BreakpointManager()

        manager.add("/path/to/file.py", 10)

        manager.should_break("/path/to/file.py", 10, {})
        manager.should_break("/path/to/file.py", 10, {})

        bp = manager.get("/path/to/file.py", 10)
        assert bp.hit_count == 2

    def test_on_change_callback(self):
        """Test on_change callback is called."""
        changes = []

        def on_change():
            changes.append(True)

        manager = BreakpointManager(on_change=on_change)

        manager.add("/path/to/file.py", 10)
        manager.remove("/path/to/file.py", 10)
        manager.toggle("/path/to/file.py", 10)

        assert len(changes) == 3

    def test_to_dict(self):
        """Test serialization to dict."""
        manager = BreakpointManager()

        manager.add("/path/to/file.py", 10)
        manager.add("/path/to/file.py", 20, condition="x > 5")
        manager.enable("/path/to/file.py", 10, False)

        data = manager.to_dict()

        assert "/path/to/file.py" in data
        assert len(data["/path/to/file.py"]) == 2

    def test_from_dict(self):
        """Test deserialization from dict."""
        data = {
            "/path/to/file.py": [
                {"line": 10, "enabled": True, "condition": None},
                {"line": 20, "enabled": False, "condition": "x > 5"},
            ]
        }

        manager = BreakpointManager()
        manager.from_dict(data)

        assert manager.has("/path/to/file.py", 10)
        assert manager.has("/path/to/file.py", 20)

        bp20 = manager.get("/path/to/file.py", 20)
        assert bp20.enabled is False
        assert bp20.condition == "x > 5"


class TestBreakpointRobustness:
    def test_clear_empty_string_filepath_does_not_clear_everything(self):
        m = BreakpointManager()
        m.add("/a.py", 1)
        m.clear("")
        assert m.has("/a.py", 1)

    def test_get_all_is_safe_against_concurrent_mutation(self):
        m = BreakpointManager()
        m.add("/a.py", 1)
        snapshot = m.get_all()
        m.add("/a.py", 2)
        assert set(snapshot["/a.py"]) == {1}

    def test_condition_sees_frame_globals(self):
        m = BreakpointManager()
        m.add("/a.py", 1, condition="n == LIMIT")
        assert m.should_break("/a.py", 1, {"n": 2}, {"LIMIT": 2})
        assert not m.should_break("/a.py", 1, {"n": 1}, {"LIMIT": 2})

    def test_from_dict_skips_malformed_entries(self):
        m = BreakpointManager()
        m.from_dict({"/a.py": [{"line": 3}, {"nope": 1}, {"line": "x"}, {"line": 0}]})
        assert m.get_lines_for_file("/a.py") == {3}

    def test_shift_lines_insert(self):
        m = BreakpointManager()
        m.add("/a.py", 2)
        m.add("/a.py", 10)
        m.shift_lines("/a.py", 5, 3)
        assert m.get_lines_for_file("/a.py") == {2, 13}
        assert m.get("/a.py", 13).line == 13

    def test_shift_lines_delete_drops_breakpoints_in_range(self):
        m = BreakpointManager()
        for ln in (2, 5, 6, 9):
            m.add("/a.py", ln)
        m.shift_lines("/a.py", 5, -2)  # lines 5,6 deleted
        assert m.get_lines_for_file("/a.py") == {2, 7}

    def test_shift_lines_fires_on_change(self):
        calls = []
        m = BreakpointManager(on_change=lambda: calls.append(1))
        m.add("/a.py", 4)
        m.shift_lines("/a.py", 1, 1)
        assert len(calls) == 2

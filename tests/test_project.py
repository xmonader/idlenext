"""Tests for project management."""

import os

import pytest
from pathlib import Path

from idlenext.core.project import Project


class TestProject:
    """Tests for Project class."""

    def test_project_without_root(self):
        """Test project without root path."""
        project = Project()

        assert project.root_path is None
        assert project.name == "Untitled"

    def test_project_with_root(self, tmp_path):
        """Test project with root path."""
        project = Project(tmp_path)

        assert project.root_path == tmp_path
        assert project.name == tmp_path.name

    def test_open_files(self):
        """Test open files management."""
        project = Project()

        project.add_open_file("/path/to/file1.py")
        project.add_open_file("/path/to/file2.py")

        files = project.get_open_files()
        assert len(files) == 2
        assert "/path/to/file1.py" in files
        assert "/path/to/file2.py" in files

    def test_open_files_no_duplicates(self):
        """Test open files doesn't add duplicates."""
        project = Project()

        project.add_open_file("/path/to/file1.py")
        project.add_open_file("/path/to/file1.py")

        files = project.get_open_files()
        assert len(files) == 1

    def test_remove_open_file(self):
        """Test removing open file."""
        project = Project()

        project.add_open_file("/path/to/file1.py")
        project.add_open_file("/path/to/file2.py")
        project.remove_open_file("/path/to/file1.py")

        files = project.get_open_files()
        assert len(files) == 1
        assert "/path/to/file2.py" in files

    def test_expanded_dirs(self):
        """Test expanded directories tracking."""
        project = Project()

        project.set_expanded("/path/to/dir1", True)
        project.set_expanded("/path/to/dir2", True)

        assert project.is_expanded("/path/to/dir1")
        assert project.is_expanded("/path/to/dir2")
        assert not project.is_expanded("/path/to/dir3")

    def test_collapse_dir(self):
        """Test collapsing a directory."""
        project = Project()

        project.set_expanded("/path/to/dir1", True)
        project.set_expanded("/path/to/dir1", False)

        assert not project.is_expanded("/path/to/dir1")

    def test_breakpoints(self):
        """Test project breakpoint management."""
        project = Project()

        project.add_breakpoint("/path/to/file.py", 10)
        project.add_breakpoint("/path/to/file.py", 20)

        assert project.has_breakpoint("/path/to/file.py", 10)
        assert project.has_breakpoint("/path/to/file.py", 20)
        assert not project.has_breakpoint("/path/to/file.py", 30)

    def test_remove_breakpoint(self):
        """Test removing breakpoint."""
        project = Project()

        project.add_breakpoint("/path/to/file.py", 10)
        project.remove_breakpoint("/path/to/file.py", 10)

        assert not project.has_breakpoint("/path/to/file.py", 10)

    def test_toggle_breakpoint(self):
        """Test toggling breakpoint."""
        project = Project()

        # Toggle on
        result = project.toggle_breakpoint("/path/to/file.py", 10)
        assert result is True
        assert project.has_breakpoint("/path/to/file.py", 10)

        # Toggle off
        result = project.toggle_breakpoint("/path/to/file.py", 10)
        assert result is False
        assert not project.has_breakpoint("/path/to/file.py", 10)

    def test_get_breakpoints(self):
        """Test getting breakpoints."""
        project = Project()

        project.add_breakpoint("/path/to/file1.py", 10)
        project.add_breakpoint("/path/to/file1.py", 20)
        project.add_breakpoint("/path/to/file2.py", 5)

        # All breakpoints
        all_bps = project.get_breakpoints()
        assert len(all_bps) == 2

        # For specific file
        file1_bps = project.get_breakpoints("/path/to/file1.py")
        assert "/path/to/file1.py" in file1_bps
        assert 10 in file1_bps["/path/to/file1.py"]
        assert 20 in file1_bps["/path/to/file1.py"]

    def test_clear_breakpoints(self):
        """Test clearing breakpoints."""
        project = Project()

        project.add_breakpoint("/path/to/file1.py", 10)
        project.add_breakpoint("/path/to/file2.py", 20)

        project.clear_breakpoints()

        assert not project.has_breakpoint("/path/to/file1.py", 10)
        assert not project.has_breakpoint("/path/to/file2.py", 20)

    def test_clear_breakpoints_for_file(self):
        """Test clearing breakpoints for specific file."""
        project = Project()

        project.add_breakpoint("/path/to/file1.py", 10)
        project.add_breakpoint("/path/to/file2.py", 20)

        project.clear_breakpoints("/path/to/file1.py")

        assert not project.has_breakpoint("/path/to/file1.py", 10)
        assert project.has_breakpoint("/path/to/file2.py", 20)

    def test_get_files(self, tmp_path):
        """Test getting Python files."""
        # Create test files
        (tmp_path / "file1.py").write_text("# Python file 1")
        (tmp_path / "file2.py").write_text("# Python file 2")
        (tmp_path / "readme.txt").write_text("Not a Python file")
        (tmp_path / "subdir").mkdir()
        (tmp_path / "subdir" / "file3.py").write_text("# Python file 3")

        project = Project(tmp_path)
        files = project.get_files()

        assert len(files) == 3
        filenames = [f.name for f in files]
        assert "file1.py" in filenames
        assert "file2.py" in filenames
        assert "file3.py" in filenames

    def test_get_files_excludes_hidden(self, tmp_path):
        """Test get_files excludes hidden directories."""
        (tmp_path / "visible.py").write_text("# Visible")
        (tmp_path / ".hidden").mkdir()
        (tmp_path / ".hidden" / "hidden.py").write_text("# Hidden")
        (tmp_path / "__pycache__").mkdir()
        (tmp_path / "__pycache__" / "cached.py").write_text("# Cached")

        project = Project(tmp_path)
        files = project.get_files()

        filenames = [f.name for f in files]
        assert "visible.py" in filenames
        assert "hidden.py" not in filenames
        assert "cached.py" not in filenames

    def test_metadata_path(self, tmp_path):
        """Test metadata path generation."""
        project = Project(tmp_path)

        assert project.metadata_path is not None
        assert project.metadata_path.suffix == ".json"
        assert "projects" in str(project.metadata_path)

    def test_metadata_path_none_without_root(self):
        """Test metadata path is None without root."""
        project = Project()
        assert project.metadata_path is None


class TestProjectPersistence:
    @pytest.fixture(autouse=True)
    def _home(self, tmp_path, monkeypatch):
        home = tmp_path / "home"
        home.mkdir()
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
        self.home = home

    def test_metadata_path_stable_across_processes(self, tmp_path):
        import subprocess, sys
        code = ("from idlenext.core.project import Project;"
                f"print(Project({str(tmp_path)!r}).metadata_path.name)")
        outs = {
            subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                           env={"PYTHONHASHSEED": seed, "HOME": str(self.home),
                                "PYTHONPATH": str(Path(__file__).parent.parent)},
                           check=True).stdout
            for seed in ("1", "2", "3")
        }
        assert len(outs) == 1

    def test_roundtrip(self, tmp_path):
        p = Project(tmp_path)
        p.add_open_file("a.py")
        p.add_breakpoint("a.py", 3)
        p.set_expanded("d", True)
        p.save_metadata()
        q = Project(tmp_path)
        assert q.get_open_files() == ["a.py"]
        assert q.has_breakpoint("a.py", 3)
        assert q.is_expanded("d")

    @pytest.mark.parametrize("payload", [
        "{not json", "[]", '{"open_files": 5}', '{"breakpoints": {"a": 3}}',
        '{"breakpoints": []}', '{"expanded_dirs": null}',
    ])
    def test_malformed_metadata_does_not_crash(self, tmp_path, payload):
        p = Project(tmp_path)
        p.metadata_path.parent.mkdir(parents=True, exist_ok=True)
        p.metadata_path.write_text(payload, encoding="utf-8")
        q = Project(tmp_path)
        assert q.get_open_files() == []
        assert q.get_breakpoints() == {}

    def test_get_breakpoints_returns_copies(self, tmp_path):
        p = Project(tmp_path)
        p.add_breakpoint("a.py", 1)
        p.get_breakpoints()["a.py"].add(99)
        p.get_breakpoints("a.py")["a.py"].add(98)
        assert p.get_breakpoints() == {"a.py": {1}}

    def test_egg_info_skipped(self, tmp_path):
        (tmp_path / "pkg.egg-info").mkdir()
        (tmp_path / "pkg.egg-info" / "x.py").write_text("", encoding="utf-8")
        (tmp_path / "ok.py").write_text("", encoding="utf-8")
        assert [f.name for f in Project(tmp_path).get_files()] == ["ok.py"]


class TestSessionState:
    def test_breakpoint_state_round_trip_keeps_condition_and_enabled(self, tmp_path):
        meta = tmp_path / "meta.json"
        p = Project(tmp_path, metadata_file=meta)
        p.set_breakpoint_state({"/f.py": [
            {"line": 3, "enabled": False, "condition": "x > 1"},
            {"line": 1, "enabled": True, "condition": None}]})
        p.set_open_files(["/f.py", "/g.py", "/f.py"])
        p.active_file = "/g.py"
        p.save_metadata()

        q = Project(tmp_path, metadata_file=meta)
        assert q.get_open_files() == ["/f.py", "/g.py"]
        assert q.active_file == "/g.py"
        assert q.get_breakpoint_state() == {"/f.py": [
            {"line": 1, "enabled": True, "condition": None},
            {"line": 3, "enabled": False, "condition": "x > 1"}]}
        assert q.has_breakpoint("/f.py", 3)

    def test_malformed_breakpoint_entries_are_dropped(self, tmp_path):
        p = Project(tmp_path, metadata_file=tmp_path / "m.json")
        p.set_breakpoint_state({"/f.py": [{"line": 0}, {"line": "x"}, True, {"line": 4}]})
        assert p.get_breakpoints() == {"/f.py": {4}}


# Two windows on one folder

@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "shared"
    root.mkdir()
    return str(root)


def test_second_window_save_keeps_the_first_windows_changes(folder):
    w1, w2 = Project(folder), Project(folder)
    w1.python_interpreter = "/opt/py311/bin/python"
    w1.add_breakpoint(folder + "/a.py", 3)
    w1.save_metadata()
    w2.set_open_files([folder + "/b.py"])
    w2.save_metadata()
    result = Project(folder)
    assert result.python_interpreter == "/opt/py311/bin/python"
    assert result.get_breakpoints() == {folder + "/a.py": {3}}
    assert result.get_open_files() == [folder + "/b.py"]


def test_breakpoints_merge_per_line(folder):
    a = folder + "/a.py"
    seed = Project(folder)
    seed.add_breakpoint(a, 1)
    seed.add_breakpoint(a, 2)
    seed.save_metadata()
    w1, w2 = Project(folder), Project(folder)
    w1.remove_breakpoint(a, 1)
    w1.save_metadata()
    w2.add_breakpoint(a, 9)  # w2 never saw the removal
    w2.save_metadata()
    assert Project(folder).get_breakpoints() == {a: {2, 9}}
    w1.add_breakpoint(a, 5)
    w1.save_metadata()
    assert Project(folder).get_breakpoints() == {a: {2, 5, 9}}


def test_expanded_dirs_merge(folder):
    w1, w2 = Project(folder), Project(folder)
    w1.set_expanded("x", True)
    w1.save_metadata()
    w2.set_expanded("y", True)
    w2.save_metadata()
    assert Project(folder).expanded_dirs() == ["x", "y"]


def test_corrupt_or_missing_metadata_does_not_block_a_save(folder):
    w = Project(folder)
    w.python_interpreter = "auto"
    w.set_open_files(["/p/a.py"])
    w.metadata_path.parent.mkdir(parents=True, exist_ok=True)
    w.metadata_path.write_text("{ not json")
    w.save_metadata()
    again = Project(folder)
    assert again.python_interpreter == "auto" and again.get_open_files() == ["/p/a.py"]
    w.metadata_path.unlink()
    w.add_breakpoint("/p/a.py", 4)
    w.save_metadata()
    assert Project(folder).get_breakpoints() == {"/p/a.py": {4}}


def test_simultaneous_saves_do_not_interleave(folder):
    """Several processes save at once; every change must survive in the end."""
    import subprocess
    import sys
    import textwrap
    script = textwrap.dedent('''
        import sys
        from idlenext.core.project import Project
        folder, n = sys.argv[1], int(sys.argv[2])
        p = Project(folder)
        for i in range(25):
            p.add_breakpoint(f"{folder}/f{n}.py", i + 1)
            p.save_metadata()
    ''')
    procs = [subprocess.Popen([sys.executable, "-c", script, folder, str(n)],
                              env={**os.environ, "PYTHONPATH": os.getcwd()})
             for n in range(4)]
    assert [p.wait(timeout=120) for p in procs] == [0, 0, 0, 0]
    got = Project(folder).get_breakpoints()
    assert {k: len(v) for k, v in got.items()} == {f"{folder}/f{n}.py": 25 for n in range(4)}

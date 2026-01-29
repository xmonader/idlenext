"""Tests for project management."""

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

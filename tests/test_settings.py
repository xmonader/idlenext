"""Tests for settings module."""

import json
import tempfile
from pathlib import Path

import pytest

from idlenext.core.settings import Settings, DEFAULT_SETTINGS


class TestSettings:
    """Tests for Settings class."""

    def test_default_settings(self, tmp_path):
        """Test that default settings are loaded."""
        config_file = tmp_path / "settings.json"
        settings = Settings(config_file)

        assert settings.font_family == DEFAULT_SETTINGS["font_family"]
        assert settings.font_size == DEFAULT_SETTINGS["font_size"]
        assert settings.theme == DEFAULT_SETTINGS["theme"]

    def test_get_set(self, tmp_path):
        """Test get and set methods."""
        config_file = tmp_path / "settings.json"
        settings = Settings(config_file)

        settings.set("font_size", 14)
        assert settings.get("font_size") == 14

        settings.set("custom_key", "custom_value")
        assert settings.get("custom_key") == "custom_value"

    def test_save_load(self, tmp_path):
        """Test saving and loading settings."""
        config_file = tmp_path / "settings.json"

        # Create and save settings
        settings1 = Settings(config_file)
        settings1.set("font_size", 16)
        settings1.set("theme", "dark")

        # Load in new instance
        settings2 = Settings(config_file)
        assert settings2.get("font_size") == 16
        assert settings2.get("theme") == "dark"

    def test_reset(self, tmp_path):
        """Test reset to defaults."""
        config_file = tmp_path / "settings.json"
        settings = Settings(config_file)

        settings.set("font_size", 20)
        settings.set("theme", "monokai")

        settings.reset()

        assert settings.get("font_size") == DEFAULT_SETTINGS["font_size"]
        assert settings.get("theme") == DEFAULT_SETTINGS["theme"]

    def test_reset_single_key(self, tmp_path):
        """Test reset single key."""
        config_file = tmp_path / "settings.json"
        settings = Settings(config_file)

        settings.set("font_size", 20)
        settings.set("theme", "monokai")

        settings.reset("font_size")

        assert settings.get("font_size") == DEFAULT_SETTINGS["font_size"]
        assert settings.get("theme") == "monokai"

    def test_recent_files(self, tmp_path):
        """Test recent files management."""
        config_file = tmp_path / "settings.json"
        settings = Settings(config_file)

        settings.add_recent_file("/path/to/file1.py")
        settings.add_recent_file("/path/to/file2.py")
        settings.add_recent_file("/path/to/file3.py")

        recent = settings.get_recent_files()
        assert len(recent) == 3
        assert recent[0] == "/path/to/file3.py"  # Most recent first

    def test_recent_files_no_duplicates(self, tmp_path):
        """Test that recent files don't have duplicates."""
        config_file = tmp_path / "settings.json"
        settings = Settings(config_file)

        settings.add_recent_file("/path/to/file1.py")
        settings.add_recent_file("/path/to/file2.py")
        settings.add_recent_file("/path/to/file1.py")  # Duplicate

        recent = settings.get_recent_files()
        assert len(recent) == 2
        assert recent[0] == "/path/to/file1.py"  # Should be at front

    def test_recent_files_max_limit(self, tmp_path):
        """Test recent files respects max limit."""
        config_file = tmp_path / "settings.json"
        settings = Settings(config_file)

        # Add more than max
        for i in range(15):
            settings.add_recent_file(f"/path/to/file{i}.py")

        recent = settings.get_recent_files()
        assert len(recent) == DEFAULT_SETTINGS["max_recent_files"]

    def test_dict_access(self, tmp_path):
        """Test dictionary-style access."""
        config_file = tmp_path / "settings.json"
        settings = Settings(config_file)

        settings["font_size"] = 18
        assert settings["font_size"] == 18

    def test_properties(self, tmp_path):
        """Test property accessors."""
        config_file = tmp_path / "settings.json"
        settings = Settings(config_file)

        assert settings.font_family == DEFAULT_SETTINGS["font_family"]
        assert settings.font_size == DEFAULT_SETTINGS["font_size"]
        assert settings.tab_width == DEFAULT_SETTINGS["tab_width"]
        assert settings.theme == DEFAULT_SETTINGS["theme"]

        settings.theme = "dark"
        assert settings.theme == "dark"

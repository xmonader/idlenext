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


class TestSettingsRobustness:
    """Corrupt files, bad types, atomic persistence."""

    def test_corrupt_json_falls_back_and_backs_up(self, tmp_path):
        cfg = tmp_path / "settings.json"
        cfg.write_text('{"font_size": 1', encoding="utf-8")
        s = Settings(cfg)
        assert s.font_size == DEFAULT_SETTINGS["font_size"]
        assert (tmp_path / "settings.json.corrupt").read_text(encoding="utf-8") == '{"font_size": 1'
        s.set("font_size", 14)
        assert json.loads(cfg.read_text(encoding="utf-8"))["font_size"] == 14

    def test_non_dict_json_does_not_crash(self, tmp_path):
        cfg = tmp_path / "settings.json"
        cfg.write_text("[1, 2]", encoding="utf-8")
        assert Settings(cfg).font_size == DEFAULT_SETTINGS["font_size"]

    def test_undecodable_bytes_do_not_crash(self, tmp_path):
        cfg = tmp_path / "settings.json"
        cfg.write_bytes(b'\xff\xfe\x00bad')
        assert Settings(cfg).tab_width == DEFAULT_SETTINGS["tab_width"]

    def test_invalid_types_ignored(self, tmp_path):
        cfg = tmp_path / "settings.json"
        cfg.write_text(json.dumps({
            "font_size": "big", "use_tabs": 1, "theme": ["x"],
            "recent_files": "a.py", "tab_width": True, "word_wrap": True,
        }), encoding="utf-8")
        s = Settings(cfg)
        assert s.font_size == DEFAULT_SETTINGS["font_size"]
        assert s.get("use_tabs") is False
        assert s.theme == "light"
        assert s.get_recent_files() == []
        assert s.tab_width == 4
        assert s.get("word_wrap") is True

    def test_defaults_not_mutated_by_recent_files(self, tmp_path):
        s = Settings(tmp_path / "a.json")
        s.add_recent_file("/x.py")
        assert DEFAULT_SETTINGS["recent_files"] == []
        assert Settings(tmp_path / "b.json").get_recent_files() == []

    def test_save_leaves_no_temp_files_and_failure_keeps_original(self, tmp_path, monkeypatch):
        cfg = tmp_path / "settings.json"
        s = Settings(cfg)
        s.set("font_size", 13)
        assert [p.name for p in tmp_path.iterdir()] == ["settings.json"]

        import idlenext.core.utils as utils
        monkeypatch.setattr(utils.os, "replace", lambda *a: (_ for _ in ()).throw(OSError("boom")))
        with pytest.raises(OSError):
            s.set("font_size", 20)
        monkeypatch.undo()
        assert json.loads(cfg.read_text(encoding="utf-8"))["font_size"] == 13
        assert [p.name for p in tmp_path.iterdir()] == ["settings.json"]

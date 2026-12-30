"""Configuration management for IdleNext."""

import copy
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional

from idlenext.core.keymap import KeyMap
from idlenext.core.utils import atomic_write_text, get_config_dir

logger = logging.getLogger(__name__)


DEFAULT_SETTINGS = {
    # Editor settings
    "font_family": "Monospace",
    "font_size": 11,
    "tab_width": 4,
    "use_tabs": False,
    "show_line_numbers": True,
    "highlight_current_line": True,
    "word_wrap": False,
    "auto_indent": True,
    "auto_complete": True,
    "complete_while_typing": True,  # open the popup after three letters
    "live_diagnostics": True,
    "show_whitespace": False,
    "show_minimap": False,
    "show_code_context": False,
    "code_context_max_lines": 10,

    # Theme
    "theme": "light",

    # Window settings
    "window_width": 1200,
    "window_height": 800,
    "sidebar_width": 250,
    "shell_height": 200,

    # Shell settings
    "shell_font_family": "Monospace",
    "shell_font_size": 11,
    "shell_squeeze_lines": 50,  # an output burst this long becomes a button

    # Recent files
    "recent_files": [],
    "max_recent_files": 10,

    # Last opened project
    "last_project": None,
    "recent_projects": [],

    # Interpreter for user code: "auto" or an interpreter path
    "python_interpreter": "auto",

    # Auto-save
    "auto_save": False,
    "auto_save_interval": 60,  # seconds

    # Keyboard shortcuts the user changed: command id -> key, e.g. {"toggle_comment": "Ctrl+Shift+K"}
    "key_bindings": {},
}


class Settings:
    """Manages IdleNext configuration settings.

    Settings are stored in ~/.idlenext/settings.json
    """

    def __init__(self, config_file: Optional[Path] = None):
        """Initialize settings.

        Args:
            config_file: Optional path to config file. Defaults to
                ~/.idlenext/settings.json
        """
        if config_file is None:
            config_file = get_config_dir() / "settings.json"
        self.config_file = config_file
        self._settings: Dict[str, Any] = copy.deepcopy(DEFAULT_SETTINGS)
        self._keymap: Optional[KeyMap] = None
        self._load()

    @property
    def keymap(self) -> KeyMap:
        """The keyboard shortcuts, shared by every window that uses these settings."""
        if self._keymap is None:
            self._keymap = KeyMap(self)
        return self._keymap

    @staticmethod
    def _valid_type(key: str, value: Any) -> bool:
        """True if value has the same type as the default for key."""
        default = DEFAULT_SETTINGS[key]
        if default is None:
            return value is None or isinstance(value, str)
        if isinstance(default, bool):
            return isinstance(value, bool)
        if isinstance(default, int):
            return isinstance(value, int) and not isinstance(value, bool)
        if isinstance(default, list):
            return isinstance(value, list) and all(isinstance(v, str) for v in value)
        return isinstance(value, type(default))

    def _backup_corrupt(self) -> None:
        """Move an unreadable settings file aside so it is not overwritten."""
        backup = self.config_file.with_name(self.config_file.name + ".corrupt")
        try:
            os.replace(self.config_file, backup)
            logger.warning("Corrupt settings moved to %s", backup)
        except OSError as e:
            logger.warning("Could not back up corrupt settings: %s", e)

    def _load(self) -> None:
        """Load settings from disk, falling back to defaults on any problem."""
        if not self.config_file.exists():
            return
        try:
            with open(self.config_file, 'r', encoding='utf-8') as f:
                saved = json.load(f)
            if not isinstance(saved, dict):
                raise ValueError(f"expected a JSON object, got {type(saved).__name__}")
        except (ValueError, UnicodeDecodeError) as e:
            # JSONDecodeError is a ValueError
            logger.warning("Invalid settings file %s: %s", self.config_file, e)
            self._backup_corrupt()
            return
        except OSError as e:
            logger.warning("Cannot read settings file %s: %s", self.config_file, e)
            return
        # Merge with defaults (so new settings get default values)
        for key, value in saved.items():
            if key not in self._settings:
                continue
            if self._valid_type(key, value):
                self._settings[key] = value
            else:
                logger.warning("Ignoring setting %r with invalid value %r", key, value)

    def save(self) -> None:
        """Save settings to disk atomically."""
        self.config_file.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(self.config_file, json.dumps(self._settings, indent=2))

    def get(self, key: str, default: Any = None) -> Any:
        """Get a setting value.

        Args:
            key: Setting name
            default: Default value if key not found

        Returns:
            The setting value or default
        """
        return self._settings.get(key, default)

    def set(self, key: str, value: Any, save: bool = True) -> None:
        """Set a setting value.

        Args:
            key: Setting name
            value: New value
            save: Whether to immediately persist to disk
        """
        self._settings[key] = value
        if save:
            self.save()

    def reset(self, key: Optional[str] = None) -> None:
        """Reset settings to defaults.

        Args:
            key: Specific setting to reset, or None to reset all
        """
        if key is None:
            self._settings = copy.deepcopy(DEFAULT_SETTINGS)
        elif key in DEFAULT_SETTINGS:
            self._settings[key] = copy.deepcopy(DEFAULT_SETTINGS[key])
        self.save()
        if self._keymap is not None and key in (None, KeyMap.SETTING):
            self._keymap.reload()

    def add_recent_file(self, filepath: str) -> None:
        """Add a file to the recent files list."""
        recent = [f for f in self._settings.get("recent_files", []) if f != filepath]

        # Add to front
        recent.insert(0, filepath)

        # Trim to max length
        max_recent = max(0, self._settings.get("max_recent_files", 10))
        recent = recent[:max_recent]

        self._settings["recent_files"] = recent
        self.save()

    def get_recent_files(self) -> list:
        """Get the list of recent files."""
        return self._settings.get("recent_files", [])

    @property
    def font_family(self) -> str:
        return self.get("font_family", "Monospace")

    @property
    def font_size(self) -> int:
        return self.get("font_size", 11)

    @property
    def tab_width(self) -> int:
        return self.get("tab_width", 4)

    @property
    def theme(self) -> str:
        return self.get("theme", "light")

    @theme.setter
    def theme(self, value: str) -> None:
        self.set("theme", value)

    def __getitem__(self, key: str) -> Any:
        return self.get(key)

    def __setitem__(self, key: str, value: Any) -> None:
        self.set(key, value)

"""Tests for theme system."""

import pytest

from idlenext.services.syntax.themes import (
    Theme,
    THEMES,
    get_theme,
    get_theme_names,
    LIGHT_THEME,
    DARK_THEME,
    MONOKAI_THEME,
)


class TestTheme:
    """Tests for Theme dataclass."""

    def test_theme_attributes(self):
        """Test theme has required attributes."""
        theme = LIGHT_THEME

        # Editor colors
        assert theme.background
        assert theme.foreground
        assert theme.cursor
        assert theme.selection
        assert theme.current_line
        assert theme.line_numbers_bg
        assert theme.line_numbers_fg

        # Syntax colors
        assert theme.keyword
        assert theme.builtin
        assert theme.string
        assert theme.comment
        assert theme.number
        assert theme.operator
        assert theme.decorator
        assert theme.class_name
        assert theme.function_name

    def test_theme_defaults(self):
        """Test theme default values are set."""
        theme = Theme(
            name="test",
            background="#fff",
            foreground="#000",
            cursor="#000",
            selection="#ccc",
            current_line="#eee",
            line_numbers_bg="#f0f0f0",
            line_numbers_fg="#999",
            keyword="#00f",
            builtin="#909",
            string="#0a0",
            comment="#d00",
            number="#f80",
            operator="#000",
            decorator="#a50",
            class_name="#00f",
            function_name="#00a",
            parameter="#a50",
            self_param="#909",
            constant="#00f",
            error="#f00",
            bracket_match="#cfc",
            bracket_mismatch="#fcc",
        )

        # Defaults should be set
        assert theme.shell_stdout == "#000"  # Same as foreground
        assert theme.shell_stderr == "#f00"  # Same as error
        assert theme.shell_prompt == "#00f"  # Same as keyword


class TestGetTheme:
    """Tests for get_theme function."""

    def test_get_light_theme(self):
        """Test getting light theme."""
        theme = get_theme("light")
        assert theme.name == "light"
        assert theme == LIGHT_THEME

    def test_get_dark_theme(self):
        """Test getting dark theme."""
        theme = get_theme("dark")
        assert theme.name == "dark"
        assert theme == DARK_THEME

    def test_get_monokai_theme(self):
        """Test getting monokai theme."""
        theme = get_theme("monokai")
        assert theme.name == "monokai"
        assert theme == MONOKAI_THEME

    def test_get_unknown_theme(self):
        """Test getting unknown theme returns light."""
        theme = get_theme("unknown")
        assert theme == LIGHT_THEME

    def test_get_solarized_themes(self):
        """Test solarized themes."""
        light = get_theme("solarized-light")
        dark = get_theme("solarized-dark")

        assert light.name == "solarized-light"
        assert dark.name == "solarized-dark"


class TestGetThemeNames:
    """Tests for get_theme_names function."""

    def test_returns_list(self):
        """Test returns a list."""
        names = get_theme_names()
        assert isinstance(names, list)

    def test_contains_builtin_themes(self):
        """Test contains built-in themes."""
        names = get_theme_names()
        assert "light" in names
        assert "dark" in names
        assert "monokai" in names

    def test_matches_themes_dict(self):
        """Test matches THEMES dictionary."""
        names = get_theme_names()
        assert set(names) == set(THEMES.keys())


class TestThemeRegistry:
    """Tests for THEMES registry."""

    def test_all_themes_valid(self):
        """Test all registered themes are valid Theme objects."""
        for name, theme in THEMES.items():
            assert isinstance(theme, Theme)
            assert theme.name == name

    def test_themes_have_distinct_colors(self):
        """Test themes have different color schemes."""
        light = THEMES["light"]
        dark = THEMES["dark"]

        # Light and dark should have different backgrounds
        assert light.background != dark.background
        assert light.foreground != dark.foreground

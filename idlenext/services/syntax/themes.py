"""Theme definitions for syntax highlighting."""

from dataclasses import dataclass
from typing import Dict


@dataclass
class Theme:
    """Color theme for the editor."""
    name: str

    # Editor colors
    background: str
    foreground: str
    cursor: str
    selection: str
    current_line: str
    line_numbers_bg: str
    line_numbers_fg: str

    # Syntax colors
    keyword: str
    builtin: str
    string: str
    comment: str
    number: str
    operator: str
    decorator: str
    class_name: str
    function_name: str
    parameter: str
    self_param: str
    constant: str
    error: str

    # Bracket matching
    bracket_match: str
    bracket_mismatch: str

    # Shell colors
    shell_stdout: str = ""
    shell_stderr: str = ""
    shell_prompt: str = ""

    # Debugger colors
    breakpoint_bg: str = ""
    current_line_debug: str = ""

    # Chrome appearance this theme pairs with ("light" or "dark")
    appearance: str = "light"

    def __post_init__(self):
        # Set defaults for optional colors
        if not self.shell_stdout:
            self.shell_stdout = self.foreground
        if not self.shell_stderr:
            self.shell_stderr = self.error
        if not self.shell_prompt:
            self.shell_prompt = self.keyword
        if not self.breakpoint_bg:
            self.breakpoint_bg = "#ffcccc"
        if not self.current_line_debug:
            self.current_line_debug = "#ffffcc"


# Built-in themes
LIGHT_THEME = Theme(
    name="light",
    appearance="light",
    background="#ffffff",
    foreground="#1d1d1f",
    cursor="#1d1d1f",
    selection="#cce0fa",
    current_line="#f5f7fa",
    line_numbers_bg="#ffffff",
    line_numbers_fg="#8e8e93",
    keyword="#9b2393",
    builtin="#0f6e9e",
    string="#b5391f",
    comment="#6b7280",
    number="#0b6bcb",
    operator="#1d1d1f",
    decorator="#8a5a00",
    class_name="#176b87",
    function_name="#2f5da8",
    parameter="#8a4b08",
    self_param="#9b2393",
    constant="#0b6bcb",
    error="#c9302c",
    bracket_match="#d5ebd0",
    bracket_mismatch="#f8d0ce",
    shell_stdout="#1d1d1f",
    shell_stderr="#c9302c",
    shell_prompt="#0a64d6",
    breakpoint_bg="#fbd5d3",
    current_line_debug="#fff3c4",
)

DARK_THEME = Theme(
    name="dark",
    appearance="dark",
    background="#1e1e1e",
    foreground="#d4d4d4",
    cursor="#ffffff",
    selection="#264f78",
    current_line="#262628",
    line_numbers_bg="#1e1e1e",
    line_numbers_fg="#7a7a80",
    keyword="#c586c0",
    builtin="#4ec9b0",
    string="#ce9178",
    comment="#7f9f6d",
    number="#b5cea8",
    operator="#d4d4d4",
    decorator="#dcdcaa",
    class_name="#4ec9b0",
    function_name="#dcdcaa",
    parameter="#9cdcfe",
    self_param="#569cd6",
    constant="#4fc1ff",
    error="#f2736f",
    bracket_match="#3b4f2a",
    bracket_mismatch="#5a1d1d",
    shell_stdout="#d4d4d4",
    shell_stderr="#f2736f",
    shell_prompt="#6cb0ff",
    breakpoint_bg="#5a1d1d",
    current_line_debug="#4a4a00",
)

MONOKAI_THEME = Theme(
    name="monokai",
    appearance="dark",
    background="#272822",
    foreground="#f8f8f2",
    cursor="#f8f8f0",
    selection="#49483e",
    current_line="#3e3d32",
    line_numbers_bg="#272822",
    line_numbers_fg="#90908a",
    keyword="#f92672",
    builtin="#66d9ef",
    string="#e6db74",
    comment="#75715e",
    number="#ae81ff",
    operator="#f92672",
    decorator="#66d9ef",
    class_name="#a6e22e",
    function_name="#a6e22e",
    parameter="#fd971f",
    self_param="#fd971f",
    constant="#ae81ff",
    error="#f92672",
    bracket_match="#49483e",
    bracket_mismatch="#f92672",
    shell_stdout="#f8f8f2",
    shell_stderr="#f92672",
    shell_prompt="#a6e22e",
    breakpoint_bg="#f926724d",
    current_line_debug="#e6db744d",
)

SOLARIZED_LIGHT_THEME = Theme(
    name="solarized-light",
    background="#fdf6e3",
    foreground="#657b83",
    cursor="#657b83",
    selection="#eee8d5",
    current_line="#eee8d5",
    line_numbers_bg="#fdf6e3",
    line_numbers_fg="#93a1a1",
    keyword="#859900",
    builtin="#268bd2",
    string="#2aa198",
    comment="#93a1a1",
    number="#d33682",
    operator="#657b83",
    decorator="#b58900",
    class_name="#268bd2",
    function_name="#268bd2",
    parameter="#cb4b16",
    self_param="#268bd2",
    constant="#cb4b16",
    error="#dc322f",
    bracket_match="#eee8d5",
    bracket_mismatch="#dc322f",
    shell_stdout="#657b83",
    shell_stderr="#dc322f",
    shell_prompt="#859900",
)

SOLARIZED_DARK_THEME = Theme(
    name="solarized-dark",
    appearance="dark",
    background="#002b36",
    foreground="#839496",
    cursor="#839496",
    selection="#073642",
    current_line="#073642",
    line_numbers_bg="#002b36",
    line_numbers_fg="#586e75",
    keyword="#859900",
    builtin="#268bd2",
    string="#2aa198",
    comment="#586e75",
    number="#d33682",
    operator="#839496",
    decorator="#b58900",
    class_name="#268bd2",
    function_name="#268bd2",
    parameter="#cb4b16",
    self_param="#268bd2",
    constant="#cb4b16",
    error="#dc322f",
    bracket_match="#073642",
    bracket_mismatch="#dc322f",
    shell_stdout="#839496",
    shell_stderr="#dc322f",
    shell_prompt="#859900",
)

# Theme registry
THEMES: Dict[str, Theme] = {
    "light": LIGHT_THEME,
    "dark": DARK_THEME,
    "monokai": MONOKAI_THEME,
    "solarized-light": SOLARIZED_LIGHT_THEME,
    "solarized-dark": SOLARIZED_DARK_THEME,
}


def get_theme(name: str) -> Theme:
    """Get a theme by name.

    Args:
        name: Theme name (light, dark, monokai, solarized-light, solarized-dark)

    Returns:
        The theme, or light theme if not found
    """
    return THEMES.get(_normalize(name), LIGHT_THEME)


def _normalize(name: str) -> str:
    return str(name).strip().lower().replace("_", "-")


def appearance_for(name: str) -> str:
    """Chrome appearance ("light" or "dark") that pairs with a theme name."""
    return get_theme(name).appearance


def get_theme_names() -> list:
    """Get list of available theme names."""
    return list(THEMES.keys())

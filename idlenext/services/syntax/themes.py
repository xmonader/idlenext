"""Theme definitions for syntax highlighting."""

from dataclasses import dataclass, field
from typing import Dict, Optional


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
    background="#ffffff",
    foreground="#000000",
    cursor="#000000",
    selection="#b4d5fe",
    current_line="#f5f5f5",
    line_numbers_bg="#f0f0f0",
    line_numbers_fg="#999999",
    keyword="#0000ff",
    builtin="#900090",
    string="#00aa00",
    comment="#dd0000",
    number="#ff8000",
    operator="#000000",
    decorator="#aa5500",
    class_name="#0000ff",
    function_name="#0000aa",
    parameter="#aa5500",
    self_param="#900090",
    constant="#0000ff",
    error="#ff0000",
    bracket_match="#ccffcc",
    bracket_mismatch="#ffcccc",
    shell_stdout="#000000",
    shell_stderr="#cc0000",
    shell_prompt="#0000ff",
    breakpoint_bg="#ffcccc",
    current_line_debug="#ffffaa",
)

DARK_THEME = Theme(
    name="dark",
    background="#1e1e1e",
    foreground="#d4d4d4",
    cursor="#ffffff",
    selection="#264f78",
    current_line="#282828",
    line_numbers_bg="#1e1e1e",
    line_numbers_fg="#858585",
    keyword="#569cd6",
    builtin="#4ec9b0",
    string="#ce9178",
    comment="#6a9955",
    number="#b5cea8",
    operator="#d4d4d4",
    decorator="#dcdcaa",
    class_name="#4ec9b0",
    function_name="#dcdcaa",
    parameter="#9cdcfe",
    self_param="#4ec9b0",
    constant="#4fc1ff",
    error="#f44747",
    bracket_match="#4a5d23",
    bracket_mismatch="#5a1d1d",
    shell_stdout="#d4d4d4",
    shell_stderr="#f44747",
    shell_prompt="#569cd6",
    breakpoint_bg="#5a1d1d",
    current_line_debug="#4a4a00",
)

MONOKAI_THEME = Theme(
    name="monokai",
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
    return THEMES.get(name, LIGHT_THEME)


def get_theme_names() -> list:
    """Get list of available theme names."""
    return list(THEMES.keys())

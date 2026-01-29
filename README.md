# IdleNext

A modern, beginner-friendly Python IDE built with Tkinter, designed as an improved alternative to Python IDLE.

## Features

- **Syntax Highlighting**: Beautiful syntax coloring with multiple themes (Light, Dark, Monokai, Solarized)
- **Code Completion**: Smart completions powered by Jedi (optional) with fallback to keyword completion
- **Symbol Browser**: Outline view showing classes, functions, and variables with click-to-navigate
- **Go to Definition**: Jump to symbol definitions (F12) and find references (Shift+F12)
- **Integrated Debugger**: Set breakpoints, step through code, inspect variables
- **Python Shell**: Interactive REPL with command history
- **Multi-file Support**: Work with multiple files using tabs
- **Project Browser**: File tree sidebar for easy navigation
- **Find & Replace**: Search and replace with regex support
- **Regex Tester**: Interactive regex testing tool with match highlighting
- **Customizable**: Preferences for fonts, themes, indentation, and more

## Installation

### From Source

```bash
git clone https://github.com/yourusername/idlenext.git
cd idlenext
pip install -e .
```

### With Code Completion Support

For enhanced code completion, install with the `completion` extra:

```bash
pip install -e ".[completion]"
```

## Usage

### Command Line

```bash
# Launch IdleNext
idlenext

# Open a file directly
idlenext path/to/script.py

# Run as module
python -m idlenext
```

### Basic Operations

- **New File**: Ctrl+N
- **Open File**: Ctrl+O
- **Save**: Ctrl+S
- **Save As**: Ctrl+Shift+S
- **Close Tab**: Ctrl+W
- **Undo/Redo**: Ctrl+Z / Ctrl+Y
- **Find**: Ctrl+F
- **Replace**: Ctrl+H
- **Go to Line**: Ctrl+G
- **Go to Symbol**: Ctrl+Shift+O
- **Go to Definition**: F12
- **Find References**: Shift+F12
- **Regex Tester**: Ctrl+Shift+R
- **Code Completion**: Ctrl+Space or type '.'

### Running Code

- **Run File**: F5
- **Debug File**: F5 (with debug panel visible)
- **Run Selection**: Select code, then Run > Run Selection

### Debugging

- **Toggle Breakpoint**: F9 or click the line number margin
- **Step Into**: F11
- **Step Over**: F10
- **Step Out**: Shift+F11
- **Continue**: F5
- **Stop Debugging**: Shift+F5

## Themes

IdleNext comes with several built-in themes:

- **Light**: Classic light theme (default)
- **Dark**: Modern dark theme
- **Monokai**: Popular colorful dark theme
- **Solarized Light**: Solarized color scheme (light variant)
- **Solarized Dark**: Solarized color scheme (dark variant)

Change themes via View > Theme menu.

## Configuration

Settings are stored in `~/.idlenext/settings.json`. You can edit preferences through View > Preferences.

### Configurable Options

- Font family and size
- Tab width (spaces vs tabs)
- Line numbers visibility
- Current line highlighting
- Auto-indent
- Code completion on/off
- Window and panel sizes

## Requirements

- Python 3.8+
- Tkinter (usually included with Python)
- Optional: Jedi (for enhanced code completion)

## Development

### Running Tests

```bash
pip install -e ".[dev]"
pytest tests/
```

### Project Structure

```
idlenext/
├── __init__.py              # Package init, version
├── __main__.py              # Entry point
├── app.py                   # Main application class
├── core/
│   ├── settings.py          # Configuration management
│   ├── project.py           # Project/workspace management
│   └── utils.py             # Utilities
├── ui/
│   ├── main_window.py       # Main window
│   ├── editor.py            # Code editor widget
│   ├── shell.py             # Python REPL
│   ├── filetree.py          # File browser
│   ├── tab_manager.py       # Tab management
│   ├── debug_panel.py       # Debugger UI
│   ├── status_bar.py        # Status bar
│   └── dialogs/             # Dialog windows
├── services/
│   ├── syntax/
│   │   ├── highlighter.py   # Syntax highlighting
│   │   └── themes.py        # Theme definitions
│   ├── completion/
│   │   ├── completer.py     # Code completion
│   │   └── popup.py         # Completion popup
│   └── debugger/
│       ├── debugger.py      # Debug session
│       └── breakpoints.py   # Breakpoint management
└── resources/
    └── themes/              # Theme files
```

## License

MIT License - see LICENSE file for details.

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## Acknowledgments

- Inspired by Python IDLE
- Uses design patterns from IDLE's text processing
- Themes inspired by popular editors

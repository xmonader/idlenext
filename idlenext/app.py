"""Main application class for IdleNext."""

import gc
import tkinter as tk
from tkinter import ttk

from idlenext.core.settings import Settings
from idlenext.ui.main_window import MainWindow


class IdleNextApp:
    """Main IdleNext application."""

    def __init__(self):
        """Initialize the application."""
        # Create root window
        self.root = tk.Tk()
        self.root.title("IdleNext")

        # Load settings
        self.settings = Settings()

        # Configure window size
        width = self.settings.get("window_width", 1200)
        height = self.settings.get("window_height", 800)
        self.root.geometry(f"{width}x{height}")

        # Set minimum size
        self.root.minsize(800, 600)

        # Configure ttk style
        self._configure_style()

        # Create main window
        self.main_window = MainWindow(self.root, self.settings)

        # Handle window close
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        # Center window on screen
        self._center_window()

    def _configure_style(self) -> None:
        """Configure ttk style."""
        style = ttk.Style()

        # Try to use a modern theme
        available_themes = style.theme_names()
        preferred_themes = ['clam', 'alt', 'default']

        for theme in preferred_themes:
            if theme in available_themes:
                style.theme_use(theme)
                break

        # Configure some styles
        style.configure("TNotebook", tabmargins=[2, 5, 2, 0])
        style.configure("TNotebook.Tab", padding=[10, 2])

    def _center_window(self) -> None:
        """Center the window on screen."""
        self.root.update_idletasks()

        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()

        window_width = self.root.winfo_width()
        window_height = self.root.winfo_height()

        x = (screen_width - window_width) // 2
        y = (screen_height - window_height) // 2

        self.root.geometry(f"+{x}+{y}")

    def _on_close(self) -> None:
        """Handle window close."""
        # Save window size
        self.settings.set("window_width", self.root.winfo_width(), save=False)
        self.settings.set("window_height", self.root.winfo_height(), save=False)
        self.settings.save()

        # Let main window handle close
        self.main_window._exit()

    def run(self) -> None:
        """Run the application main loop."""
        self.root.mainloop()
        # Drop the destroyed Tk interpreter on this (main) thread: left to the
        # cyclic GC it can be finalized on a worker thread, which aborts Tcl.
        gc.collect()

    def open_file(self, filepath: str) -> None:
        """Open a file in the editor.

        Args:
            filepath: Path to the file to open
        """
        self.main_window.open_file(filepath)

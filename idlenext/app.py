"""Main application class for IdleNext."""

import gc
import tkinter as tk

from idlenext.core.logging_setup import setup_logging
from idlenext.core.settings import Settings
from idlenext.resources.icon import install_app_icon
from idlenext.services.syntax.themes import appearance_for
from idlenext.ui import design
from idlenext.ui.main_window import MainWindow


class IdleNextApp:
    """Main IdleNext application."""

    def __init__(self):
        """Initialize the application."""
        setup_logging()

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

        # Apply the design system (fonts, ttk styles, classic tk defaults)
        design.apply_appearance(
            self.root,
            appearance_for(self.settings.theme),
            code_family=self.settings.font_family,
            code_size=self.settings.font_size,
        )

        install_app_icon(self.root)

        # Create main window
        self.main_window = MainWindow(self.root, self.settings, start_empty=True)

        # Handle window close
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        # Center window on screen
        self._center_window()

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

"""Main window for IdleNext."""

import logging
import os
import queue
import re
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from typing import Callable, Optional, Dict, List, Tuple

from idlenext.core.settings import Settings
from idlenext.core.project import Project
from idlenext.core.filestamp import stamp_path
from idlenext.core.logging_setup import log_path
from idlenext.core.textio import read_text_file
from idlenext.ui import design
from idlenext.services.completion.completer import JEDI_MISSING_EVENT, Completer
from idlenext.services.syntax.themes import get_theme, get_theme_names
from idlenext.services.debugger.breakpoints import BreakpointManager
from idlenext.services.debugger.debugger import IdleNextDebugger, DebugEvent
from idlenext.services.debugger.event_queue import DebugEventQueue
from idlenext.services.diagnostics.analyzer import DiagnosticAnalyzer
from idlenext.ui.editor_help import EditorHelp
from idlenext.ui.code_navigation import CodeNavigation
from idlenext.services.snippets.manager import SnippetManager
from idlenext.ui.dialogs.key_capture import tk_accepts
from idlenext.core.keymap import shadow_sequences
from idlenext.ui.editor import APP_SHORTCUT_TAG, CodeEditor, install_shortcut_tag
from idlenext.ui.encoding_save import write_editor_text
from idlenext.ui.external_changes import ExternalChangeGuard
from idlenext.ui.recovery_manager import RecoveryManager
from idlenext.ui.session_manager import SessionManager
from idlenext.ui.shell import PythonShell
from idlenext.ui.explorer_ops import ExplorerOps
from idlenext.ui.filetree import FileTree
from idlenext.ui.tab_manager import TabManager
from idlenext.ui.welcome import WelcomeScreen
from idlenext.ui.status_bar import StatusBar
from idlenext.ui.interpreter_controller import InterpreterController
from idlenext.core import interpreters as ip
from idlenext.ui.debug_panel import DebugPanel
from idlenext.ui.breakpoint_menu import populate_breakpoint_menu, location
from idlenext.ui.dialogs.breakpoint_condition import BreakpointConditionDialog
from idlenext.ui.dialogs.run_arguments import ask_run_arguments
from idlenext.ui.dialogs.shortcuts import KeyboardShortcutsDialog, shortcut_rows
from idlenext.ui.symbol_browser import SymbolBrowser, SymbolSearchDialog, SymbolExtractor
from idlenext.ui.dialogs import (
    FindReplaceDialog, PreferencesDialog, AboutDialog, GotoLineDialog, RegexTesterDialog,
    SearchInFilesDialog, CommandPalette, Command
)


# The editor never shrinks below these sizes when panels are resized
_MIN_EDITOR_WIDTH = 200
# Same limits as the Font size field in Preferences (ui/dialogs/preferences.py).
FONT_SIZE_MIN, FONT_SIZE_MAX = 8, 72
_DEBUG_POLL_BUDGET = 0.025  # seconds of debugger events handled per timer tick
_MIN_EDITOR_HEIGHT = 150


class MainWindow(ttk.Frame):
    """Main application window."""

    def __init__(self, parent: tk.Tk, settings: Settings, start_empty: bool = False):
        super().__init__(parent)

        self.parent = parent
        self.settings = settings
        self.keymap = settings.keymap
        self.keymap.sanitize(self._tk_accepts_sequence)  # saved keys Tk rejects are dropped
        self._key_menu_entries: Dict[str, List[Tuple[tk.Menu, int]]] = {}
        self._bound_sequences: List[str] = []
        self.project: Optional[Project] = None
        self._project_path: Optional[str] = None  # For Jedi completion context
        self._editors: Dict[str, CodeEditor] = {}  # tab_id -> editor
        self._find_dialog: Optional[FindReplaceDialog] = None
        self._find_highlighted = None  # editor currently showing find highlights
        self._find_query: Optional[Tuple[str, bool, bool]] = None
        self._regex_dialog: Optional[RegexTesterDialog] = None
        self._search_in_files_dialog: Optional[SearchInFilesDialog] = None
        self._symbol_extractor = SymbolExtractor()
        self._modified_timers: Dict[str, str] = {}  # tab_id -> after id
        self._debug_queue = DebugEventQueue()
        self._debug_poll_id: Optional[str] = None
        self._zen_mode = False
        self._zen_mode_state = {}  # Store state before entering zen mode
        # Session zoom of the editor and shell fonts; None shows the Preferences size
        self._zoom_size: Optional[int] = None
        self._shell_zoom_size: Optional[int] = None
        # Sidebar width and shell height last applied, so a theme switch
        # does not undo a sash the user dragged
        self._applied_panel_sizes = (self.settings.get("sidebar_width"),
                                     self.settings.get("shell_height"))
        self._sidebar_size_stale = False
        self._shell_size_stale = False

        # Initialize services
        self.breakpoint_manager = BreakpointManager(on_change=self._on_breakpoints_changed)
        self.debugger = IdleNextDebugger(self.breakpoint_manager)
        self.debugger.set_event_callback(self._on_debug_event)
        self.debugger.set_output_throttle(self._debug_queue.wait_for_room)
        self.interpreter = InterpreterController(self)
        self.diagnostic_analyzer = DiagnosticAnalyzer()
        self.snippet_manager = SnippetManager()
        self._guard = ExternalChangeGuard(self)
        self._recovery = RecoveryManager(self)
        self._session = SessionManager(self)

        # Surface exceptions raised in Tk callbacks instead of losing them
        self._in_callback_error = False
        parent.report_callback_exception = self._report_callback_exception

        # Create UI
        self._create_menu()
        self._create_layout()
        self._create_bindings()
        self._unsubscribe_keys = self.keymap.subscribe(self._on_keys_changed)
        self.editor_help = EditorHelp(self)
        self.navigation = CodeNavigation(self)
        self.interpreter.attach()
        parent.bind("<FocusIn>", self._on_app_focus, add="+")
        parent.after(500, Completer.warm_up)  # after the first paint
        self._told_jedi_missing = False
        parent.winfo_toplevel().bind(JEDI_MISSING_EVENT, self._on_jedi_missing)

        # Apply initial theme
        self._apply_theme()

        # Pack self
        self.pack(fill="both", expand=True)

        # Create initial untitled tab (or show the welcome screen)
        if not start_empty:
            self._new_file()

        self._restore_last_project()
        self._recovery.start()

        self.bind("<Destroy>", self._on_window_destroy, add="+")
        self._poll_debug_events()
        # Saved panel sizes apply once the centre column has a real height
        self._startup_sizes_pending = True
        self.center_paned.bind("<Configure>", self._on_center_configure, add="+")
        self._split_after_id = self.after_idle(self._init_editor_split)

    def _init_editor_split(self) -> None:
        """Apply the saved panel sizes on first layout."""
        self._split_after_id = None
        try:
            self.update_idletasks()
            self._apply_startup_sizes()
        except tk.TclError:
            pass

    def _on_center_configure(self, event) -> None:
        """Apply the saved sizes once the window has been laid out."""
        self._apply_startup_sizes()

    def _apply_startup_sizes(self) -> None:
        """Apply saved panel sizes once, when the window has a real layout yet."""
        if not self._startup_sizes_pending:
            return
        if self.center_paned.winfo_height() <= 1 or self.main_paned.winfo_width() <= 1:
            return
        self._startup_sizes_pending = False
        self._apply_panel_sizes()

    def _apply_panel_sizes(self) -> None:
        """Set the sidebar width and shell height from settings, keeping the editor visible.

        Panes that are hidden or an unmapped window (size 1) are skipped.
        """
        panes = self.main_paned.panes()
        if self.main_paned.winfo_width() > 1 and str(self.sidebar) in panes:
            outline_width = self.outline_frame.winfo_reqwidth() if str(self.outline_frame) in panes else 0
            room = self.main_paned.winfo_width() - outline_width - _MIN_EDITOR_WIDTH
            width = min(self.settings.get("sidebar_width"), room)
            self.main_paned.sashpos(0, max(width, 0))

        height = self.center_paned.winfo_height()
        if height > 1 and str(self.shell_frame) in self.center_paned.panes():
            shell = min(self.settings.get("shell_height"), height - _MIN_EDITOR_HEIGHT)
            self.center_paned.sashpos(0, height - max(shell, 0))

    def _apply_panel_sizes_if_changed(self) -> None:
        """Resize panels only when their saved sizes differ from the last applied ones."""
        saved = (self.settings.get("sidebar_width"), self.settings.get("shell_height"))
        if saved == self._applied_panel_sizes:
            return
        # A hidden panel cannot take its new size now; remember to do it on show
        if saved[0] != self._applied_panel_sizes[0] and str(self.sidebar) not in self.main_paned.panes():
            self._sidebar_size_stale = True
        if saved[1] != self._applied_panel_sizes[1] and str(self.shell_frame) not in self.center_paned.panes():
            self._shell_size_stale = True
        self._applied_panel_sizes = saved
        self._apply_panel_sizes()

    def _create_menu(self) -> None:
        """Create the menu bar."""
        self.menubar = tk.Menu(self.parent)
        self.parent.config(menu=self.menubar)

        # File menu
        file_menu = tk.Menu(self.menubar, tearoff=0)
        self.menubar.add_cascade(label="File", menu=file_menu)
        self._add_key_command(file_menu, "New file", self._new_file,
                              "new_file")
        self._add_key_command(file_menu, "Open file\u2026", self._open_file,
                              "open_file")
        file_menu.add_command(label="Open folder\u2026", command=self._open_folder)

        # Recent files submenu
        self.recent_menu = tk.Menu(file_menu, tearoff=0)
        file_menu.add_cascade(label="Open recent", menu=self.recent_menu)
        self._update_recent_menu()

        file_menu.add_separator()
        self._add_key_command(file_menu, "Save", self._save_file,
                              "save")
        self._add_key_command(file_menu, "Save as\u2026", self._save_file_as,
                              "save_as")
        file_menu.add_command(label="Save all", command=self._save_all)
        file_menu.add_separator()
        self._add_key_command(file_menu, "Close tab", self._close_tab,
                              "close_tab")
        file_menu.add_separator()
        self._add_key_command(file_menu, "Quit", self._exit,
                              "quit")

        # Edit menu
        edit_menu = tk.Menu(self.menubar, tearoff=0)
        self.menubar.add_cascade(label="Edit", menu=edit_menu)
        self._add_key_command(edit_menu, "Undo", self._undo,
                              "undo")
        self._add_key_command(edit_menu, "Redo", self._redo,
                              "redo")
        edit_menu.add_separator()
        self._add_key_command(edit_menu, "Cut", self._cut,
                              "cut")
        self._add_key_command(edit_menu, "Copy", self._copy,
                              "copy")
        self._add_key_command(edit_menu, "Paste", self._paste,
                              "paste")
        edit_menu.add_separator()
        self._add_key_command(edit_menu, "Select all", self._select_all,
                              "select_all")
        edit_menu.add_separator()
        self._add_key_command(edit_menu, "Find\u2026", self._show_find,
                              "find")
        self._add_key_command(edit_menu, "Replace\u2026", self._show_replace,
                              "replace")
        self._add_key_command(edit_menu, "Find in files\u2026", self._show_search_in_files,
                              "find_in_files")
        self._add_key_command(edit_menu, "Go to line\u2026", self._show_goto,
                              "goto_line")
        self._add_key_command(edit_menu, "Go to symbol\u2026", self._show_symbol_search,
                              "goto_symbol")
        edit_menu.add_separator()
        self._add_key_command(edit_menu, "Go to definition", self._goto_definition,
                              "goto_definition")
        self._add_key_command(edit_menu, "Find references", self._find_references,
                              "find_references")
        edit_menu.add_separator()
        self._add_key_command(edit_menu, "Indent", self._indent,
                              "indent")
        self._add_key_command(edit_menu, "Dedent", self._dedent,
                              "dedent")
        self._add_key_command(edit_menu, "Toggle comment", self._toggle_comment,
                              "toggle_comment")

        # Format menu
        format_menu = tk.Menu(self.menubar, tearoff=0)
        self.menubar.add_cascade(label="Format", menu=format_menu)
        format_menu.add_command(label="Strip trailing whitespace", command=self._strip_trailing_whitespace)
        format_menu.add_command(label="Tabify region", command=self._tabify_region)
        format_menu.add_command(label="Untabify region", command=self._untabify_region)
        format_menu.add_command(label="Comment out region", command=self._comment_region)
        format_menu.add_command(label="Uncomment region", command=self._uncomment_region)
        format_menu.add_separator()
        format_menu.add_command(label="Format paragraph", command=self._format_paragraph)
        format_menu.add_separator()
        format_menu.add_command(label="Toggle tabs", command=self._toggle_tabs)
        format_menu.add_command(label="New indent width\u2026", command=self._change_indent_width)

        # View menu
        view_menu = tk.Menu(self.menubar, tearoff=0)
        self.menubar.add_cascade(label="View", menu=view_menu)

        # Theme submenu
        theme_menu = tk.Menu(view_menu, tearoff=0)
        view_menu.add_cascade(label="Theme", menu=theme_menu)
        self._theme_var = tk.StringVar(master=self, value=self.settings.theme)
        for theme_name in get_theme_names():
            theme_menu.add_radiobutton(
                label=theme_name.title(),
                variable=self._theme_var,
                value=theme_name,
                command=lambda: self._set_theme(self._theme_var.get())
            )

        view_menu.add_separator()
        self._sidebar_var = tk.BooleanVar(master=self, value=True)
        view_menu.add_checkbutton(label="Show sidebar", variable=self._sidebar_var,
                                   command=self._toggle_sidebar)
        self._outline_var = tk.BooleanVar(master=self, value=True)
        view_menu.add_checkbutton(label="Show outline", variable=self._outline_var,
                                   command=self._toggle_outline)
        self._shell_var = tk.BooleanVar(master=self, value=True)
        view_menu.add_checkbutton(label="Show shell", variable=self._shell_var,
                                   command=self._toggle_shell)
        self._run_arguments: Dict[str, str] = {}  # file -> last typed arguments
        self._debug_var = tk.BooleanVar(master=self, value=False)
        view_menu.add_checkbutton(label="Show debug panel", variable=self._debug_var,
                                   command=self._toggle_debug)
        self._minimap_var = tk.BooleanVar(master=self, value=self.settings.get("show_minimap"))
        view_menu.add_checkbutton(label="Show minimap", variable=self._minimap_var,
                                   command=self._toggle_minimap)
        self._code_context_var = tk.BooleanVar(
            master=self, value=bool(self.settings.get("show_code_context")))
        view_menu.add_checkbutton(label="Code context", variable=self._code_context_var,
                                   command=self._toggle_code_context)
        view_menu.add_separator()
        self._add_key_command(view_menu, "Zen mode", self._toggle_zen_mode,
                              "zen_mode")
        self._add_key_command(view_menu, "Command palette\u2026", self._show_command_palette,
                              "command_palette")
        view_menu.add_separator()
        self._add_key_command(view_menu, "Next tab", lambda: self._cycle_tab(1),
                              "next_tab")
        self._add_key_command(view_menu, "Previous tab", lambda: self._cycle_tab(-1),
                              "previous_tab")
        view_menu.add_separator()
        self._add_key_command(view_menu, "Zoom in", self._zoom_in,
                              "zoom_in")
        self._add_key_command(view_menu, "Zoom out", self._zoom_out,
                              "zoom_out")
        self._add_key_command(view_menu, "Reset zoom", self._zoom_reset,
                              "zoom_reset")
        view_menu.add_separator()
        view_menu.add_command(label="Preferences\u2026", command=self._show_preferences)

        # Tools menu
        tools_menu = tk.Menu(self.menubar, tearoff=0)
        self.menubar.add_cascade(label="Tools", menu=tools_menu)
        self._add_key_command(tools_menu, "Regex tester\u2026", self._show_regex_tester,
                              "regex_tester")

        # Run menu
        run_menu = tk.Menu(self.menubar, tearoff=0)
        self.menubar.add_cascade(label="Run", menu=run_menu)
        self._add_key_command(run_menu, "Run file", self._run_file,
                              "run")
        run_menu.add_command(label="Run with arguments\u2026",
                             command=lambda: self._run_file(ask_args=True))
        run_menu.add_command(label="Run selection", command=self._run_selection)
        run_menu.add_separator()
        run_menu.add_command(label="Stop execution", command=self._stop_run)
        run_menu.add_command(label="Clear shell", command=self._clear_shell)
        run_menu.add_command(label="Reset shell", command=self._reset_shell)
        run_menu.add_separator()
        run_menu.add_command(label="Select interpreter\u2026",
                             command=lambda: self.interpreter.show_picker())

        # Debug menu
        debug_menu = tk.Menu(self.menubar, tearoff=0)
        self.menubar.add_cascade(label="Debug", menu=debug_menu)
        debug_menu.add_command(label="Start debugging", command=self._start_debug)
        self._add_key_command(debug_menu, "Stop debugging", self._stop_debug,
                              "stop_debug")
        debug_menu.add_separator()
        self._add_key_command(debug_menu, "Step into", self._debug_step,
                              "step_into")
        self._add_key_command(debug_menu, "Step over", self._debug_step_over,
                              "step_over")
        self._add_key_command(debug_menu, "Step out", self._debug_step_out,
                              "step_out")
        self._add_key_command(debug_menu, "Continue", self._debug_continue,
                              "debug_continue")
        self._add_key_command(debug_menu, "Pause", self._debug_pause,
                              "pause")
        debug_menu.add_separator()
        self._add_key_command(debug_menu, "Toggle breakpoint", self._toggle_breakpoint,
                              "toggle_breakpoint")
        debug_menu.add_command(label="Clear all breakpoints", command=self._clear_breakpoints)

        # Help menu
        help_menu = tk.Menu(self.menubar, tearoff=0)
        self.menubar.add_cascade(label="Help", menu=help_menu)
        self._add_key_command(help_menu, "Keyboard shortcuts\u2026", self._show_shortcuts,
                              "shortcuts")
        help_menu.add_command(label="About IdleNext\u2026", command=self._show_about)

    def _create_layout(self) -> None:
        """Create the main window layout."""
        # Main horizontal paned window (sidebar | main area | outline)
        self.main_paned = ttk.PanedWindow(self, orient="horizontal")

        # Left sidebar (file tree + debug panel)
        self.sidebar = ttk.Frame(self.main_paned, style="Sidebar.TFrame")
        self.main_paned.add(self.sidebar, weight=0)

        # Sidebar notebook for file tree and debug panel
        # (tab strip is hidden while Explorer is the only tab)
        style = ttk.Style(self.parent)
        style.layout("Single.TNotebook.Tab", [])
        style.configure("Single.TNotebook", tabmargins=0, padding=0)
        # No client element: clam's inset would push Explorer 2px off the edges
        style.layout("Single.TNotebook", [])
        self.sidebar_notebook = ttk.Notebook(self.sidebar, style="Single.TNotebook", width=240)
        self.sidebar_notebook.pack(fill="both", expand=True)

        # File tree tab
        self.filetree_frame = ttk.Frame(self.sidebar_notebook, style="Sidebar.TFrame")
        self.sidebar_notebook.add(self.filetree_frame, text="Explorer")
        self.filetree = FileTree(self.filetree_frame, on_file_select=self._on_file_select,
                                 on_open_folder=self._open_folder,
                                 on_new_file=self._new_file,
                                 on_open_recent=self._set_project)
        self.filetree.pack(fill="both", expand=True)
        self.explorer_ops = ExplorerOps(self)

        # Debug panel tab (shown when debugging)
        self.debug_panel = DebugPanel(self.sidebar_notebook)
        self.debug_panel.set_callbacks(
            on_step=self._debug_step,
            on_step_over=self._debug_step_over,
            on_step_out=self._debug_step_out,
            on_continue=self._debug_continue,
            on_stop=self._stop_debug,
            on_stack_select=self._debug_stack_select,
            on_pause=self._debug_pause,
            on_evaluate=self._debug_evaluate,
            on_breakpoint_menu=self._popup_breakpoint_menu,
        )

        # Center area - vertical paned window (editor | shell)
        self.center_paned = ttk.PanedWindow(self.main_paned, orient="vertical")
        self.main_paned.add(self.center_paned, weight=1)

        # Editor area with tabs
        self.editor_frame = ttk.Frame(self.center_paned, style="Editor.TFrame")
        self.center_paned.add(self.editor_frame, weight=3)

        self.tab_manager = TabManager(
            self.editor_frame,
            on_tab_changed=self._on_tab_changed,
            on_tab_close_request=self._on_tab_close_request,
            on_new_tab_request=self._new_file,
        )
        self.tab_manager.pack(fill="both", expand=True)
        self.welcome = WelcomeScreen(
            self.tab_manager,
            on_new=self._new_file,
            on_open=self._open_file,
            on_open_folder=self._open_folder,
            on_open_recent=self._open_file,
            recent_provider=self._existing_recent_files,
            key_text=self.keymap.display,
        )
        self.tab_manager.set_empty_widget(self.welcome)

        # Shell
        self.shell_frame = ttk.Frame(self.center_paned, style="Panel.TFrame")
        self.center_paned.add(self.shell_frame, weight=1)

        self.shell = PythonShell(self.shell_frame, settings=self.settings)
        self.shell.pack(fill="both", expand=True)
        self.shell.set_running_callback(self._on_shell_running_changed)

        # Right sidebar - Symbol browser (outline)
        self.outline_frame = ttk.Frame(self.main_paned, width=200, style="Sidebar.TFrame")
        self.main_paned.add(self.outline_frame, weight=0)

        self.symbol_browser = SymbolBrowser(
            self.outline_frame,
            on_symbol_select=self._on_symbol_select
        )
        self.symbol_browser.pack(fill="both", expand=True)

        # Status bar
        self.status_bar = StatusBar(self)
        self.status_bar.pack(fill="x", side="bottom")
        self.status_bar.set_callbacks(on_goto_line=self._show_goto,
                                      on_stop=self._stop_run)
        self.status_bar.set_indent(bool(self.settings.get("use_tabs", False)),
                                   self.settings.tab_width)
        # Packed last so the status bar keeps its space when the window is short
        self.main_paned.pack(fill="both", expand=True)

    def _add_key_command(self, menu: tk.Menu, label: str, command, key_id: str) -> None:
        """Add a menu command whose accelerator text is the key table's key for ``key_id``."""
        menu.add_command(label=label, command=command, accelerator=self.keymap.display(key_id))
        self._key_menu_entries.setdefault(key_id, []).append((menu, menu.index("end")))

    def _bind_app(self, seq: str, func, passthrough: bool = False) -> None:
        """Bind an app shortcut on the toplevel and on the editor/shell tag.

        Tk runs the widget class bindings (Text: Ctrl+O opens a line, Ctrl+H
        deletes, ...) before the toplevel's. The tag sits ahead of the class, so
        the shortcut fires there and stops the event, once.
        """
        self.parent.bind(seq, func)

        def on_tag(event):
            result = func(event)
            return result if passthrough else "break"

        self.parent.bind_class(APP_SHORTCUT_TAG, seq, on_tag)

    def _tag_shell_shortcuts(self) -> None:
        install_shortcut_tag(self.shell.text)

    def _key_handlers(self) -> Dict[str, Tuple[Callable, bool]]:
        """Key command id -> (handler taking the key event, whether the event passes through).

        The handlers look their method up when the key is pressed, so replacing
        a method (as tests do) takes effect without rebinding.
        """
        return {
            "new_file": (lambda e: self._new_file(), False),
            "open_file": (lambda e: self._open_file(), False),
            "save": (lambda e: self._save_file(), False),
            "save_as": (lambda e: self._save_file_as(), False),
            "close_tab": (lambda e: self._close_tab(), False),
            "quit": (lambda e: self._exit(), False),
            "next_tab": (lambda e: self._cycle_tab(1), False),
            "previous_tab": (lambda e: self._cycle_tab(-1), False),
            "select_all": (lambda e: self._on_select_all_key(e), True),
            "redo": (lambda e: self._on_redo_key(e), False),
            "toggle_comment": (lambda e: self._on_toggle_comment_key(e), False),
            "find": (lambda e: self._show_find(), False),
            "replace": (lambda e: self._show_replace(), False),
            "goto_line": (lambda e: self._show_goto(), False),
            "goto_symbol": (lambda e: self._show_symbol_search(), False),
            "regex_tester": (lambda e: self._show_regex_tester(), False),
            "find_in_files": (lambda e: self._show_search_in_files(), False),
            "command_palette": (lambda e: self._show_command_palette(), False),
            "zoom_in": (lambda e: self._zoom_in(), False),
            "zoom_out": (lambda e: self._zoom_out(), False),
            "zoom_reset": (lambda e: self._zoom_reset(), False),
            "goto_definition": (lambda e: self._goto_definition(), False),
            "find_references": (lambda e: self._find_references(), False),
            "zen_mode": (lambda e: self._toggle_zen_mode(), False),
            "step_into": (lambda e: self._debug_step(), False),
            "shortcuts": (lambda e: self._show_shortcuts(), False),
            "run": (lambda e: self._run_or_debug(), False),
            "debug_continue": (lambda e: self._debug_continue(), False),
            "stop_debug": (lambda e: self._stop_debug(), False),
            "toggle_breakpoint": (lambda e: self._toggle_breakpoint(), False),
            "step_over": (lambda e: self._debug_step_over(), False),
            "pause": (lambda e: self._debug_pause(), False),
            "step_out": (lambda e: self._debug_step_out(), False),
        }

    def _context_handler(self, by_context: Dict[str, Callable]) -> Callable:
        """One key shared by two commands (keymap's context rule): run the one that applies."""
        def handler(event):
            return by_context["debugging" if self.debugger.is_running else "idle"](event)
        return handler

    def _tk_accepts_sequence(self, seq: str) -> bool:
        """True if Tk accepts ``seq`` as an event pattern."""
        return tk_accepts(self.parent, seq)

    def _bind_keys(self) -> None:
        """Bind every key command in the key table (after unbinding what was bound before)."""
        for seq in self._bound_sequences:
            self.parent.bind(seq, "")
            self.parent.bind_class(APP_SHORTCUT_TAG, seq, "")
        self._bound_sequences = []
        handlers = self._key_handlers()
        owners: Dict[str, list] = {}
        for command in self.keymap.commands():
            if command.fixed:
                continue  # Tk's Text widget handles it
            for seq in self.keymap.sequences(command.id):
                owners.setdefault(seq, []).append(command)
        for seq, commands in owners.items():
            if len(commands) == 1:
                func, passthrough = handlers[commands[0].id]
            else:
                func, passthrough = self._context_handler(
                    {c.when: handlers[c.id][0] for c in commands}), False
            self._bind_app(seq, func, passthrough=passthrough)
            self._bound_sequences.append(seq)
        # A key nobody owns must not fall through to a bound key it extends
        # (Tk matches <F5> on Shift+F5 too).
        for seq in shadow_sequences(list(self._bound_sequences)):
            self._bind_app(seq, lambda e: "break", passthrough=True)
            self._bound_sequences.append(seq)
        self._bind_editor_keys()

    def _bind_editor_keys(self) -> None:
        """Hand the keys that live on the editor text widgets to every open editor and tab."""
        # Toggle comment and tab cycling both bind on the text widget and may
        # trade keys: take comment off first so neither saves the other's handler
        # as the one to give back.
        for editor in self._editors.values():
            editor.set_comment_keys([])
        self.tab_manager.set_cycle_keys(self.keymap.sequences("next_tab"),
                                        self.keymap.sequences("previous_tab"))
        comment = self.keymap.sequences("toggle_comment")
        for editor in self._editors.values():
            editor.set_comment_keys(comment)

    def _update_menu_accelerators(self) -> None:
        """Show the current key of each command next to its menu entries."""
        for key_id, entries in self._key_menu_entries.items():
            for menu, index in entries:
                menu.entryconfigure(index, accelerator=self.keymap.display(key_id))

    def _on_keys_changed(self) -> None:
        """The keymap changed (Preferences, reset): rebind, relabel the menus, refresh the hints."""
        try:
            if self.keymap.sanitize(self._tk_accepts_sequence):
                return  # it changed again and notified; that call applies the result
            self._bind_keys()
            self._update_menu_accelerators()
            self.welcome.refresh()
        except tk.TclError:
            logging.getLogger(__name__).warning("Could not apply the changed keys", exc_info=True)

    def _create_bindings(self) -> None:
        """Bind the key table, and the few keys that are not rebindable."""
        self._bind_keys()

        self._tag_shell_shortcuts()
        self._shell_focused = False
        self.parent.bind_all("<FocusIn>", self._track_shell_focus, add="+")

        # Leaving zen mode is not a rebindable command
        self.parent.bind("<Escape>", lambda e: self._exit_zen_mode_if_active())

    def _apply_theme(self) -> None:
        """Apply the current theme to all components."""
        theme = get_theme(self.settings.theme)

        # Chrome (ttk styles, menus, classic tk defaults) follows the theme
        design.apply_appearance(
            self.parent,
            theme.appearance,
            code_family=self.settings.font_family,
            code_size=self._editor_font_size(),
        )

        # Apply to all editors
        for editor in self._editors.values():
            editor.set_theme(theme)
            editor.apply_settings()

        # Apply to shell
        self.shell.set_theme(theme)

        self._apply_panel_sizes_if_changed()

    def _set_theme(self, theme_name: str) -> None:
        """Set and apply a new theme."""
        self.settings.theme = theme_name
        self._apply_theme()

    # Font zoom: per session, never saved. The Preferences font sizes are the base.

    def _editor_font_size(self) -> int:
        """The size the editor shows: the zoomed size, else the Preferences size."""
        if self._zoom_size is not None:
            return self._zoom_size
        return self.settings.font_size

    def _zoom_in(self) -> None:
        """Make the editor and shell fonts one point bigger, up to FONT_SIZE_MAX."""
        self._zoom_by(1)

    def _zoom_out(self) -> None:
        """Make the editor and shell fonts one point smaller, down to FONT_SIZE_MIN."""
        self._zoom_by(-1)

    def _zoom_reset(self) -> None:
        """Return the editor and shell fonts to their Preferences sizes."""
        self._set_zoom(None, None)

    def _zoom_by(self, step: int) -> None:
        """Each font moves from its own size and stops at its own limit."""
        editor, shell = (min(max(size + step, FONT_SIZE_MIN), FONT_SIZE_MAX)
                         for size in (self._editor_font_size(), self.shell.font_size()))
        self._set_zoom(editor, shell)

    def _set_zoom(self, editor_size: Optional[int], shell_size: Optional[int]) -> None:
        """Show these sizes; None shows the Preferences size."""
        if (editor_size, shell_size) == (self._zoom_size, self._shell_zoom_size):
            return
        self._zoom_size, self._shell_zoom_size = editor_size, shell_size
        self.shell.set_zoom_size(shell_size)
        self._apply_theme()

    def _on_window_destroy(self, event) -> None:
        if event.widget is self:
            self._unsubscribe_keys()
            self._stop_polling()

    def _stop_polling(self) -> None:
        """Cancel every pending after() callback owned by the main window."""
        self.editor_help.shutdown()
        self.navigation.shutdown()
        split_id = getattr(self, "_split_after_id", None)
        if split_id is not None:
            try:
                self.after_cancel(split_id)
            except tk.TclError:
                pass
            self._split_after_id = None
        if self._debug_poll_id is not None:
            try:
                self.after_cancel(self._debug_poll_id)
            except tk.TclError:
                pass
            self._debug_poll_id = None
        for tab_id in list(self._modified_timers):
            self._cancel_modified_timer(tab_id)
        self._recovery.abandon()

    def _poll_debug_events(self) -> None:
        """Drain debugger events (queued from any thread) on the Tk thread."""
        self._debug_poll_id = None
        deadline = time.monotonic() + _DEBUG_POLL_BUDGET  # keep the window responsive
        more = False
        while True:
            try:
                event = self._debug_queue.get_nowait()
            except queue.Empty:
                break
            self._handle_debug_event(event)
            if time.monotonic() >= deadline:
                more = self._debug_queue.qsize() > 0
                break
        try:
            self._debug_poll_id = self.after(1 if more else 50, self._poll_debug_events)
        except tk.TclError:
            self._debug_poll_id = None

    def _report_callback_exception(self, exc_type, exc_value, exc_tb) -> None:
        """Log an exception from a Tk callback and tell the user."""
        logging.getLogger(__name__).error(
            "Unhandled exception in Tk callback",
            exc_info=(exc_type, exc_value, exc_tb))
        if self._in_callback_error:
            return
        self._in_callback_error = True
        try:
            log = log_path()
            where = (f"Details were written to the log:\n{log}" if log
                     else "There is no log file (it could not be opened), so no details were saved.")
            messagebox.showerror(
                "Unexpected Error",
                f"{exc_type.__name__}: {exc_value}\n\n"
                f"The operation did not complete. {where}")
        except tk.TclError:
            pass
        finally:
            self._in_callback_error = False

    # File operations

    def _on_jedi_missing(self, _event=None) -> None:
        """Say once why completion offers so little."""
        if not self._told_jedi_missing:
            self._told_jedi_missing = True
            self.status_bar.set_message(
                "Jedi cannot be imported, so completion is limited. "
                "Install it with: pip install jedi", 12000, kind="error")

    def _new_file(self) -> None:
        """Create a new untitled file."""
        editor = CodeEditor(self.tab_manager, settings=self.settings)
        editor.show_minimap(self._minimap_var.get())
        editor.set_comment_keys(self.keymap.sequences("toggle_comment"))
        tab_id = self.tab_manager.add_tab(editor)
        self._editors[tab_id] = editor

        # Set project path for code completion
        if self._project_path:
            editor._completer.set_project_path(self._project_path)

        # Set up callbacks
        editor.set_modified_callback(lambda mod: self._on_editor_modified(tab_id, mod))
        editor.set_cursor_callback(self._on_cursor_move)
        editor.set_breakpoint_callback(lambda line: self._on_breakpoint_toggle(tab_id, line))
        editor.set_breakpoint_menu_callback(
            lambda line, x, y: self._on_breakpoint_menu(tab_id, line, x, y))
        editor.set_lines_changed_callback(
            lambda start, delta, e=editor: self._on_lines_changed(e, start, delta))
        editor.set_plain_mode_callback(lambda e=editor: self._on_plain_mode_changed(e))
        self.editor_help.attach(editor)

        editor.focus()

    def _open_file(self, filepath: Optional[str] = None, quiet: bool = False) -> None:
        """Open a file. ``quiet`` (automatic restores) logs warnings instead of showing dialogs."""
        if filepath is None:
            filepath = filedialog.askopenfilename(
                filetypes=[
                    ("Python files", "*.py *.pyw *.pyi"),
                    ("All files", "*.*")
                ]
            )

        if not filepath:
            return

        # Check if already open
        existing = self._find_tab_for_path(filepath)
        if existing:
            self.tab_manager.select_tab(existing)
            return

        try:
            loaded = read_text_file(filepath)
        except OSError as e:
            messagebox.showerror("Error", f"Could not open file:\n{e}")
            return
        if loaded.warning and not quiet:
            messagebox.showwarning("Encoding", loaded.warning)
        elif loaded.warning:
            logging.getLogger(__name__).warning("%s", loaded.warning.replace("\n", " "))
            self.status_bar.set_message(loaded.warning.split("\n")[0], 6000)
        if loaded.mixed_newlines:
            self._announce_mixed_newlines(filepath, loaded.newline)

        # Create editor
        editor = CodeEditor(self.tab_manager, settings=self.settings)
        editor.show_minimap(self._minimap_var.get())
        editor.filepath = filepath
        editor.file_encoding = loaded.encoding
        editor.file_newline = loaded.newline
        editor.coding_cookie = loaded.cookie
        self._guard.adopt(editor, loaded.stamp)
        editor.set_text(loaded.text)
        self._announce_plain_mode(editor)

        editor.set_comment_keys(self.keymap.sequences("toggle_comment"))
        tab_id = self.tab_manager.add_tab(editor, filepath=filepath)
        self._editors[tab_id] = editor

        # Set project path for code completion (auto-detect from file if not set)
        if self._project_path:
            editor._completer.set_project_path(self._project_path)

        # Set up callbacks
        editor.set_modified_callback(lambda mod: self._on_editor_modified(tab_id, mod))
        editor.set_cursor_callback(self._on_cursor_move)
        editor.set_breakpoint_callback(lambda line: self._on_breakpoint_toggle(tab_id, line))
        editor.set_breakpoint_menu_callback(
            lambda line, x, y: self._on_breakpoint_menu(tab_id, line, x, y))
        editor.set_lines_changed_callback(
            lambda start, delta, e=editor: self._on_lines_changed(e, start, delta))
        editor.set_plain_mode_callback(lambda e=editor: self._on_plain_mode_changed(e))
        self.editor_help.attach(editor)

        # Update breakpoints display
        self._sync_editor_breakpoints(editor)

        # Add to recent files (an automatic restore must not reorder them)
        if not quiet:
            self._record_recent(filepath)

        # Update symbol browser
        self._update_symbol_browser()

        editor.focus()

    def _on_plain_mode_changed(self, editor) -> None:
        """An edit made a buffer large (or small again): say so and redo the outline."""
        self._announce_plain_mode(editor)
        if editor is self._get_current_editor():
            self._update_symbol_browser()

    def _announce_plain_mode(self, editor) -> None:
        if editor.plain_reason:
            self.status_bar.set_message(editor.plain_reason, 12000, kind="info")

    def _announce_mixed_newlines(self, filepath: str, newline: str) -> None:
        style = "CRLF" if newline == "\r\n" else "LF"
        self.status_bar.set_message(
            f"{os.path.basename(filepath)} has mixed line endings; saving will make them all {style}",
            8000)

    def _open_folder(self) -> None:
        """Open a folder as project."""
        folder = filedialog.askdirectory()
        if folder:
            self._set_project(folder)

    def _set_project(self, folder: str) -> None:
        """Switch project. A failure is logged and shown; the session then stays unsaved.

        Until the new project's session is restored, the open tabs belong to
        no saved session, so nothing may write them into the new project.
        """
        try:
            self._switch_project(folder)
        except Exception:
            logging.getLogger(__name__).exception("Could not open project %s", folder)
            self.status_bar.set_message(
                f"Could not open project {folder}; its session was not restored", 8000, "error")

    def _switch_project(self, folder: str) -> None:
        # Leave the current project's tabs and breakpoints behind, saved
        self._session.save()
        self._session.ready = False
        self._session.close_clean_file_tabs()
        self.project = Project(folder)
        self.filetree.set_root(folder, expanded=self.explorer_ops.saved_expanded())
        self.settings.set("last_project", folder)
        self._project_path = folder
        self._remember_project(folder)
        # Update all editor completers with the project path
        for editor in self._editors.values():
            editor._completer.set_project_path(folder)
        self.interpreter.refresh()
        self._session.restore()

    def _remember_project(self, folder: str) -> None:
        """Record ``folder`` as most recent and offer the others in the empty state."""
        recent = [f for f in self.settings.get("recent_projects") or [] if f != folder]
        recent.insert(0, folder)
        self.settings.set("recent_projects", recent[:8])
        self._offer_recent_projects()

    def _offer_recent_projects(self) -> None:
        """Feed existing, non-current recent folders (and last_project) to the explorer."""
        current = os.path.realpath(self._project_path) if getattr(self, "_project_path", None) else None
        candidates = list(self.settings.get("recent_projects") or [])
        last = self.settings.get("last_project")
        if last:
            candidates.append(last)
        seen, folders = set(), []
        for f in candidates:
            if not f or not os.path.isdir(f):
                continue
            real = os.path.realpath(f)
            if real == current or real in seen:
                continue
            seen.add(real)
            folders.append(f)
        self.filetree.set_recent_folders(folders)

    def _restore_last_project(self) -> None:
        """Reopen the last project folder if it still exists."""
        folder = self.settings.get("last_project")
        if not folder or not os.path.isdir(folder):
            self._offer_recent_projects()
            self._session.restore()
            return
        self._set_project(folder)  # marks the session ready only once it was restored

    def _save_file(self) -> bool:
        """Save the current file. Returns True if saved."""
        tab_id = self.tab_manager.get_current_tab_id()
        if not tab_id:
            return False

        editor = self._editors.get(tab_id)
        if not editor:
            return False

        filepath = editor.filepath
        if not filepath:
            return self._save_file_as()

        return self._do_save(tab_id, filepath)

    def _save_file_as(self) -> bool:
        """Save file with new name. Returns True if saved."""
        tab_id = self.tab_manager.get_current_tab_id()
        if not tab_id:
            return False

        editor = self._editors.get(tab_id)
        if not editor:
            return False

        filepath = filedialog.asksaveasfilename(
            defaultextension=".py",
            filetypes=[
                ("Python files", "*.py"),
                ("All files", "*.*")
            ]
        )

        if not filepath:
            return False

        # Refuse to overwrite a file that is open (possibly unsaved) elsewhere
        for other in self.tab_manager.get_all_tab_ids():
            other_path = self.tab_manager.get_tab_filepath(other)
            if (other != tab_id and other_path
                    and os.path.realpath(other_path) == os.path.realpath(filepath)):
                messagebox.showerror(
                    "Save As",
                    f"{filepath} is already open in another tab.\n"
                    "Close that tab first or choose a different name.")
                return False

        return self._do_save(tab_id, filepath)

    def _do_save(self, tab_id: str, filepath: str, interactive: bool = True) -> bool:
        """Perform the save operation."""
        editor = self._editors.get(tab_id)
        if not editor:
            return False

        owner = self._find_tab_for_path(filepath)
        if owner is not None and owner != tab_id:
            messagebox.showerror(
                "Save",
                f"{filepath} is already open in another tab.\n"
                "Close that tab first or choose a different name.")
            return False

        if not self._guard.confirm_save(tab_id, editor, filepath, interactive):
            return False

        try:
            if not write_editor_text(editor, filepath, interactive):
                return False

            old_path = editor.filepath
            editor.filepath = filepath
            self._guard.adopt(editor, stamp_path(filepath))
            editor.modified = False
            if old_path and old_path != filepath:
                self._rekey_breakpoints(old_path, filepath)
            self.tab_manager.set_tab_filepath(tab_id, filepath)
            self.tab_manager.set_modified(tab_id, False)
            if editor is self._get_current_editor():
                self._refresh_file_info(editor)

            self._record_recent(filepath)

            self._recovery.forget(tab_id)
            self.status_bar.set_message(f"Saved {filepath}", 3000)
            return True

        except Exception as e:
            if not interactive:
                logging.getLogger(__name__).error("Auto-save of %s failed: %s", filepath, e)
                return False
            messagebox.showerror("Error", f"Could not save file:\n{e}")
            return False

    def _record_recent(self, filepath: str) -> None:
        """Recent-files bookkeeping must never fail an open or a completed save."""
        try:
            self.settings.add_recent_file(filepath)
            self._update_recent_menu()
        except Exception:
            logging.getLogger(__name__).exception(
                "Could not record %s in recent files", filepath)

    def _rekey_breakpoints(self, old_path: str, new_path: str) -> None:
        """Move a file's breakpoints to its new path (Save As)."""
        old = list(self.breakpoint_manager.get_for_file(old_path).values())
        if not old:
            return
        self.breakpoint_manager.clear(old_path)
        for bp in old:
            moved = self.breakpoint_manager.add(new_path, bp.line, bp.condition)
            moved.enabled = bp.enabled

    def _save_all(self) -> bool:
        """Save all modified files. Returns True if every one was saved.

        Untitled tabs are skipped (they need a name) and count as unsaved.
        """
        ok = True
        for tab_id in self.tab_manager.get_modified_tabs():
            editor = self._editors.get(tab_id)
            if editor and editor.filepath:
                ok = self._do_save(tab_id, editor.filepath) and ok
            else:
                ok = False
        if not ok:
            self.status_bar.set_message("Some files were not saved", 5000)
        return ok

    def _close_tab(self) -> None:
        """Close the current tab."""
        tab_id = self.tab_manager.get_current_tab_id()
        if tab_id:
            self.tab_manager.remove_tab(tab_id)

    def _cycle_tab(self, step: int) -> str:
        self.tab_manager.select_next(step)
        return "break"

    def _on_redo_key(self, event) -> str:
        """Ctrl+Y / Ctrl+Shift+Z: redo in the editor; never Tk's paste or the shell."""
        focus = self.parent.focus_get()
        if focus is not None and str(focus).startswith(str(self.tab_manager)):
            self._redo()
        return "break"

    def _on_toggle_comment_key(self, event) -> str:
        focus = self.parent.focus_get()
        if focus is not None and str(focus).startswith(str(self.tab_manager)):
            self._toggle_comment()
        return "break"

    def _on_select_all_key(self, event) -> Optional[str]:
        """Ctrl+A selects the editor text (Tk's X11 default is line-start)."""
        focus = self.parent.focus_get()
        if focus is not None and str(focus).startswith(str(self.tab_manager)):
            self._select_all()
            return "break"
        return None

    def _existing_recent_files(self) -> List[str]:
        return [p for p in self.settings.get_recent_files() if os.path.exists(p)]

    def _on_tab_close_request(self, tab_id: str, filepath: Optional[str]) -> bool:
        """Handle tab close request. Returns True if OK to close."""
        if not self._confirm_close(tab_id, filepath):
            return False
        self._recovery.forget(tab_id)
        self._cancel_modified_timer(tab_id)
        self._editors.pop(tab_id, None)
        return True

    def _confirm_close(self, tab_id: str, filepath: Optional[str]) -> bool:
        """Offer to save a modified tab. True if the tab may be discarded.

        Has no side effects on the tab/editor bookkeeping, so a later Cancel
        (e.g. while quitting) leaves already-confirmed tabs fully usable.
        """
        if not self.tab_manager.is_modified(tab_id):
            return True

        filename = os.path.basename(filepath) if filepath else "Untitled"
        result = messagebox.askyesnocancel(
            "Save Changes?",
            f"Do you want to save changes to {filename}?"
        )

        if result is None:  # Cancel
            return False
        elif result:  # Yes
            if filepath:
                if not self._do_save(tab_id, filepath):
                    return False
            else:
                old_tab = self.tab_manager.get_current_tab_id()
                self.tab_manager.select_tab(tab_id)
                if not self._save_file_as():
                    if old_tab:
                        self.tab_manager.select_tab(old_tab)
                    return False

        return True

    def _exit(self) -> None:
        """Exit the application."""
        active_tab = self.tab_manager.get_current_tab_id()
        # Check for unsaved changes; any Cancel/failed save aborts the quit
        for tab_id in self.tab_manager.get_modified_tabs():
            filepath = self.tab_manager.get_tab_filepath(tab_id)
            self.tab_manager.select_tab(tab_id)
            if not self._confirm_close(tab_id, filepath):
                return  # User cancelled

        # Save project state
        self._session.save(active_tab)
        if self.project:
            try:
                self.project.save_metadata()
            except OSError as e:
                logging.getLogger(__name__).error("Could not save project metadata: %s", e)

        self._recovery.shutdown()
        self._stop_polling()

        # Stop child processes and the debuggee before the window goes away
        self.shell.shutdown()
        if self.debugger.is_running:
            self.debugger.stop()

        self.parent.destroy()

    def _update_recent_menu(self) -> None:
        """Update the recent files menu."""
        self.recent_menu.delete(0, tk.END)
        paths = self._existing_recent_files()
        for filepath in paths:
            self.recent_menu.add_command(
                label=filepath,
                command=lambda p=filepath: self._open_file(p)
            )
        if paths:
            self.recent_menu.add_separator()
        self.recent_menu.add_command(label="Clear menu", command=self._clear_recent,
                                     state="normal" if paths else "disabled")

    def _clear_recent(self) -> None:
        self.settings.set("recent_files", [])
        self._update_recent_menu()

    # Edit operations

    def _track_shell_focus(self, event) -> None:
        """Remember whether the shell text was the last real focus target.

        Menus take focus while open, so focus_get() alone cannot tell where an
        Edit menu command should act.
        """
        if not isinstance(event.widget, tk.Menu):
            self._shell_focused = event.widget is self.shell.text

    def _shell_has_edit_focus(self) -> bool:
        try:
            focus = self.parent.focus_get()
        except KeyError:  # a popdown menu is not a registered widget
            focus = None
        if focus is not None and not isinstance(focus, tk.Menu):
            return focus is self.shell.text
        return self._shell_focused

    def _undo(self) -> None:
        if self._shell_has_edit_focus():
            return  # the shell has no undo
        editor = self._get_current_editor()
        if editor:
            editor.undo()

    def _redo(self) -> None:
        if self._shell_has_edit_focus():
            return  # the shell has no redo
        editor = self._get_current_editor()
        if editor:
            editor.redo()

    def _cut(self) -> None:
        if self._shell_has_edit_focus():
            self.shell.cut()
            return
        editor = self._get_current_editor()
        if editor:
            editor.cut()

    def _copy(self) -> None:
        if self._shell_has_edit_focus():
            self.shell.copy()
            return
        editor = self._get_current_editor()
        if editor:
            editor.copy()

    def _paste(self) -> None:
        if self._shell_has_edit_focus():
            self.shell.paste()
            return
        editor = self._get_current_editor()
        if editor:
            editor.paste()

    def _select_all(self) -> None:
        if self._shell_has_edit_focus():
            self.shell.select_all()
            return
        editor = self._get_current_editor()
        if editor:
            editor.select_all()

    def _indent(self) -> None:
        editor = self._get_current_editor()
        if editor:
            editor._indent_selection()

    def _dedent(self) -> None:
        editor = self._get_current_editor()
        if editor:
            editor.dedent_selection()

    def _toggle_comment(self) -> None:
        editor = self._get_current_editor()
        if editor:
            editor.toggle_comment()

    def _strip_trailing_whitespace(self) -> None:
        editor = self._get_current_editor()
        if editor:
            editor.strip_trailing_whitespace()

    def _tabify_region(self) -> None:
        editor = self._get_current_editor()
        if editor:
            editor.tabify_region()

    def _untabify_region(self) -> None:
        editor = self._get_current_editor()
        if editor:
            editor.untabify_region()

    def _comment_region(self) -> None:
        editor = self._get_current_editor()
        if editor:
            editor.comment_region()

    def _uncomment_region(self) -> None:
        editor = self._get_current_editor()
        if editor:
            editor.uncomment_region()

    def _format_paragraph(self) -> None:
        editor = self._get_current_editor()
        if editor:
            editor.format_paragraph()

    def _toggle_tabs(self) -> None:
        self.settings.set("use_tabs", not self.settings.get("use_tabs", False))
        self._show_indent_setting()

    def _change_indent_width(self) -> None:
        width = simpledialog.askinteger(
            "Indent width", "New indent width (2-16)", parent=self,
            initialvalue=self.settings.tab_width, minvalue=2, maxvalue=16)
        if width is None:
            return
        self.settings.set("tab_width", width)
        for editor in self._editors.values():
            editor.apply_tab_stops()
        self._show_indent_setting()

    def _show_indent_setting(self) -> None:
        self.status_bar.set_indent(bool(self.settings.get("use_tabs", False)), self.settings.tab_width)

    def _show_find(self) -> None:
        """Show find dialog."""
        editor = self._get_current_editor()
        if not editor:
            return

        if self._find_dialog and self._find_dialog.winfo_exists():
            self._find_dialog.lift()
            return

        self._find_dialog = FindReplaceDialog(
            self.parent,
            on_find=self._do_find,
            on_replace=self._do_replace,
            on_replace_all=self._do_replace_all,
            on_count=self._count_matches,
        )
        self._find_dialog.bind("<Destroy>", self._on_find_dialog_destroy, add="+")

        # Pre-fill with selection if any
        sel = editor.get_selection()
        if sel:
            text = editor.text.get(sel[0], sel[1])
            if '\n' not in text:
                self._find_dialog.set_find_text(text)

    def _count_matches(self, pattern: str, case_sensitive: bool, regex: bool) -> Tuple[int, int]:
        """Highlight all matches in the current editor; returns (current, total)."""
        editor = self._get_current_editor()
        if self._find_highlighted is not None and self._find_highlighted is not editor:
            self._clear_find_highlights()
        if not editor:
            return 0, 0
        self._find_highlighted = editor
        self._find_query = (pattern, case_sensitive, regex)
        try:
            return editor.highlight_matches(pattern, case_sensitive, regex)
        except re.error:
            self._find_query = None
            raise

    def _refresh_find_highlights(self) -> None:
        if self._find_query and self._find_dialog and self._find_dialog.winfo_exists():
            try:
                self._count_matches(*self._find_query)
            except re.error:
                pass

    def _clear_find_highlights(self) -> None:
        editor, self._find_highlighted = self._find_highlighted, None
        self._find_query = None
        if editor is not None:
            try:
                editor.clear_find_highlights()
            except tk.TclError:
                pass  # editor already destroyed with its tab

    def _on_find_dialog_destroy(self, event) -> None:
        if event.widget is self._find_dialog:
            self._clear_find_highlights()

    def _show_replace(self) -> None:
        """Show find/replace dialog."""
        self._show_find()

    def _do_find(self, pattern: str, case_sensitive: bool, regex: bool) -> Optional[str]:
        """Perform find operation."""
        editor = self._get_current_editor()
        if not editor:
            return None

        # Continue after the current selection, or from the cursor if none
        sel = editor.text.tag_ranges("sel")
        start = str(sel[1]) if sel else editor.text.index("insert")
        match = editor.find_match(pattern, case_sensitive, regex, start)
        if not match and start != "1.0":
            match = editor.find_match(pattern, case_sensitive, regex, "1.0")
            if match:
                self.status_bar.set_message("Search wrapped", 3000)

        if match:
            pos, end = match
            # Select the found text
            editor.text.tag_remove("sel", "1.0", "end")
            editor.text.tag_add("sel", pos, end)
            editor.text.mark_set("insert", end)
            editor.text.see(pos)
            return pos

        return None

    def _do_replace(self, old: str, new: str, case_sensitive: bool,
                    regex: bool = False) -> int:
        """Replace next occurrence."""
        editor = self._get_current_editor()
        if not editor:
            return 0
        count = editor.replace_next(old, new, case_sensitive, regex)
        self._refresh_find_highlights()
        return count

    def _do_replace_all(self, old: str, new: str, case_sensitive: bool,
                        regex: bool = False) -> int:
        """Replace all occurrences."""
        editor = self._get_current_editor()
        if not editor:
            return 0
        count = editor.replace_text(old, new, all_occurrences=True,
                                    case_sensitive=case_sensitive, regex=regex)
        self._refresh_find_highlights()
        return count

    def _show_goto(self) -> None:
        """Show go to line dialog."""
        editor = self._get_current_editor()
        if not editor:
            return

        current_line, _ = editor.get_cursor_position()
        max_line = int(editor.text.index("end-1c").split('.')[0])

        GotoLineDialog(
            self.parent,
            current_line=current_line,
            max_line=max_line,
            on_goto=editor.goto_line
        )

    def _show_symbol_search(self) -> None:
        """Show symbol search dialog."""
        editor = self._get_current_editor()
        if not editor:
            return

        source = editor.get_text()
        symbols = self._symbol_extractor.extract(source)

        def on_select(symbol):
            editor.goto_line(symbol.line)
            editor.focus()

        SymbolSearchDialog(self.parent, symbols, on_select=on_select)

    def _goto_definition(self) -> None:
        """Go to definition of symbol under cursor (runs in the background)."""
        self.navigation.go_to_definition()

    def _find_references(self) -> None:
        """List all references to the symbol under the cursor (runs in the background)."""
        self.navigation.find_references()

    # Tools

    def _show_regex_tester(self) -> None:
        """Show regex tester dialog."""
        if self._regex_dialog and self._regex_dialog.winfo_exists():
            self._regex_dialog.lift()
            return

        theme = get_theme(self.settings.theme)
        self._regex_dialog = RegexTesterDialog(self.parent, theme=theme)

        # Pre-fill with selection if any
        editor = self._get_current_editor()
        if editor:
            sel = editor.get_selection()
            if sel:
                text = editor.text.get(sel[0], sel[1])
                self._regex_dialog.set_pattern(text)

    # View operations

    def _toggle_sidebar(self) -> None:
        """Toggle sidebar visibility."""
        if self._sidebar_var.get():
            self.main_paned.insert(0, self.sidebar, weight=0)
            self._apply_stale_panel_sizes()
        else:
            self.main_paned.forget(self.sidebar)

    def _toggle_outline(self) -> None:
        """Toggle outline panel visibility."""
        if self._outline_var.get():
            self.main_paned.add(self.outline_frame, weight=0)
        else:
            self.main_paned.forget(self.outline_frame)

    def _toggle_shell(self) -> None:
        """Toggle shell visibility."""
        if self._shell_var.get():
            self.center_paned.add(self.shell_frame, weight=1)
            self._apply_stale_panel_sizes()
        else:
            self.center_paned.forget(self.shell_frame)

    def _apply_stale_panel_sizes(self) -> None:
        """Give a re-shown panel the size saved while it was hidden."""
        if not (self._sidebar_size_stale or self._shell_size_stale):
            return
        self._sidebar_size_stale = self._shell_size_stale = False
        self.update_idletasks()
        self._apply_panel_sizes()

    def _toggle_debug(self) -> None:
        """Toggle debug panel visibility."""
        if self._debug_var.get():
            self.sidebar_notebook.configure(style="TNotebook")
            self.sidebar_notebook.add(self.debug_panel, text="Debug")
            self.sidebar_notebook.select(self.debug_panel)
        else:
            try:
                self.sidebar_notebook.forget(self.debug_panel)
            except tk.TclError:
                pass
            self.sidebar_notebook.configure(style="Single.TNotebook")

    def _show_preferences(self) -> None:
        """Show preferences dialog."""
        before = self.settings.font_size
        shell_before = self.settings.get("shell_font_size")
        PreferencesDialog(self.parent, self.settings,
                          on_apply=lambda: self._on_preferences_applied(before, shell_before))

    def _on_preferences_applied(self, font_size_before: int, shell_size_before: int) -> None:
        """A changed Preferences font size becomes the zoom base, so its zoom is dropped."""
        if self.settings.font_size != font_size_before:
            self._zoom_size = None
        if self.settings.get("shell_font_size") != shell_size_before:
            self._shell_zoom_size = None
            self.shell.set_zoom_size(None)
        self._apply_theme()

    def _show_about(self) -> None:
        """Show about dialog."""
        AboutDialog(self.parent)

    def _show_shortcuts(self) -> None:
        """Show every keyboard shortcut in the key table."""
        KeyboardShortcutsDialog(self.parent, shortcut_rows(self.keymap))

    # Symbol browser

    def _update_symbol_browser(self) -> None:
        """Update the symbol browser with current editor content."""
        editor = self._get_current_editor()
        if editor and editor.plain_reason:
            self.symbol_browser.clear("The outline is off for large files")
        elif editor:
            source = editor.get_text()
            self.symbol_browser.update_symbols(source)

    def _on_symbol_select(self, line: int, column: int) -> None:
        """Handle symbol selection from outline."""
        editor = self._get_current_editor()
        if editor:
            editor.set_cursor_position(line, column)
            editor.focus()

    # Run operations

    def _run_file(self, ask_args: bool = False) -> None:
        """Run the current file in the shell, asking for arguments if wanted."""
        editor = self._get_current_editor()
        if not editor:
            return

        # Save first if modified
        if editor.modified:
            if not self._save_file():
                return

        if editor.filepath:
            args: List[str] = []
            if ask_args:
                asked = ask_run_arguments(self.parent, editor.filepath, self._run_arguments)
                if asked is None:
                    return
                args = asked
            self.shell.run_file(editor.filepath, args)
            self.shell.focus()
        else:
            self.status_bar.set_message("Save the file before running it", 3000)

    def _run_selection(self) -> None:
        """Run selected code in the shell."""
        editor = self._get_current_editor()
        if not editor:
            return

        sel = editor.get_selection()
        if sel:
            code = editor.text.get(sel[0], sel[1])
            self.shell.run_selection(code)
            self.shell.focus()

    def _run_or_debug(self) -> None:
        """The Run key: start debugging when the debug panel is shown, else run the file."""
        if self._debug_var.get() and not self.debugger.is_running:
            self._start_debug()
        else:
            self._run_file()

    def _on_shell_running_changed(self, running: bool, label: str) -> None:
        """Mirror the shell's running state in the status bar."""
        self.status_bar.set_running(label if running else None)

    def _stop_run(self) -> None:
        """Kill the running Run File / Run Selection process."""
        self.shell.stop()

    def _clear_shell(self) -> None:
        """Clear the shell."""
        self.shell.clear()

    def _reset_shell(self) -> None:
        """Reset the shell interpreter."""
        self.shell.reset()

    # Debug operations

    def _start_debug(self, stop_on_entry: bool = False) -> None:
        """Start debugging the current file (optionally paused on entry)."""
        editor = self._get_current_editor()
        if not editor:
            return

        if self.debugger.is_running:
            messagebox.showinfo("Debug", "A debugging session is already running.\n"
                                "Stop it first (Shift+F5).")
            return

        # Save first
        if editor.modified:
            if not self._save_file():
                return

        if not editor.filepath:
            messagebox.showwarning("Debug", "Please save the file first.")
            return

        self._settle_stopped_session()

        # Show debug panel
        self._debug_var.set(True)
        self._toggle_debug()

        # Start debugger
        self.debug_panel.on_debug_start()
        self.status_bar.set_debug_state("Debugging \u2014 running")
        self.shell.write_system(f"Debugging {os.path.basename(editor.filepath)}\u2026\n")
        self.shell.set_stdin_target(self.debugger.send_input, self.debugger.close_input)
        try:
            self.debugger.start_file(editor.filepath, stop_on_entry=stop_on_entry)
        except ip.InterpreterMissing as e:
            self._clear_debug_display()
            self.debug_panel.on_debug_event(DebugEvent(type='stopped'))
            self.interpreter.offer_choice_after_missing(e)
        except Exception as e:
            logging.getLogger(__name__).exception("Could not start debugger")
            messagebox.showerror("Debug", f"Could not start debugging:\n{e}")
            self._clear_debug_display()
            self.debug_panel.on_debug_event(DebugEvent(type='stopped'))

    def _settle_stopped_session(self) -> None:
        """Handle the last events of a session that was just stopped.

        They reset the panel and the shell, so they must not arrive after the
        next session has started.
        """
        self.debugger.wait_finished(1.0)
        while True:
            try:
                event = self._debug_queue.get_nowait()
            except queue.Empty:
                return
            self._handle_debug_event(event)

    def _stop_debug(self) -> None:
        """Stop debugging."""
        self.debugger.stop()
        self._debug_queue.drop_output()  # output not shown yet is not wanted any more
        self._clear_debug_display()

    def _debug_step(self) -> None:
        """Step into; with no session, start debugging paused on entry."""
        if self.debugger.is_running:
            self.debugger.step()
        else:
            self._start_debug(stop_on_entry=True)

    def _debug_step_over(self) -> None:
        """Step over."""
        if self.debugger.is_running:
            self.debugger.step_over()

    def _debug_step_out(self) -> None:
        """Step out."""
        if self.debugger.is_running:
            self.debugger.step_out()

    def _debug_continue(self) -> None:
        """Continue execution."""
        if self.debugger.is_running:
            self.debugger.continue_execution()

    def _debug_pause(self) -> None:
        """Ask the running program to stop at its next Python line."""
        if self.debugger.is_running:
            self.debugger.pause()
            if self.debugger.pause_pending:
                self.debug_panel.set_pause_pending()
                self.status_bar.set_debug_state("Debugging \u2014 pause requested")

    def _toggle_breakpoint(self) -> None:
        """Toggle breakpoint at current line."""
        editor = self._get_current_editor()
        if not editor:
            return
        if not editor.filepath:
            self._warn_unsaved_breakpoint()
            return

        line, _ = editor.get_cursor_position()
        self.breakpoint_manager.toggle(editor.filepath, line)

    def _warn_unsaved_breakpoint(self) -> None:
        self.status_bar.set_message(
            "Save the file before setting breakpoints", 4000)

    def _clear_breakpoints(self) -> None:
        """Clear all breakpoints."""
        self.breakpoint_manager.clear()

    def _on_breakpoint_toggle(self, tab_id: str, line: int) -> None:
        """Handle breakpoint toggle from editor margin."""
        editor = self._editors.get(tab_id)
        if editor and editor.filepath:
            self.breakpoint_manager.toggle(editor.filepath, line)
        elif editor:
            self._warn_unsaved_breakpoint()

    def _on_lines_changed(self, editor: CodeEditor, start: int, delta: int) -> None:
        """Keep breakpoints attached to their code when lines are added/removed.

        shift_lines notifies _on_breakpoints_changed, which re-syncs the
        markers of every open editor.
        """
        if editor.filepath:
            self.breakpoint_manager.shift_lines(editor.filepath, start, delta)

    def _on_breakpoints_changed(self) -> None:
        """Update UI when breakpoints change."""
        # Update all editors
        for editor in self._editors.values():
            self._sync_editor_breakpoints(editor)

        # Update debug panel
        bp_dict = {}
        details = {}
        for filepath, bps in self.breakpoint_manager.get_all().items():
            bp_dict[filepath] = list(bps.keys())
            for line, bp in bps.items():
                details[(filepath, line)] = (bp.condition, bp.enabled)
        self.debug_panel.update_breakpoints(bp_dict, details)

    def _sync_editor_breakpoints(self, editor: CodeEditor) -> None:
        """Show one file's breakpoints in its gutter (plain, conditional, disabled)."""
        if not editor.filepath:
            return
        bps = self.breakpoint_manager.get_for_file(editor.filepath)
        editor.set_breakpoints(set(bps),
                               {n for n, bp in bps.items() if bp.condition},
                               {n for n, bp in bps.items() if not bp.enabled})

    def _breakpoint_menu(self, filepath: str, line: int) -> tk.Menu:
        """The breakpoint context menu, filled for filepath:line."""
        if getattr(self, "_bp_menu", None) is None:
            self._bp_menu = tk.Menu(self.parent, tearoff=0)
        populate_breakpoint_menu(self._bp_menu, self.breakpoint_manager, filepath, line,
                                 self._ask_breakpoint_condition)
        return self._bp_menu

    def _ask_breakpoint_condition(self, filepath: str, line: int, current, on_ok) -> None:
        self._condition_dialog = BreakpointConditionDialog(
            self.parent, location(filepath, line), current, on_ok)

    def _popup_breakpoint_menu(self, filepath: str, line: int, x: int, y: int) -> None:
        menu = self._breakpoint_menu(filepath, line)
        try:
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()

    def _on_breakpoint_menu(self, tab_id: str, line: int, x: int, y: int) -> None:
        """Right-click in an editor gutter."""
        editor = self._editors.get(tab_id)
        if editor and editor.filepath:
            self._popup_breakpoint_menu(editor.filepath, line, x, y)
        elif editor:
            self._warn_unsaved_breakpoint()

    def _debug_evaluate(self, expression: str, frame: Optional[int]) -> None:
        """Evaluate in the selected frame; evaluate_async keeps the 5 s wait off the Tk thread."""
        self.debugger.evaluate_async(expression, frame)

    def _on_debug_event(self, event: DebugEvent) -> None:
        """Handle debug event from debugger."""
        # May be called from any thread: never touch Tk here, just enqueue.
        self._debug_queue.put(event)

    def _handle_debug_event(self, event: DebugEvent) -> None:
        """Handle debug event on main thread."""
        self.debug_panel.on_debug_event(event)

        if event.type == 'output':
            self.shell.write_output(event.text, is_error=(event.stream == 'stderr'))

        elif event.type == 'line':
            # Open file and show line (skip pseudo-files like "<string>")
            self._show_debug_position(event.filename, event.lineno)
            if event.condition_error:
                bp = self.breakpoint_manager.get(event.filename, event.lineno)
                self.shell.write_system(
                    f"Breakpoint condition {bp.condition if bp else ''!r} at "
                    f"{location(event.filename, event.lineno)} failed: {event.condition_error}\n")
            self.status_bar.set_debug_state(
                f"Debugging \u2014 paused at line {event.lineno}")

        elif event.type == 'resumed':
            self.status_bar.set_debug_state("Debugging \u2014 running")

        elif event.type == 'exception' and event.stack:
            self._show_debug_position(event.filename, event.lineno)
            self.status_bar.set_debug_state("Debugging \u2014 paused on exception")

        elif event.type == 'finished':
            self._clear_debug_display()
            code = "" if event.exit_code is None else f" (exit code {event.exit_code})"
            self.shell.write_output(f"\n[Debug session finished]{code}\n")
            self.shell.show_prompt()

        elif event.type == 'stopped':
            self._clear_debug_display()

    def _clear_debug_display(self) -> None:
        """Clear debug indicators from editors and release the shell's stdin."""
        self.shell.set_stdin_target()
        self.status_bar.set_debug_state(None)
        self._clear_debug_marks()

    def _show_debug_position(self, filename: str, lineno: int) -> None:
        """Open filename, scroll to lineno and put the one execution arrow there."""
        self._clear_debug_marks()  # a single arrow, wherever the program is now
        if filename and os.path.isfile(filename):
            self._open_file(filename)
        editor = self._get_current_editor()
        if editor:
            editor.goto_line(lineno)
            editor.set_current_debug_line(lineno)

    def _debug_stack_select(self, _row: int) -> None:
        """A call stack row was clicked: show that frame's file, line and variables."""
        frame = self.debug_panel.selected_frame()
        if frame is not None:
            self._show_debug_position(frame.filename, frame.lineno)

    def _clear_debug_marks(self) -> None:
        for editor in self._editors.values():
            editor.set_current_debug_line(None)

    # Callbacks

    def _on_file_select(self, filepath: str) -> None:
        """Handle file selection from file tree."""
        self._open_file(filepath)

    def _on_tab_changed(self, tab_id: str) -> None:
        """Handle tab change."""
        editor = self._editors.get(tab_id)
        if editor:
            line, col = editor.get_cursor_position()
            self.status_bar.set_position(line, col)
            self.status_bar.set_modified(editor.modified)
            self._refresh_file_info(editor)
            self.editor_help.show_for(editor)
            # Update symbol browser
            self._update_symbol_browser()

    def _refresh_file_info(self, editor) -> None:
        """Show the editor's encoding and line endings in the status bar."""
        self.status_bar.set_encoding(getattr(editor, 'file_encoding', 'utf-8'))
        self.status_bar.set_newline(getattr(editor, 'file_newline', '\n'))

    def _on_editor_modified(self, tab_id: str, modified: bool) -> None:
        """Handle editor modification state change."""
        # Fires on every edit: only touch the UI when the state changes
        if self.tab_manager.is_modified(tab_id) != modified:
            self.tab_manager.set_modified(tab_id, modified)
        if tab_id == self.tab_manager.get_current_tab_id():
            self.status_bar.set_modified(modified)
            # Debounced symbol browser update: one pending timer per editor
            self._cancel_modified_timer(tab_id)
            self._modified_timers[tab_id] = self.after(
                500, lambda: self._run_modified_timer(tab_id))

    def _cancel_modified_timer(self, tab_id: str) -> None:
        after_id = self._modified_timers.pop(tab_id, None)
        if after_id is not None:
            try:
                self.after_cancel(after_id)
            except tk.TclError:
                pass

    def _run_modified_timer(self, tab_id: str) -> None:
        self._modified_timers.pop(tab_id, None)
        if tab_id in self._editors and tab_id == self.tab_manager.get_current_tab_id():
            self._update_symbol_browser()

    def _on_cursor_move(self, line: int, col: int) -> None:
        """Handle cursor position change."""
        self.status_bar.set_position(line, col)
        self.symbol_browser.select_symbol_at_line(line)

    # Helpers

    def _get_current_editor(self) -> Optional[CodeEditor]:
        """Get the current editor."""
        tab_id = self.tab_manager.get_current_tab_id()
        if tab_id:
            return self._editors.get(tab_id)
        return None

    def open_file(self, filepath: str) -> None:
        """Public method to open a file."""
        self._open_file(filepath)

    # Search in Files

    def _show_search_in_files(self) -> None:
        """Show search in files dialog."""
        if self._search_in_files_dialog and self._search_in_files_dialog.winfo_exists():
            self._search_in_files_dialog.lift()
            return

        self._search_in_files_dialog = SearchInFilesDialog(
            self.parent,
            project_path=self._project_path,
            on_result_select=self._on_search_result_select,
            is_file_dirty=self._is_open_file_dirty,
            on_file_replaced=self._reload_open_file,
        )

    def _find_tab_for_path(self, filepath: str) -> Optional[str]:
        real = os.path.realpath(filepath)
        for tab_id in self.tab_manager.get_all_tab_ids():
            path = self.tab_manager.get_tab_filepath(tab_id)
            if path and os.path.realpath(path) == real:
                return tab_id
        return None

    def _is_open_file_dirty(self, filepath: str) -> Optional[bool]:
        """None if not open, else whether its editor has unsaved edits."""
        tab_id = self._find_tab_for_path(filepath)
        if tab_id is None:
            return None
        return self.tab_manager.is_modified(tab_id)

    def _on_app_focus(self, event) -> None:
        """The window regained focus: look for files changed by other programs."""
        if event.widget is self.parent:
            self.after_idle(self._guard.check_all)
            self.after_idle(self.filetree.refresh_if_changed)

    def _reload_open_file(self, filepath: str, force: bool = False) -> None:
        """Reload an open editor from disk; a dirty one only when ``force``."""
        tab_id = self._find_tab_for_path(filepath)
        editor = self._editors.get(tab_id) if tab_id else None
        if editor is None or (self.tab_manager.is_modified(tab_id) and not force):
            return
        try:
            loaded = read_text_file(filepath)
        except OSError as e:
            logging.getLogger(__name__).error("Could not reload %s: %s", filepath, e)
            return
        editor.file_encoding = loaded.encoding
        editor.file_newline = loaded.newline
        editor.coding_cookie = loaded.cookie
        self._guard.adopt(editor, loaded.stamp)
        editor.set_text(loaded.text, keep_cursor=True)
        self._announce_plain_mode(editor)
        self.tab_manager.set_modified(tab_id, False)
        if editor is self._get_current_editor():
            self._refresh_file_info(editor)
            self._update_symbol_browser()

    def _on_search_result_select(self, filepath: str, line: int, column: int) -> None:
        """Handle search result selection."""
        self._open_file(filepath)
        editor = self._get_current_editor()
        if editor:
            editor.goto_line(line)
            editor.set_cursor_position(line, column)

    # Command Palette

    def _show_command_palette(self) -> None:
        """Show command palette."""
        commands = self._get_all_commands()
        CommandPalette(self.parent, commands)

    @staticmethod
    def _palette_toggle(var: tk.BooleanVar, toggle: Callable[[], None]) -> Callable[[], None]:
        """Build a palette action that flips a view checkbutton variable, then applies it.

        Menu checkbuttons flip their variable themselves before running the
        command, so the menu wiring keeps calling the toggle directly.
        """
        def run() -> None:
            var.set(not var.get())
            toggle()
        return run

    def _get_all_commands(self) -> List[Command]:
        """Get all available commands for the palette."""
        return [
            # File commands
            Command("New file", "Create a new file", self.keymap.display("new_file"), self._new_file, "File"),
            Command("Open file\u2026", "Open a file", self.keymap.display("open_file"), self._open_file, "File"),
            Command("Open folder\u2026", "Open a folder as project", "", self._open_folder, "File"),
            Command("Save", "Save current file", self.keymap.display("save"), self._save_file, "File"),
            Command("Save as\u2026", "Save file with new name", self.keymap.display("save_as"), self._save_file_as, "File"),
            Command("Save all", "Save all open files", "", self._save_all, "File"),
            Command("Close tab", "Close current tab", self.keymap.display("close_tab"), self._close_tab, "File"),

            # Edit commands
            Command("Undo", "Undo last change", self.keymap.display("undo"), self._undo, "Edit"),
            Command("Redo", "Redo last undone change", self.keymap.display("redo"), self._redo, "Edit"),
            Command("Cut", "Cut selection", self.keymap.display("cut"), self._cut, "Edit"),
            Command("Copy", "Copy selection", self.keymap.display("copy"), self._copy, "Edit"),
            Command("Paste", "Paste from clipboard", self.keymap.display("paste"), self._paste, "Edit"),
            Command("Select all", "Select all text", self.keymap.display("select_all"), self._select_all, "Edit"),
            Command("Toggle comment", "Comment or uncomment the selected lines", self.keymap.display("toggle_comment"), self._toggle_comment, "Edit"),
            Command("Find\u2026", "Find text in file", self.keymap.display("find"), self._show_find, "Edit"),
            Command("Replace\u2026", "Find and replace text", self.keymap.display("replace"), self._show_replace, "Edit"),
            Command("Find in files\u2026", "Search across all files", self.keymap.display("find_in_files"), self._show_search_in_files, "Edit"),
            Command("Go to line\u2026", "Jump to a line number", self.keymap.display("goto_line"), self._show_goto, "Edit"),
            Command("Go to symbol\u2026", "Jump to a symbol", self.keymap.display("goto_symbol"), self._show_symbol_search, "Edit"),
            Command("Go to definition", "Jump to symbol definition", self.keymap.display("goto_definition"), self._goto_definition, "Edit"),
            Command("Find references", "Find all references", self.keymap.display("find_references"), self._find_references, "Edit"),
            Command("Strip trailing whitespace", "Remove spaces and tabs at line ends", "",
                    self._strip_trailing_whitespace, "Format"),
            Command("Tabify region", "Convert leading spaces to tabs", "", self._tabify_region, "Format"),
            Command("Untabify region", "Expand tabs to spaces", "", self._untabify_region, "Format"),
            Command("Comment out region", "Comment out the selected lines with #", "", self._comment_region, "Format"),
            Command("Uncomment region", "Remove one # from the selected lines", "", self._uncomment_region, "Format"),
            Command("Format paragraph", "Reflow the paragraph or comment block at the cursor", "", self._format_paragraph, "Format"),
            Command("Toggle tabs", "Indent with tabs or spaces", "", self._toggle_tabs, "Format"),
            Command("New indent width\u2026", "Change the indent width", "", self._change_indent_width, "Format"),

            # View commands
            Command("Toggle sidebar", "Show/hide file sidebar", "",
                    self._palette_toggle(self._sidebar_var, self._toggle_sidebar), "View"),
            Command("Toggle outline", "Show/hide symbol outline", "",
                    self._palette_toggle(self._outline_var, self._toggle_outline), "View"),
            Command("Toggle shell", "Show/hide Python shell", "",
                    self._palette_toggle(self._shell_var, self._toggle_shell), "View"),
            Command("Toggle debug panel", "Show/hide debug panel", "",
                    self._palette_toggle(self._debug_var, self._toggle_debug), "View"),
            Command("Toggle minimap", "Show/hide code minimap", "",
                    self._palette_toggle(self._minimap_var, self._toggle_minimap), "View"),
            Command("Toggle code context", "Show the enclosing block headers above the editor", "",
                    self._palette_toggle(self._code_context_var, self._toggle_code_context), "View"),
            Command("Zen mode", "Toggle distraction-free mode", self.keymap.display("zen_mode"), self._toggle_zen_mode, "View"),
            Command("Zoom in", "Make the editor font bigger", self.keymap.display("zoom_in"), self._zoom_in, "View"),
            Command("Zoom out", "Make the editor font smaller", self.keymap.display("zoom_out"), self._zoom_out, "View"),
            Command("Reset zoom", "Reset the editor font to the default size", self.keymap.display("zoom_reset"), self._zoom_reset, "View"),
            Command("Preferences\u2026", "Open preferences dialog", "", self._show_preferences, "View"),

            # Theme commands
            Command("Theme: light", "Switch to light theme", "", lambda: self._set_theme("light"), "Theme"),
            Command("Theme: dark", "Switch to dark theme", "", lambda: self._set_theme("dark"), "Theme"),
            Command("Theme: Monokai", "Switch to Monokai theme", "", lambda: self._set_theme("monokai"), "Theme"),
            Command("Theme: Solarized light", "Switch to Solarized Light", "", lambda: self._set_theme("solarized_light"), "Theme"),
            Command("Theme: Solarized dark", "Switch to Solarized Dark", "", lambda: self._set_theme("solarized_dark"), "Theme"),

            # Run commands
            Command("Run file", "Run current file", self.keymap.display("run"), self._run_file, "Run"),
            Command("Run with arguments\u2026", "Run current file with command-line arguments", "",
                    lambda: self._run_file(ask_args=True), "Run"),
            Command("Run selection", "Run selected code", "", self._run_selection, "Run"),
            Command("Stop execution", "Kill the running program", "", self._stop_run, "Run"),
            Command("Clear shell", "Clear the shell output", "", self._clear_shell, "Run"),
            Command("Reset shell", "Reset the Python shell", "", self._reset_shell, "Run"),
            Command("Select interpreter\u2026", "Choose which Python runs your code", "",
                    lambda: self.interpreter.show_picker(), "Run"),

            # Debug commands
            Command("Start debugging", "Start debugging session", self.keymap.display("run"), self._start_debug, "Debug"),
            Command("Stop debugging", "Stop debugging", self.keymap.display("stop_debug"), self._stop_debug, "Debug"),
            Command("Pause debugging", "Stop the running program at its next line", self.keymap.display("pause"), self._debug_pause, "Debug"),
            Command("Step into", "Step into function", self.keymap.display("step_into"), self._debug_step, "Debug"),
            Command("Step over", "Step over current line", self.keymap.display("step_over"), self._debug_step_over, "Debug"),
            Command("Step out", "Step out of function", self.keymap.display("step_out"), self._debug_step_out, "Debug"),
            Command("Toggle breakpoint", "Toggle breakpoint on current line", self.keymap.display("toggle_breakpoint"), self._toggle_breakpoint, "Debug"),
            Command("Clear breakpoints", "Remove all breakpoints", "", self._clear_breakpoints, "Debug"),

            # Tools
            Command("Regex tester\u2026", "Open regex testing tool", self.keymap.display("regex_tester"), self._show_regex_tester, "Tools"),

            # Help
            Command("Keyboard shortcuts\u2026", "Show every keyboard shortcut", self.keymap.display("shortcuts"), self._show_shortcuts, "Help"),
            Command("About IdleNext\u2026", "About IdleNext", "", self._show_about, "Help"),
        ]

    # Zen Mode

    def _toggle_zen_mode(self) -> None:
        """Toggle zen (distraction-free) mode."""
        if self._zen_mode:
            self._exit_zen_mode()
        else:
            self._enter_zen_mode()

    def _enter_zen_mode(self) -> None:
        """Enter zen mode - hide everything except the editor."""
        if self._zen_mode:
            return

        # Save current state
        self._zen_mode_state = {
            'sidebar': self._sidebar_var.get(),
            'outline': self._outline_var.get(),
            'shell': self._shell_var.get(),
            'debug': self._debug_var.get(),
            'minimap': self._minimap_var.get(),
            'geometry': self.parent.geometry(),
        }

        # Hide all panels
        if self._sidebar_var.get():
            self._sidebar_var.set(False)
            self._toggle_sidebar()
        if self._outline_var.get():
            self._outline_var.set(False)
            self._toggle_outline()
        if self._shell_var.get():
            self._shell_var.set(False)
            self._toggle_shell()
        if self._debug_var.get():
            self._debug_var.set(False)
            self._toggle_debug()

        # Hide menu bar
        self.parent.config(menu="")

        # Hide status bar
        self.status_bar.pack_forget()

        # Go fullscreen
        self.parent.attributes("-fullscreen", True)

        self._zen_mode = True

    def _exit_zen_mode(self) -> None:
        """Exit zen mode - restore previous state."""
        if not self._zen_mode:
            return

        # Exit fullscreen
        self.parent.attributes("-fullscreen", False)

        # Restore menu bar
        self.parent.config(menu=self.menubar)

        # Restore status bar
        self.status_bar.pack(side="bottom", fill="x")

        # Restore panel states
        if self._zen_mode_state.get('sidebar'):
            self._sidebar_var.set(True)
            self._toggle_sidebar()
        if self._zen_mode_state.get('outline'):
            self._outline_var.set(True)
            self._toggle_outline()
        if self._zen_mode_state.get('shell'):
            self._shell_var.set(True)
            self._toggle_shell()
        if self._zen_mode_state.get('debug'):
            self._debug_var.set(True)
            self._toggle_debug()

        # Restore geometry
        if 'geometry' in self._zen_mode_state:
            self.parent.geometry(self._zen_mode_state['geometry'])

        self._zen_mode = False

    def _exit_zen_mode_if_active(self) -> None:
        """Exit zen mode if currently active (for Escape key)."""
        if self._zen_mode:
            self._exit_zen_mode()

    # Minimap

    def _toggle_code_context(self) -> None:
        """Show/hide the code context bar in every editor, and remember the choice."""
        show = self._code_context_var.get()
        self.settings.set("show_code_context", show)
        for editor in self._editors.values():
            editor.show_code_context(show)

    def _toggle_minimap(self) -> None:
        """Toggle minimap visibility."""
        show = self._minimap_var.get()
        self.settings.set("show_minimap", show)

        # Toggle minimap on all editors
        for editor in self._editors.values():
            editor.show_minimap(show)

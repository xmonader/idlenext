"""Dialog windows for IdleNext."""

from idlenext.ui.dialogs.find_replace import FindReplaceDialog
from idlenext.ui.dialogs.preferences import PreferencesDialog
from idlenext.ui.dialogs.about import AboutDialog
from idlenext.ui.dialogs.goto import GotoLineDialog
from idlenext.ui.dialogs.regex_tester import RegexTesterDialog
from idlenext.ui.dialogs.search_in_files import SearchInFilesDialog
from idlenext.ui.dialogs.command_palette import CommandPalette, Command
from idlenext.ui.dialogs.shortcuts import KeyboardShortcutsDialog

__all__ = [
    "FindReplaceDialog",
    "PreferencesDialog",
    "AboutDialog",
    "GotoLineDialog",
    "RegexTesterDialog",
    "SearchInFilesDialog",
    "CommandPalette",
    "Command",
    "KeyboardShortcutsDialog",
]

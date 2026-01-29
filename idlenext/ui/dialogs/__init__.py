"""Dialog windows for IdleNext."""

from idlenext.ui.dialogs.find_replace import FindReplaceDialog
from idlenext.ui.dialogs.preferences import PreferencesDialog
from idlenext.ui.dialogs.about import AboutDialog
from idlenext.ui.dialogs.goto import GotoLineDialog
from idlenext.ui.dialogs.regex_tester import RegexTesterDialog

__all__ = [
    "FindReplaceDialog",
    "PreferencesDialog",
    "AboutDialog",
    "GotoLineDialog",
    "RegexTesterDialog",
]

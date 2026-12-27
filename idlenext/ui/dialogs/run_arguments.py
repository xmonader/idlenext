"""Dialog asking for the command-line arguments of Run with arguments."""

import os
import shlex
from typing import Dict, List, Optional

from idlenext.ui.dialogs.name_prompt import ask_name


def split_arguments(text: str) -> List[str]:
    """Split an argument string like a POSIX shell does. Raises ValueError."""
    return shlex.split(text)


def _problem(text: str) -> Optional[str]:
    try:
        split_arguments(text)
    except ValueError as e:
        return f"Cannot read the arguments: {e}."
    return None


def ask_run_arguments(parent, path: str, remembered: Dict[str, str]) -> Optional[List[str]]:
    """Ask for the arguments to run ``path`` with; None when cancelled.

    ``remembered`` maps a file's real path to the text typed last time, and is
    updated when the dialog is accepted. The text starts from that value.
    """
    key = os.path.realpath(path)
    text = ask_name(parent, "Run with arguments",
                    f"Arguments for {os.path.basename(path)} (quotes group words):",
                    initial=remembered.get(key, ""), validate=_problem)
    if text is None:
        return None
    remembered[key] = text
    return split_arguments(text)

"""Core functionality for IdleNext."""

from idlenext.core.settings import Settings
from idlenext.core.project import Project
from idlenext.core.utils import detect_python, get_config_dir

__all__ = ["Settings", "Project", "detect_python", "get_config_dir"]

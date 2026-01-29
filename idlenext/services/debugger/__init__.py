"""Debugger services."""

from idlenext.services.debugger.debugger import IdleNextDebugger
from idlenext.services.debugger.breakpoints import BreakpointManager

__all__ = ["IdleNextDebugger", "BreakpointManager"]

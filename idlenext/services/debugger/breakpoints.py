"""Breakpoint management."""

import logging
from typing import Dict, Set, Optional, Callable
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class Breakpoint:
    """Represents a breakpoint."""
    filepath: str
    line: int
    enabled: bool = True
    condition: Optional[str] = None
    hit_count: int = 0
    ignore_count: int = 0


class BreakpointManager:
    """Manages breakpoints across files."""

    def __init__(self, on_change: Optional[Callable[[], None]] = None):
        """Initialize the breakpoint manager.

        Args:
            on_change: Optional callback when breakpoints change
        """
        self._breakpoints: Dict[str, Dict[int, Breakpoint]] = {}
        self._on_change = on_change
        self._listeners = []

    def add_listener(self, callback: Callable[[], None]) -> None:
        """Call ``callback`` after every change (besides the on_change callback)."""
        self._listeners.append(callback)

    def _notify(self) -> None:
        if self._on_change:
            self._on_change()
        for callback in list(self._listeners):
            callback()

    def add(self, filepath: str, line: int, condition: Optional[str] = None) -> Breakpoint:
        """Add a breakpoint.

        Args:
            filepath: File path
            line: Line number (1-based)
            condition: Optional condition expression

        Returns:
            The created Breakpoint
        """
        if filepath not in self._breakpoints:
            self._breakpoints[filepath] = {}

        bp = Breakpoint(filepath=filepath, line=line, condition=condition)
        self._breakpoints[filepath][line] = bp

        self._notify()

        return bp

    def remove(self, filepath: str, line: int) -> bool:
        """Remove a breakpoint.

        Args:
            filepath: File path
            line: Line number

        Returns:
            True if breakpoint was removed
        """
        if filepath in self._breakpoints:
            if line in self._breakpoints[filepath]:
                del self._breakpoints[filepath][line]
                if not self._breakpoints[filepath]:
                    del self._breakpoints[filepath]

                self._notify()
                return True
        return False

    def toggle(self, filepath: str, line: int) -> Optional[Breakpoint]:
        """Toggle a breakpoint on/off.

        Args:
            filepath: File path
            line: Line number

        Returns:
            The breakpoint if added, None if removed
        """
        if self.has(filepath, line):
            self.remove(filepath, line)
            return None
        else:
            return self.add(filepath, line)

    def has(self, filepath: str, line: int) -> bool:
        """Check if a breakpoint exists."""
        return (filepath in self._breakpoints and
                line in self._breakpoints[filepath])

    def get(self, filepath: str, line: int) -> Optional[Breakpoint]:
        """Get a breakpoint."""
        if filepath in self._breakpoints:
            return self._breakpoints[filepath].get(line)
        return None

    def get_for_file(self, filepath: str) -> Dict[int, Breakpoint]:
        """Get all breakpoints for a file."""
        return self._breakpoints.get(filepath, {})

    def get_lines_for_file(self, filepath: str) -> Set[int]:
        """Get all breakpoint line numbers for a file."""
        return set(self._breakpoints.get(filepath, {}).keys())

    def get_all(self) -> Dict[str, Dict[int, Breakpoint]]:
        """Get all breakpoints."""
        # Copy the inner dicts too: the debugger thread iterates this while
        # the UI thread may toggle breakpoints.
        return {fp: dict(bps) for fp, bps in self._breakpoints.items()}

    def clear(self, filepath: Optional[str] = None) -> None:
        """Clear breakpoints.

        Args:
            filepath: Specific file to clear, or None for all
        """
        if filepath is not None:
            self._breakpoints.pop(filepath, None)
        else:
            self._breakpoints.clear()

        self._notify()

    def enable(self, filepath: str, line: int, enabled: bool = True) -> None:
        """Enable or disable a breakpoint."""
        bp = self.get(filepath, line)
        if bp:
            bp.enabled = enabled
            self._notify()

    def set_condition(self, filepath: str, line: int, condition: Optional[str]) -> None:
        """Set a condition on a breakpoint."""
        bp = self.get(filepath, line)
        if bp:
            bp.condition = condition
            self._notify()

    def increment_hit_count(self, filepath: str, line: int) -> None:
        """Increment the hit count for a breakpoint."""
        bp = self.get(filepath, line)
        if bp:
            bp.hit_count += 1

    def should_break(self, filepath: str, line: int, frame_locals: dict,
                     frame_globals: Optional[dict] = None) -> bool:
        """Check if execution should break at a breakpoint.

        Args:
            filepath: Current file path
            line: Current line number
            frame_locals: Local variables from the frame
            frame_globals: Globals of the frame, so conditions can see
                module-level names from inside functions

        Returns:
            True if should break
        """
        bp = self.get(filepath, line)
        if not bp or not bp.enabled:
            return False

        # Check ignore count
        if bp.ignore_count > 0:
            bp.ignore_count -= 1
            return False

        # Check condition
        if bp.condition:
            try:
                if not eval(bp.condition,
                            {} if frame_globals is None else frame_globals,
                            frame_locals):
                    return False
            except Exception:
                # Condition failed to evaluate: break anyway so the user
                # notices the bad condition rather than silently skipping.
                logger.warning("breakpoint condition %r at %s:%d failed",
                               bp.condition, filepath, line, exc_info=True)

        bp.hit_count += 1
        return True

    def to_dict(self) -> dict:
        """Convert to dictionary for serialization."""
        result = {}
        for filepath, bps in self._breakpoints.items():
            result[filepath] = [
                {
                    'line': bp.line,
                    'enabled': bp.enabled,
                    'condition': bp.condition,
                }
                for bp in bps.values()
            ]
        return result

    def shift_lines(self, filepath: str, start_line: int, delta: int) -> None:
        """Move breakpoints at or after ``start_line`` by ``delta`` lines.

        Call when lines are inserted (delta > 0) or deleted (delta < 0) so
        breakpoints keep following their code. Breakpoints inside a deleted
        range ``[start_line, start_line - delta)`` are dropped.
        """
        bps = self._breakpoints.get(filepath)
        if not bps or delta == 0:
            return
        moved: Dict[int, Breakpoint] = {}
        for line, bp in bps.items():
            if line < start_line:
                moved[line] = bp
            elif delta < 0 and line < start_line - delta:
                continue
            else:
                bp.line = line + delta
                moved[bp.line] = bp
        if moved:
            self._breakpoints[filepath] = moved
        else:
            del self._breakpoints[filepath]
        self._notify()

    def from_dict(self, data: dict) -> None:
        """Load from dictionary. Malformed entries are skipped."""
        self._breakpoints.clear()
        for filepath, bps in data.items():
            for bp_data in bps:
                try:
                    line = int(bp_data['line'])
                except (KeyError, TypeError, ValueError):
                    logger.warning("skipping malformed breakpoint %r", bp_data)
                    continue
                if line < 1:
                    continue
                self.add(filepath, line, condition=bp_data.get('condition'))
                if not bp_data.get('enabled', True):
                    self.enable(filepath, line, False)
        self._notify()

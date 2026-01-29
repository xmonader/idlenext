"""Breakpoint management."""

from typing import Dict, Set, Optional, Callable
from dataclasses import dataclass, field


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

        if self._on_change:
            self._on_change()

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

                if self._on_change:
                    self._on_change()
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
        return self._breakpoints.copy()

    def clear(self, filepath: Optional[str] = None) -> None:
        """Clear breakpoints.

        Args:
            filepath: Specific file to clear, or None for all
        """
        if filepath:
            self._breakpoints.pop(filepath, None)
        else:
            self._breakpoints.clear()

        if self._on_change:
            self._on_change()

    def enable(self, filepath: str, line: int, enabled: bool = True) -> None:
        """Enable or disable a breakpoint."""
        bp = self.get(filepath, line)
        if bp:
            bp.enabled = enabled
            if self._on_change:
                self._on_change()

    def set_condition(self, filepath: str, line: int, condition: Optional[str]) -> None:
        """Set a condition on a breakpoint."""
        bp = self.get(filepath, line)
        if bp:
            bp.condition = condition
            if self._on_change:
                self._on_change()

    def increment_hit_count(self, filepath: str, line: int) -> None:
        """Increment the hit count for a breakpoint."""
        bp = self.get(filepath, line)
        if bp:
            bp.hit_count += 1

    def should_break(self, filepath: str, line: int, frame_locals: dict) -> bool:
        """Check if execution should break at a breakpoint.

        Args:
            filepath: Current file path
            line: Current line number
            frame_locals: Local variables from the frame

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
                if not eval(bp.condition, {}, frame_locals):
                    return False
            except Exception:
                # Condition failed to evaluate, break anyway
                pass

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

    def from_dict(self, data: dict) -> None:
        """Load from dictionary."""
        self._breakpoints.clear()
        for filepath, bps in data.items():
            for bp_data in bps:
                self.add(
                    filepath,
                    bp_data['line'],
                    condition=bp_data.get('condition'),
                )
                if not bp_data.get('enabled', True):
                    self.enable(filepath, bp_data['line'], False)

"""Code completion engine using Jedi or fallback to basic completion."""

import keyword
import builtins
import logging
import os
from typing import List, Optional, Tuple
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# Try to import Jedi
try:
    import jedi
    JEDI_AVAILABLE = True
except ImportError:
    JEDI_AVAILABLE = False


@dataclass
class Completion:
    """Represents a code completion item."""
    name: str
    type: str  # 'keyword', 'function', 'class', 'module', 'variable', etc.
    description: str = ""
    signature: str = ""
    docstring: str = ""

    @property
    def display_text(self) -> str:
        """Text to display in completion popup."""
        if self.signature:
            return f"{self.name}{self.signature}"
        return self.name

    @property
    def icon(self) -> str:
        """Icon/prefix for the completion type."""
        icons = {
            'keyword': 'K',
            'function': 'f',
            'class': 'C',
            'module': 'M',
            'variable': 'v',
            'param': 'p',
            'statement': 's',
            'property': 'P',
            'instance': 'i',
        }
        return icons.get(self.type, '?')


class Completer:
    """Code completion provider.

    Uses Jedi if available, otherwise falls back to basic keyword/builtin completion.
    """

    def __init__(self):
        """Initialize the completer."""
        self._jedi_available = JEDI_AVAILABLE
        self._project = None  # Jedi project for codebase context
        self._project_path: Optional[str] = None

        # Basic completions for fallback
        self._keywords = sorted(keyword.kwlist)
        self._builtins = sorted(dir(builtins))

    def set_project_path(self, path: Optional[str]) -> None:
        """Set the project root path for better completion context.

        Args:
            path: Root directory of the project, or None to clear
        """
        if not self._jedi_available:
            return

        if path and os.path.isdir(path):
            self._project_path = path
            try:
                self._project = jedi.Project(path=path)
            except Exception:
                self._project = None
        else:
            self._project_path = None
            self._project = None

    def _get_project_for_file(self, filepath: Optional[str]):
        """Get a Jedi project for the given file.

        If we have a configured project, use it. Otherwise try to find
        a project based on the file path.
        """
        if self._project:
            return self._project

        if not filepath or not self._jedi_available:
            return None

        # Try to find project root by looking for common markers
        try:
            directory = os.path.dirname(os.path.abspath(filepath))
            for _ in range(10):  # Walk up max 10 levels
                # Check for project markers
                markers = ['pyproject.toml', 'setup.py', 'setup.cfg', '.git', 'requirements.txt']
                for marker in markers:
                    if os.path.exists(os.path.join(directory, marker)):
                        return jedi.Project(path=directory)

                parent = os.path.dirname(directory)
                if parent == directory:
                    break
                directory = parent
        except Exception:
            pass

        return None

    @property
    def has_jedi(self) -> bool:
        """Check if Jedi is available."""
        return self._jedi_available

    def get_completions(self, source: str, line: int, column: int,
                        filepath: Optional[str] = None) -> List[Completion]:
        """Get completions for the given position.

        Args:
            source: Full source code
            line: 1-based line number
            column: 0-based column number
            filepath: Optional file path for better context

        Returns:
            List of Completion objects
        """
        if not self._has_completion_context(source, line, column):
            return []

        if self._jedi_available:
            return self._get_jedi_completions(source, line, column, filepath)
        else:
            return self._get_basic_completions(source, line, column)

    @staticmethod
    def _has_completion_context(source: str, line: int, column: int) -> bool:
        """True if there is a partial word before the cursor or it follows a '.'.

        An empty prefix elsewhere would make Jedi list every builtin/global,
        which is noise for the editor's auto-trigger.
        """
        lines = source.split('\n')
        if line < 1 or line > len(lines):
            return False
        text = lines[line - 1][:max(column, 0)]
        if not text:
            return False
        last = text[-1]
        return last.isalnum() or last == '_' or last == '.'

    def _get_jedi_completions(self, source: str, line: int, column: int,
                               filepath: Optional[str] = None) -> List[Completion]:
        """Get completions using Jedi."""
        try:
            project = self._get_project_for_file(filepath)
            script = jedi.Script(source, path=filepath, project=project)
            completions = script.complete(line, column)

            results = []
            for c in completions:
                # Get signature if available
                signature = ""
                try:
                    sigs = c.get_signatures()
                    if sigs:
                        params = sigs[0].params
                        param_str = ', '.join(p.name for p in params)
                        signature = f"({param_str})"
                except Exception:
                    pass

                # Get docstring
                docstring = ""
                try:
                    docstring = c.docstring() or ""
                except Exception:
                    pass

                results.append(Completion(
                    name=c.name,
                    type=c.type,
                    description=c.description,
                    signature=signature,
                    docstring=docstring,
                ))

            return results

        except Exception:
            # Fall back to basic completion on error
            logger.warning("Jedi completion failed; using basic completion", exc_info=True)
            return self._get_basic_completions(source, line, column)

    def _get_basic_completions(self, source: str, line: int, column: int) -> List[Completion]:
        """Get basic completions (keywords and builtins only)."""
        # Get the partial word being typed
        lines = source.split('\n')
        if line < 1 or line > len(lines):
            return []

        current_line = lines[line - 1]
        if column > len(current_line):
            column = len(current_line)

        # Extract the partial word
        partial = ""
        for i in range(column - 1, -1, -1):
            char = current_line[i]
            if char.isalnum() or char == '_':
                partial = char + partial
            else:
                break

        if not partial:
            return []

        results = []

        # Match keywords
        for kw in self._keywords:
            if kw.startswith(partial):
                results.append(Completion(
                    name=kw,
                    type='keyword',
                    description='Python keyword',
                ))

        # Match builtins
        for builtin in self._builtins:
            if builtin.startswith(partial) and not builtin.startswith('_'):
                results.append(Completion(
                    name=builtin,
                    type='builtin',
                    description='Built-in',
                ))

        return results

    def get_signatures(self, source: str, line: int, column: int,
                       filepath: Optional[str] = None) -> List[str]:
        """Get function signatures (calltips) at the given position.

        Args:
            source: Full source code
            line: 1-based line number
            column: 0-based column number
            filepath: Optional file path

        Returns:
            List of signature strings
        """
        if not self._jedi_available:
            return []

        try:
            project = self._get_project_for_file(filepath)
            script = jedi.Script(source, path=filepath, project=project)
            signatures = script.get_signatures(line, column)

            results = []
            for sig in signatures:
                # Build signature string
                params = []
                for p in sig.params:
                    param_str = p.name
                    if p.description:
                        param_str = p.description
                    params.append(param_str)

                # Highlight current parameter
                current_idx = sig.index
                if current_idx is not None and 0 <= current_idx < len(params):
                    params[current_idx] = f"**{params[current_idx]}**"

                sig_str = f"{sig.name}({', '.join(params)})"
                results.append(sig_str)

            return results

        except Exception:
            return []

    def get_docstring(self, source: str, line: int, column: int,
                      filepath: Optional[str] = None) -> Optional[str]:
        """Get docstring for the symbol at the given position.

        Args:
            source: Full source code
            line: 1-based line number
            column: 0-based column number
            filepath: Optional file path

        Returns:
            Docstring or None
        """
        if not self._jedi_available:
            return None

        try:
            project = self._get_project_for_file(filepath)
            script = jedi.Script(source, path=filepath, project=project)
            names = script.goto(line, column)

            if names:
                return names[0].docstring()

        except Exception:
            pass

        return None

    def get_definition(self, source: str, line: int, column: int,
                       filepath: Optional[str] = None) -> Optional[Tuple[str, int, int]]:
        """Get the definition location for the symbol at the given position.

        Args:
            source: Full source code
            line: 1-based line number
            column: 0-based column number
            filepath: Optional file path

        Returns:
            Tuple of (filepath, line, column) or None
        """
        if not self._jedi_available:
            return None

        try:
            project = self._get_project_for_file(filepath)
            script = jedi.Script(source, path=filepath, project=project)
            definitions = script.goto(line, column)

            if definitions:
                d = definitions[0]
                if d.module_path:
                    return (str(d.module_path), d.line, d.column)

        except Exception:
            pass

        return None

    def get_references(self, source: str, line: int, column: int,
                       filepath: Optional[str] = None) -> List[Tuple[str, int, int]]:
        """Get all references to the symbol at the given position.

        Args:
            source: Full source code
            line: 1-based line number
            column: 0-based column number
            filepath: Optional file path

        Returns:
            List of (filepath, line, column) tuples
        """
        if not self._jedi_available:
            return []

        try:
            project = self._get_project_for_file(filepath)
            script = jedi.Script(source, path=filepath, project=project)
            references = script.get_references(line, column)

            results = []
            for ref in references:
                if ref.module_path:
                    results.append((str(ref.module_path), ref.line, ref.column))

            return results

        except Exception:
            return []

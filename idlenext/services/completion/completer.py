"""Code completion engine using Jedi or fallback to basic completion."""

import keyword
import builtins
import logging
import os
import queue
import re
import threading
from functools import partial
from typing import Callable, Dict, List, Optional, Tuple
from dataclasses import dataclass, field

from idlenext.services.completion import environment as completion_environment

logger = logging.getLogger(__name__)

# Try to import Jedi
try:
    import jedi
    JEDI_AVAILABLE = True
except ImportError:
    JEDI_AVAILABLE = False

# Virtual event a widget raises when completion is asked for and Jedi is missing
JEDI_MISSING_EVENT = "<<IdleNextJediMissing>>"


@dataclass
class Completion:
    """Represents a code completion item."""
    name: str
    type: str  # 'keyword', 'function', 'class', 'module', 'variable', etc.
    description: str = ""
    signature: str = ""
    docstring: str = ""
    # Looks up (signature, docstring), both slow in Jedi; None once they are filled in
    resolve: Optional[Callable[[], Tuple[str, str]]] = field(
        default=None, repr=False, compare=False)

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


# Jedi is not thread-safe and keeps caches per process: one lock for every Completer
_JEDI_LOCK = threading.RLock()

MAX_SIGNATURES = 3  # overloaded functions can have dozens; show the first few


@dataclass
class CallSignature:
    """One signature for a call tip: parameters as written, and the active one."""
    name: str
    params: List[str]
    index: Optional[int] = None  # parameter the cursor is on, if known
    bracket: Optional[Tuple[int, int]] = None  # (line, column) of the call's "("


def word_typed_since(asked_at: str, asked_prefix: str,
                     at: str, prefix: str) -> Optional[str]:
    """Check that a completion answer still fits the cursor.

    ``asked_at``/``asked_prefix`` are the Tk index and line text before the
    cursor at the request, ``at``/``prefix`` the current ones. Returns None if
    the answer no longer fits, "" if nothing changed, or the word before the
    cursor if only identifier characters were typed since.
    """
    if at.split(".")[0] != asked_at.split(".")[0] or not prefix.startswith(asked_prefix):
        return None
    typed = prefix[len(asked_prefix):]
    if not typed:
        return ""
    if not ("_" + typed).isidentifier():
        return None
    return re.search(r"\w*$", prefix).group()


class Completer:
    """Code completion provider.

    Uses Jedi if available, otherwise falls back to basic keyword/builtin completion.
    """

    def __init__(self):
        """Initialize the completer."""
        self._jedi_available = JEDI_AVAILABLE
        self._project = None  # Jedi project for codebase context
        self._project_path: Optional[str] = None
        self._project_changed = False  # set by set_project_path, cleared by lookups
        # Projects/environments are expensive to build; cache per root dir.
        self._project_cache: Dict[str, object] = {}
        self._env_generation = 0
        self._root_cache: Dict[str, Optional[str]] = {}
        self._jedi_lock = _JEDI_LOCK

        # Background worker state (started lazily by submit())
        self._worker: Optional[threading.Thread] = None
        self._cond = threading.Condition()
        self._pending: Optional[tuple] = None
        self._pending_sig: Optional[tuple] = None
        self._results: "queue.Queue" = queue.Queue()
        self._sig_results: "queue.Queue" = queue.Queue()
        self._pending_details: List[Completion] = []
        self._detail_results: "queue.Queue" = queue.Queue()
        self._closed = False

        # Basic completions for fallback
        self._keywords = sorted(keyword.kwlist)
        self._builtins = sorted(dir(builtins))

    _warmed: Optional[threading.Thread] = None

    @classmethod
    def warm_up(cls) -> None:
        """Make Jedi's slow first analysis happen before the user needs it.

        Runs once per process on a background thread.
        """
        if cls._warmed is not None or not JEDI_AVAILABLE:
            return

        def analyse() -> None:
            try:
                with _JEDI_LOCK:
                    jedi.Script("import os\nos.").complete(2, 3)
            except Exception:
                logger.debug("Jedi warm-up failed", exc_info=True)

        cls._warmed = threading.Thread(
            target=analyse, name="idlenext-jedi-warm-up", daemon=True)
        cls._warmed.start()

    def set_project_path(self, path: Optional[str]) -> None:
        """Set the project root path for better completion context.

        Args:
            path: Root directory of the project, or None to clear
        """
        if not self._jedi_available:
            return

        # Called on the Tk thread: never wait for a running lookup here. The next
        # lookup builds the Jedi project, under the lock.
        self._project_path = path if path and os.path.isdir(path) else None
        self._project_changed = True

    def _get_project_for_file(self, filepath: Optional[str]):
        """Get a Jedi project for the given file.

        If we have a configured project, use it. Otherwise try to find
        a project based on the file path.
        """
        self._follow_environment()
        if self._project:
            return self._project

        if not filepath or not self._jedi_available:
            return None

        # Try to find project root by looking for common markers
        try:
            directory = os.path.dirname(os.path.abspath(filepath))
            if directory not in self._root_cache:
                self._root_cache[directory] = self._find_project_root(directory)
            root = self._root_cache[directory]
            if root is None:
                return None
            project = self._project_cache.get(root)
            if project is None:
                project = self._new_project(root)
                self._project_cache[root] = project
            return project
        except Exception:
            logger.debug("Could not create Jedi project for %s", filepath, exc_info=True)

        return None

    @staticmethod
    def _new_project(path: str):
        """A Jedi project using the shared, selected Python environment."""
        _, env = completion_environment.current()
        return jedi.Project(path=path, environment_path=env.environment_path,
                            added_sys_path=env.added_sys_path)

    def _follow_environment(self) -> None:
        """Rebuild Jedi projects after the project folder or environment changed."""
        generation, _ = completion_environment.current()
        if generation == self._env_generation and not self._project_changed:
            return
        # Cleared before the path is read: a change made meanwhile is seen next time
        self._project_changed = False
        path = self._project_path
        self._env_generation = generation
        self._project_cache.clear()
        self._project = None
        if path:
            try:
                self._project = self._new_project(path)
            except Exception:
                logger.warning("Could not set up completion for %s", path, exc_info=True)

    @staticmethod
    def _find_project_root(directory: str) -> Optional[str]:
        markers = ['pyproject.toml', 'setup.py', 'setup.cfg', '.git', 'requirements.txt']
        for _ in range(10):  # Walk up max 10 levels
            if any(os.path.exists(os.path.join(directory, m)) for m in markers):
                return directory
            parent = os.path.dirname(directory)
            if parent == directory:
                break
            directory = parent
        return None

    # -- background completion ------------------------------------------------

    def submit(self, request_id: int, source: str, line: int, column: int,
               filepath: Optional[str] = None) -> None:
        """Queue a completion request for the worker thread (never blocks).

        Only the newest queued request is kept: an older one that has not
        started yet is superseded. Collect answers with poll_results() from
        the thread that owns the UI.
        """
        with self._cond:
            if self._closed:
                return
            self._pending = (request_id, source, line, column, filepath)
            self._ensure_worker()
            self._cond.notify()

    def submit_signatures(self, request_id: int, source: str, line: int, column: int,
                          filepath: Optional[str] = None) -> None:
        """Queue a call-tip request on the same worker (never blocks).

        It has its own slot, so it neither replaces nor is replaced by a
        completion request; a waiting completion request runs first.
        """
        with self._cond:
            if self._closed:
                return
            self._pending_sig = (request_id, source, line, column, filepath)
            self._ensure_worker()
            self._cond.notify()

    def submit_details(self, items: List[Completion]) -> None:
        """Queue signature/docstring lookups for ``items`` (never blocks).

        The newest call replaces what is still waiting. Lookups run one at a
        time on the worker, after any completion or call-tip request.
        """
        with self._cond:
            if self._closed:
                return
            self._pending_details = [c for c in items if c.resolve is not None]
            self._ensure_worker()
            self._cond.notify()

    def poll_details(self) -> List[Tuple[Completion, str, str]]:
        """Drain finished lookups as (completion, signature, docstring).

        The caller stores them, so a Completion only changes on its own thread.
        """
        out = []
        while True:
            try:
                out.append(self._detail_results.get_nowait())
            except queue.Empty:
                return out

    def poll_signature_results(self) -> List[Tuple[int, List[CallSignature]]]:
        """Drain finished call-tip requests as (request_id, signatures)."""
        out = []
        while True:
            try:
                out.append(self._sig_results.get_nowait())
            except queue.Empty:
                return out

    def _ensure_worker(self) -> None:
        if self._worker is None:
            self._worker = threading.Thread(
                target=self._worker_loop, name="idlenext-completion", daemon=True)
            self._worker.start()

    def poll_results(self) -> List[Tuple[int, List[Completion]]]:
        """Drain finished requests as (request_id, completions), oldest first."""
        out = []
        while True:
            try:
                out.append(self._results.get_nowait())
            except queue.Empty:
                return out

    def shutdown(self) -> None:
        """Stop the worker thread; further submit() calls are ignored."""
        with self._cond:
            self._closed = True
            self._pending = None
            self._pending_sig = None
            self._pending_details = []
            self._cond.notify_all()

    def _worker_loop(self) -> None:
        while True:
            with self._cond:
                while not (self._pending or self._pending_sig
                           or self._pending_details or self._closed):
                    self._cond.wait()
                if self._closed:
                    return
                completion, signature, detail = self._pending, None, None
                if completion is not None:
                    self._pending = None
                elif self._pending_sig is not None:
                    signature, self._pending_sig = self._pending_sig, None
                else:
                    detail = self._pending_details.pop(0)
            if completion is not None:
                self._run_completion(*completion)
            elif signature is not None:
                request_id, source, line, column, filepath = signature
                self._sig_results.put(
                    (request_id, self.get_signatures(source, line, column, filepath)))
            else:
                self._run_details(detail)

    def _run_completion(self, request_id, source, line, column, filepath) -> None:
        try:
            result = self.get_completions(source, line, column, filepath)
        except Exception:
            logger.warning("Completion request failed", exc_info=True)
            result = []
        self._results.put((request_id, result))

    def _run_details(self, item: "Completion") -> None:
        resolve = item.resolve
        if resolve is None:
            return
        with self._jedi_lock:
            signature, docstring = resolve()
        self._detail_results.put((item, signature, docstring))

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
        return Completer.line_has_context(lines[line - 1][:max(column, 0)])

    @staticmethod
    def line_has_context(text_before_cursor: str) -> bool:
        """Cheap per-line form of the context check (no document scan)."""
        if not text_before_cursor:
            return False
        last = text_before_cursor[-1]
        return last.isalnum() or last == '_' or last == '.'

    def _get_jedi_completions(self, source: str, line: int, column: int,
                               filepath: Optional[str] = None) -> List[Completion]:
        """Get completions using Jedi."""
        try:
            with self._jedi_lock:
                return self._jedi_complete_locked(source, line, column, filepath)
        except Exception:
            # Fall back to basic completion on error
            logger.warning("Jedi completion failed; using basic completion", exc_info=True)
            return self._get_basic_completions(source, line, column)

    def _jedi_complete_locked(self, source: str, line: int, column: int,
                              filepath: Optional[str]) -> List[Completion]:
        project = self._get_project_for_file(filepath)
        script = jedi.Script(source, path=filepath, project=project)
        completions = script.complete(line, column)

        return [Completion(name=c.name, type=c.type, description=c.description,
                           resolve=partial(self._jedi_details, c))
                for c in completions]

    @staticmethod
    def _jedi_details(name) -> Tuple[str, str]:
        """(signature, docstring) of one Jedi completion; "" for what fails."""
        signature = docstring = ""
        try:
            sigs = name.get_signatures()
            if sigs:
                signature = f"({', '.join(p.name for p in sigs[0].params)})"
        except Exception:
            logger.debug("No signature for %s", name.name, exc_info=True)
        try:
            docstring = name.docstring() or ""
        except Exception:
            logger.debug("No docstring for %s", name.name, exc_info=True)
        return signature, docstring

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
                       filepath: Optional[str] = None) -> List[CallSignature]:
        """Get the signatures of the call the cursor is inside (for call tips).

        Args:
            source: Full source code
            line: 1-based line number
            column: 0-based column number
            filepath: Optional file path

        Returns:
            Up to MAX_SIGNATURES CallSignature objects, empty when the cursor is
            not inside a call or Jedi is unavailable
        """
        if not self._jedi_available:
            return []

        try:
            with self._jedi_lock:
                project = self._get_project_for_file(filepath)
                script = jedi.Script(source, path=filepath, project=project)
                results = []
                for sig in script.get_signatures(line, column)[:MAX_SIGNATURES]:
                    params = [p.description[6:] if p.description.startswith("param ")
                              else (p.description or p.name) for p in sig.params]
                    index = sig.index
                    if index is not None and not 0 <= index < len(params):
                        index = None
                    results.append(CallSignature(sig.name, params, index, sig.bracket_start))
            return results
        except Exception:
            logger.debug("Jedi signature lookup failed", exc_info=True)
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
            with self._jedi_lock:
                project = self._get_project_for_file(filepath)
                script = jedi.Script(source, path=filepath, project=project)
                names = script.goto(line, column)
                if names:
                    return names[0].docstring()

        except Exception:
            logger.debug("Jedi docstring lookup failed", exc_info=True)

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
            with self._jedi_lock:
                project = self._get_project_for_file(filepath)
                script = jedi.Script(source, path=filepath, project=project)
                # follow_imports: F12 on an imported name goes to its def, not the import line
                definitions = script.goto(line, column, follow_imports=True)
                if definitions:
                    d = definitions[0]
                    if d.module_path and d.line is not None:
                        return (str(d.module_path), d.line, d.column or 0)

        except Exception:
            logger.debug("Jedi definition lookup failed", exc_info=True)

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
            with self._jedi_lock:
                project = self._get_project_for_file(filepath)
                script = jedi.Script(source, path=filepath, project=project)
                results = []
                for ref in script.get_references(line, column):
                    if ref.module_path and ref.line is not None:
                        results.append((str(ref.module_path), ref.line, ref.column or 0))
                return results

        except Exception:
            logger.debug("Jedi reference lookup failed", exc_info=True)
            return []

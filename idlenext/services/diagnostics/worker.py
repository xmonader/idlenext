"""One background thread that runs diagnostic analyses, newest request first.

The worker never touches Tk. Callers either pass a callback (it runs on the
worker thread) or collect results with ``poll`` from their own thread.
At most one analysis runs at a time. A request replaces any earlier request
with the same key that has not started yet, and when several keys are
waiting the most recently submitted one runs first.
"""

import itertools
import logging
import threading
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from idlenext.services.diagnostics.analyzer import Diagnostic

logger = logging.getLogger(__name__)


@dataclass
class AnalysisResult:
    key: Any
    token: Any
    diagnostics: List[Diagnostic]


@dataclass
class _Request:
    seq: int
    token: Any
    source: str
    filepath: Optional[str]
    callback: Optional[Callable[[List[Diagnostic]], None]]


class DiagnosticsWorker:
    """Single-flight analysis queue around anything with ``analyze(source, filepath)``."""

    def __init__(self, analyzer) -> None:
        self._analyzer = analyzer
        self._cond = threading.Condition()
        self._pending: Dict[Any, _Request] = {}
        self._results: Dict[Any, AnalysisResult] = {}
        self._seq = itertools.count()
        self._thread: Optional[threading.Thread] = None
        self._closed = False
        # The key being analysed now, and whether it was forgotten meanwhile:
        # a forgotten key's result is dropped instead of stored.
        self._running_key: Any = None
        self._running_forgotten = False

    def submit(self, key: Any, token: Any, source: str, filepath: Optional[str],
               callback: Optional[Callable[[List[Diagnostic]], None]] = None) -> None:
        """Queue an analysis; never blocks. ``token`` comes back with the result."""
        with self._cond:
            if self._closed:
                return
            self._pending[key] = _Request(next(self._seq), token, source, filepath, callback)
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._loop, name="idlenext-diagnostics", daemon=True)
                self._thread.start()
            self._cond.notify()

    def poll(self, key: Any) -> Optional[AnalysisResult]:
        """Take the finished result for ``key``, if any."""
        with self._cond:
            return self._results.pop(key, None)

    def forget(self, key: Any) -> None:
        """Drop queued work and any finished result for ``key``."""
        with self._cond:
            self._pending.pop(key, None)
            self._results.pop(key, None)
            if self._running_key is not None and self._running_key == key:
                self._running_forgotten = True

    def shutdown(self) -> None:
        with self._cond:
            self._closed = True
            self._pending.clear()
            self._results.clear()
            self._cond.notify_all()

    def _loop(self) -> None:
        while True:
            with self._cond:
                while not self._pending and not self._closed:
                    self._cond.wait()
                if self._closed:
                    return
                key = max(self._pending, key=lambda k: self._pending[k].seq)
                request = self._pending.pop(key)
                self._running_key = key
                self._running_forgotten = False
            try:
                diagnostics = self._analyzer.analyze(request.source, request.filepath)
            except Exception:
                logger.exception("diagnostic analysis failed")
                diagnostics = []
            if request.callback is not None:
                try:
                    request.callback(diagnostics)
                except Exception:
                    logger.exception("diagnostic callback failed")
            with self._cond:
                if (request.callback is None and not self._closed
                        and not self._running_forgotten):
                    self._results[key] = AnalysisResult(key, request.token, diagnostics)
                self._running_key = None
                self._running_forgotten = False

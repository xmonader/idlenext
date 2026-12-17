"""Hand-over queue between the debugger's reader threads and the Tk thread.

A program that prints without end must neither grow memory nor starve the UI,
and control events (a pause, an exception, 'resumed', 'finished') must never
be lost, reordered against output or stuck behind it. So:

* Consecutive output of one stream is merged into a single entry.
* The pending output is capped. A reader asks ``wait_for_room`` before it
  reads its pipe, so a full queue stops the reads, the pipe fills, and the
  debuggee blocks in its own write: back-pressure, not buffering.
* Control events are always accepted at once and keep their place in the
  single first-in-first-out order.
* ``get_nowait`` hands out output in bounded pieces so one call never makes
  the UI insert megabytes.
* ``drop_output`` discards output that was not shown yet (Stop).
"""

import queue
import threading
from collections import deque
from typing import Deque, List

from idlenext.services.debugger.debugger import DebugEvent

OUTPUT_LIMIT = 256 * 1024     # characters of undisplayed output
OUTPUT_PIECE = 16 * 1024      # most characters handed out by one get_nowait


class _Output:
    __slots__ = ("stream", "parts", "size")

    def __init__(self, stream: str, text: str):
        self.stream = stream
        self.parts: Deque[str] = deque([text])
        self.size = len(text)


class DebugEventQueue:
    def __init__(self, output_limit: int = OUTPUT_LIMIT, piece: int = OUTPUT_PIECE):
        self._limit = output_limit
        self._piece = piece
        self._cond = threading.Condition()
        self._items: Deque = deque()
        self._pending_output = 0

    def put(self, event: DebugEvent) -> None:
        """Add an event. Never blocks: output is limited by ``wait_for_room``."""
        with self._cond:
            kind = getattr(event, "type", None)
            if kind == "output" and event.text:
                last = self._items[-1] if self._items else None
                if isinstance(last, _Output) and last.stream == event.stream:
                    last.parts.append(event.text)
                    last.size += len(event.text)
                else:
                    self._items.append(_Output(event.stream, event.text))
                self._pending_output += len(event.text)
            elif kind != "output":
                self._items.append(event)

    def get_nowait(self) -> DebugEvent:
        """Next event; an output event holds at most ``piece`` characters."""
        with self._cond:
            if not self._items:
                raise queue.Empty
            head = self._items[0]
            if not isinstance(head, _Output):
                return self._items.popleft()
            taken: List[str] = []
            need = self._piece
            while head.parts and need > 0:
                part = head.parts.popleft()
                if len(part) > need:
                    head.parts.appendleft(part[need:])
                    part = part[:need]
                taken.append(part)
                need -= len(part)
            text = "".join(taken)
            head.size -= len(text)
            if not head.parts:
                self._items.popleft()
            self._pending_output -= len(text)
            self._cond.notify_all()
            return DebugEvent(type="output", stream=head.stream, text=text)

    def wait_for_room(self, timeout: float) -> bool:
        """Block up to ``timeout`` seconds until pending output is under the cap."""
        with self._cond:
            return self._cond.wait_for(lambda: self._pending_output < self._limit, timeout)

    def drop_output(self) -> None:
        """Discard output not yet handed out; control events stay in order."""
        with self._cond:
            self._items = deque(i for i in self._items if not isinstance(i, _Output))
            self._pending_output = 0
            self._cond.notify_all()

    def qsize(self) -> int:
        with self._cond:
            return len(self._items)

    @property
    def pending_output(self) -> int:
        with self._cond:
            return self._pending_output

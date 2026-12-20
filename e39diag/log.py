"""Timestamped log of every byte sent to and received from the car."""

from __future__ import annotations

import threading
import time
from collections import deque
from pathlib import Path
from typing import TextIO


KEEP = 20_000  # lines kept in memory, several minutes of live values


class CommLog:
    def __init__(self, path: Path | None = None, echo_to: TextIO | None = None):
        self.path = path
        self._file = open(path, "w", encoding="utf-8") if path else None
        self._echo_to = echo_to
        self._t0 = time.perf_counter()
        self._recent: deque[str] = deque(maxlen=KEEP)
        self._count = 0
        self._lock = threading.Lock()

    def _write(self, kind: str, text: str) -> None:
        line = f"{(time.perf_counter() - self._t0) * 1000:9.1f} ms  {kind}  {text}"
        with self._lock:
            self._recent.append(line)
            self._count += 1
        if self._file:
            self._file.write(line + "\n")
            self._file.flush()
        if self._echo_to:
            print(line, file=self._echo_to)

    def tx(self, data: bytes) -> None:
        self._write("TX", data.hex(" "))

    def rx(self, data: bytes) -> None:
        self._write("RX", data.hex(" "))

    def note(self, text: str) -> None:
        self._write("--", text)

    def mark(self) -> int:
        """A position for recent(since=...)."""
        with self._lock:
            return self._count

    def recent(self, since: int = 0) -> str:
        """The last lines, also when nothing is written to a file."""
        with self._lock:
            skip = max(0, since - (self._count - len(self._recent)))
            return "\n".join(list(self._recent)[skip:])

    def close(self) -> None:
        if self._file:
            self._file.close()
            self._file = None

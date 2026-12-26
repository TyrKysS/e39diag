"""Keeps the computer awake while the app runs, so a recording of a drive is not cut short.

Only sleep from inactivity is prevented; closing the lid still puts a laptop to sleep.
"""

from __future__ import annotations

import os
import subprocess
import sys
from contextlib import contextmanager

ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001


def _command(platform: str, pid: int) -> list[str] | None:
    """The system's own tool; it ends together with the app, even when the app is killed."""
    if platform == "darwin":
        return ["caffeinate", "-i", "-w", str(pid)]
    if platform.startswith("linux"):
        return ["systemd-inhibit", "--what=idle:sleep", "--who=e39diag", "--why=Reading the car",
                "tail", f"--pid={pid}", "-f", "/dev/null"]
    return None


def _windows(flags: int) -> None:
    import ctypes
    ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(flags))


@contextmanager
def keep_awake(platform: str = sys.platform):
    """Without the tool the app works as usual, the computer may just fall asleep."""
    process = None
    if platform == "win32":
        _windows(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
    elif command := _command(platform, os.getpid()):
        try:
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL)
        except OSError:
            pass
    try:
        yield
    finally:
        if platform == "win32":
            _windows(ES_CONTINUOUS)
        if process:
            process.terminate()
            process.wait()

"""The language the computer is set to. The app has texts in English and Czech."""

from __future__ import annotations

import os
import re
import subprocess
import sys

WINDOWS_CZECH = 0x05  # the primary language is in the low 10 bits of a Windows language number


def _system() -> str:
    """The first preferred language, such as cs-CZ, or an empty text."""
    if sys.platform == "darwin":  # LANG depends on the terminal there, not on the system
        out = subprocess.run(["/usr/bin/defaults", "read", "-g", "AppleLanguages"], capture_output=True, text=True, timeout=2)
        found = re.search(r"[A-Za-z][\w-]+", out.stdout)
        return found[0] if found else ""
    if sys.platform == "win32":
        import ctypes
        return "cs" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == WINDOWS_CZECH else "en"
    return next((v for n in ("LC_ALL", "LC_MESSAGES", "LANG") if (v := os.environ.get(n))), "")


def detect() -> str:
    """cs on a computer set to Czech, otherwise en."""
    try:
        return "cs" if re.match(r"cs\b|cs_", _system().lower()) else "en"
    except (OSError, subprocess.SubprocessError):
        return "en"

"""The app starts in the language of the computer, and in English when that is not Czech."""

import subprocess
import sys
from types import SimpleNamespace

import pytest

from e39diag import language


@pytest.mark.parametrize("answer, expected", [
    ('(\n    "en-GB",\n    "cs-CZ"\n)\n', "en"), ('(\n    "cs-CZ",\n    "en-GB"\n)\n', "cs"), ("(\n    cs\n)\n", "cs"),
    ('(\n    "de-DE"\n)\n', "en"), ('(\n    "csb-PL"\n)\n', "en"), ("", "en"),
])
def test_mac(monkeypatch, answer, expected):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(language.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=answer))
    assert language.detect() == expected


@pytest.mark.parametrize("values, expected", [
    ({"LANG": "cs_CZ.UTF-8"}, "cs"), ({"LANG": "en_US.UTF-8"}, "en"), ({"LANG": "cs_CZ.UTF-8", "LC_ALL": "C"}, "en"), ({}, "en"),
])
def test_linux(monkeypatch, values, expected):
    monkeypatch.setattr(sys, "platform", "linux")
    for n in ("LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(n, raising=False)
    for n, v in values.items():
        monkeypatch.setenv(n, v)
    assert language.detect() == expected


@pytest.mark.parametrize("number, expected", [(0x0405, "cs"), (0x0409, "en"), (0x041B, "en")])  # Czech, English, Slovak
def test_windows(monkeypatch, number, expected):
    import ctypes
    monkeypatch.setattr(sys, "platform", "win32")
    kernel = SimpleNamespace(GetUserDefaultUILanguage=lambda: number)
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(kernel32=kernel), raising=False)
    assert language.detect() == expected


def test_english_when_the_system_does_not_answer(monkeypatch):
    def fail(*a, **k):
        raise subprocess.TimeoutExpired("defaults", 2)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(language.subprocess, "run", fail)
    assert language.detect() == "en"


def test_this_computer():
    assert language.detect() in ("en", "cs")

"""The computer stays awake while the app runs, on every system."""

import subprocess

import pytest

from e39diag import awake


@pytest.mark.parametrize("platform, tool", [("darwin", "caffeinate"), ("linux", "systemd-inhibit")])
def test_the_tool_of_the_system_runs_meanwhile(monkeypatch, platform, tool):
    events = []

    class Process:
        def __init__(self, command, **_):
            events.append(command[0])

        def terminate(self):
            events.append("terminate")

        def wait(self):
            events.append("wait")

    monkeypatch.setattr(subprocess, "Popen", Process)
    with awake.keep_awake(platform):
        assert events == [tool]
    assert events == [tool, "terminate", "wait"]


def test_windows_is_told_directly(monkeypatch):
    flags = []
    monkeypatch.setattr(awake, "_windows", flags.append)
    with pytest.raises(KeyboardInterrupt), awake.keep_awake("win32"):
        assert flags == [0x80000001]
        raise KeyboardInterrupt
    assert flags == [0x80000001, 0x80000000]


def test_a_missing_tool_does_not_stop_the_app(monkeypatch):
    def missing(*_, **__):
        raise FileNotFoundError
    monkeypatch.setattr(subprocess, "Popen", missing)
    with awake.keep_awake("linux"):
        pass

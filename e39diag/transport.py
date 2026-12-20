"""Byte transport to the car: a real K+DCAN cable (pyserial) or a simulator.

The K-line is a single wire shared by sending and receiving, so the cable
reads back every byte we send ("echo"). The transport removes that echo, so
the protocol layers above only ever see bytes that came from the ECU.
"""

from __future__ import annotations

import time
from typing import Protocol

from .log import CommLog

PARITY_NONE = "N"
PARITY_EVEN = "E"


class TransportError(Exception):
    pass


def explain_open_error(e: Exception) -> str:
    """Why a serial port could not be opened, in words the app can translate."""
    text = str(e).lower()
    # Windows: pyserial quotes a PermissionError whose text is in the language of the system
    if "busy" in text or "permissionerror(" in text or "exclusively lock" in text:
        return "the cable is used by another program"
    if "permission denied" in text:  # Linux: the user is not in the dialout group
        return "no permission to use the cable"
    return f"the cable could not be opened: {e}"


class Transport(Protocol):
    echo_seen: bool | None

    def configure(self, baud: int, parity: str) -> None: ...
    def set_lines(self, dtr: bool, rts: bool) -> None: ...
    def write(self, data: bytes, byte_gap: float = 0.0) -> None: ...
    def read(self, n: int, timeout: float) -> bytes: ...
    def flush_input(self) -> None: ...
    def fast_init(self, method: str = "break") -> None: ...
    def close(self) -> None: ...


def byte_time(baud: int) -> float:
    """Seconds needed to send one byte (start + 8 data + parity + stop)."""
    return 11.0 / baud


class SerialTransport:
    """A K+DCAN (FTDI FT232R) cable opened through pyserial.

    On macOS use the /dev/cu.usbserial-* device, not /dev/tty.usbserial-*.
    """

    def __init__(self, port: str, log: CommLog | None = None):
        import serial  # imported here so the simulator works without pyserial

        self._serial_mod = serial
        self.log = log or CommLog()
        try:
            self.ser = serial.Serial(
                port=port,
                baudrate=9600,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_EVEN,
                stopbits=serial.STOPBITS_ONE,
                timeout=0.5,
            )
        except (OSError, ValueError) as e:  # SerialException is an OSError
            self.log.note(f"cannot open {port}: {e}")
            raise TransportError(explain_open_error(e)) from e
        self.baud = 9600
        self._pending = b""
        self.echo_seen: bool | None = None
        self.log.note(f"opened {port}")

    def configure(self, baud: int, parity: str) -> None:
        s = self._serial_mod
        self.ser.baudrate = baud
        self.ser.parity = s.PARITY_EVEN if parity == PARITY_EVEN else s.PARITY_NONE
        self.baud = baud
        self._pending = b""
        self.log.note(f"configure {baud} 8{parity}1")

    def set_lines(self, dtr: bool, rts: bool) -> None:
        self.ser.dtr = dtr
        self.ser.rts = rts
        self.log.note(f"lines DTR={int(dtr)} RTS={int(rts)}")

    def flush_input(self) -> None:
        self.ser.reset_input_buffer()
        self._pending = b""

    def write(self, data: bytes, byte_gap: float = 0.0) -> None:
        self.log.tx(data)
        if byte_gap:
            for b in data:
                self.ser.write(bytes([b]))
                self.ser.flush()
                _precise_sleep(byte_gap)
        else:
            self.ser.write(data)
            self.ser.flush()
        self._consume_echo(data)

    def _consume_echo(self, sent: bytes) -> None:
        # Echo bytes arrive while we are still sending; allow generous slack
        # for USB latency (the macOS FTDI driver can buffer up to ~16 ms).
        timeout = 0.08 + len(sent) * byte_time(self.baud) * 2
        got = self._raw_read(len(sent), timeout)
        # A wake-up pulse (fast init) is read back as a 0x00 byte that can
        # arrive late, just before the echo. It is line noise, not ECU data.
        junk = len(got) - len(got.lstrip(b"\x00")) if sent[:1] != b"\x00" else 0
        if junk:
            self.log.note(f"dropped {junk} wake-up byte(s)")
            got = got[junk:] + self._raw_read(junk, timeout)
        if got == sent:
            self.echo_seen = True
            self.log.note(f"echo ok ({len(got)} B)")
            return
        if not got:
            self.echo_seen = False
            self.log.note("no echo")
            return
        # Partial or different bytes: assume no echo and keep them for read().
        self.echo_seen = False
        self.log.note(f"echo mismatch, keeping {got.hex(' ')} as reply data")
        self._pending = got + self._pending

    def _raw_read(self, n: int, timeout: float) -> bytes:
        deadline = time.monotonic() + timeout
        buf = bytearray()
        while len(buf) < n:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            self.ser.timeout = remaining
            chunk = self.ser.read(n - len(buf))
            if chunk:
                buf += chunk
        return bytes(buf)

    def read(self, n: int, timeout: float) -> bytes:
        out = self._pending[:n]
        self._pending = self._pending[n:]
        if len(out) < n:
            out += self._raw_read(n - len(out), timeout)
        if out:
            self.log.rx(out)
        return out

    def fast_init(self, method: str = "break") -> None:
        """ISO 14230 fast init: K-line low 25 ms, high 25 ms, then send."""
        self.log.note(f"fast init ({method})")
        if method == "break":
            self.ser.break_condition = True
            _precise_sleep(0.025)
            self.ser.break_condition = False
            _precise_sleep(0.025)
        elif method == "baud360":
            # 0x00 at 360 Bd = start bit + 8 zero bits = ~25 ms low.
            old_baud, old_parity = self.baud, self.ser.parity
            self.ser.parity = self._serial_mod.PARITY_NONE
            self.ser.baudrate = 360
            self.ser.write(b"\x00")
            self.ser.flush()
            _precise_sleep(0.025)
            self.ser.baudrate = old_baud
            self.ser.parity = old_parity
            self.ser.reset_input_buffer()
        else:
            raise ValueError(f"unknown fast init method {method!r}")
        self._pending = b""

    def close(self) -> None:
        self.ser.close()
        self.log.note("closed")


def _precise_sleep(seconds: float) -> None:
    end = time.perf_counter() + seconds
    if seconds > 0.004:
        time.sleep(seconds - 0.003)
    while time.perf_counter() < end:
        pass


def list_ports() -> list[tuple[str, str, bool]]:
    """Return (device, description, looks_like_ftdi) for every serial port."""
    from serial.tools import list_ports as lp

    result = []
    for p in lp.comports():
        dev = p.device
        # On macOS the call-out device (cu.*) is the right one to open.
        if dev.startswith("/dev/tty.") and dev.replace("/dev/tty.", "/dev/cu.") != dev:
            continue
        ftdi = p.vid == 0x0403 or "usbserial" in dev or "FTDI" in (p.manufacturer or "")
        result.append((dev, p.description or "", ftdi))
    result.sort(key=lambda r: not r[2])
    return result

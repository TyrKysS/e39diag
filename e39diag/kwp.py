"""KWP2000 framing (ISO 14230) as used by BMW on the K-line.

ISO frame:  FMT TGT SRC [LEN] DATA... CS
            FMT = 0x80 | length (length 1..63), or 0x80 followed by a LEN byte
            CS  = sum of all previous bytes, modulo 256

BMW's "KWP2000*" concept (used by the E39 DDE 4.0) runs at 9600 Bd 8E1 without
a wake-up pattern and has its own frame around the same services:

KWP2000*:   0xB8 TGT SRC LEN DATA... XOR
            XOR = XOR of all previous bytes

Confirmed on the car: the DDE ignores requests whose bytes are sent back to
back; it needs a short gap between them (STAR_BYTE_GAP).
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from .ds2 import xor
from .transport import Transport

TESTER = 0xF1
DDE = 0x12

STAR_FMT = 0xB8
STAR_BYTE_GAP = 0.005  # seconds between request bytes
STAR_PAUSE = 0.03  # seconds from a reply to the next request; BMW waits 0.1

NRC_NAMES = {
    0x10: "generalReject",
    0x11: "serviceNotSupported",
    0x12: "subFunctionNotSupported",
    0x21: "busyRepeatRequest",
    0x22: "conditionsNotCorrect",
    0x31: "requestOutOfRange",
    0x33: "securityAccessDenied",
    0x78: "responsePending",
    0x80: "serviceNotSupportedInActiveSession",
}


class KwpError(Exception):
    pass


class KwpTimeout(KwpError):
    pass


class KwpFrameError(KwpError):
    pass


class KwpNegativeResponse(KwpError):
    def __init__(self, service: int, nrc: int):
        self.service, self.nrc = service, nrc
        super().__init__(
            f"negative response to 0x{service:02X}: 0x{nrc:02X} {NRC_NAMES.get(nrc, '')}".strip()
        )


@dataclass
class Frame:
    target: int
    source: int
    data: bytes


def checksum(data: bytes) -> int:
    return sum(data) & 0xFF


def build_frame(target: int, source: int, data: bytes) -> bytes:
    n = len(data)
    if not 1 <= n <= 255:
        raise ValueError("KWP2000 payload must be 1..255 bytes")
    head = bytes([0x80 | n, target, source]) if n <= 63 else bytes([0x80, target, source, n])
    frame = head + data
    return frame + bytes([checksum(frame)])


def build_star_frame(target: int, source: int, data: bytes) -> bytes:
    if not 1 <= len(data) <= 255:
        raise ValueError("KWP2000* payload must be 1..255 bytes")
    frame = bytes([STAR_FMT, target, source, len(data)]) + data
    return frame + bytes([xor(frame)])


def parse_star_frame(raw: bytes) -> Frame:
    if len(raw) < 6 or raw[0] != STAR_FMT or len(raw) != raw[3] + 5:
        raise KwpFrameError(f"bad KWP2000* frame: {raw.hex(' ')}")
    if xor(raw[:-1]) != raw[-1]:
        raise KwpFrameError(f"bad checksum: {raw.hex(' ')}")
    return Frame(target=raw[1], source=raw[2], data=bytes(raw[4:-1]))


def parse_frame(raw: bytes) -> Frame:
    if len(raw) < 5:
        raise KwpFrameError(f"frame too short: {raw.hex(' ')}")
    fmt = raw[0]
    if fmt & 0xC0 != 0x80:
        raise KwpFrameError(f"unexpected format byte 0x{fmt:02X}")
    n = fmt & 0x3F
    start = 3
    if n == 0:
        n, start = raw[3], 4
    if len(raw) != start + n + 1:
        raise KwpFrameError(f"length mismatch: {raw.hex(' ')}")
    if checksum(raw[:-1]) != raw[-1]:
        raise KwpFrameError(f"bad checksum: {raw.hex(' ')}")
    return Frame(target=raw[1], source=raw[2], data=bytes(raw[start:-1]))


def read_frame(t: Transport, timeout: float, star: bool = False) -> bytes:
    """Read one complete frame; timeout applies to the first byte."""
    first = t.read(1, timeout)
    if not first:
        raise KwpTimeout("no reply from ECU")
    inter = 0.1  # max gap between bytes inside one frame (generous)
    head = t.read(2, inter)
    if len(head) < 2:
        raise KwpFrameError(f"truncated header: {(first + head).hex(' ')}")
    raw = first + head
    n = 0 if star else first[0] & 0x3F  # KWP2000* always has a LEN byte
    if first[0] != STAR_FMT if star else first[0] & 0xC0 != 0x80:
        raise KwpFrameError(f"unexpected format byte 0x{first[0]:02X}")
    if n == 0:
        ln = t.read(1, inter)
        if not ln:
            raise KwpFrameError("missing length byte")
        raw += ln
        n = ln[0]
    rest = t.read(n + 1, inter + n * 0.005)
    raw += rest
    if len(rest) < n + 1:
        raise KwpFrameError(f"truncated frame: {raw.hex(' ')}")
    return raw


class KwpClient:
    def __init__(self, t: Transport, target: int = DDE, source: int = TESTER,
                 timeout: float = 1.0, star: bool = False):
        self.star = star
        self.t, self.target, self.source, self.timeout = t, target, source, timeout
        self._last = 0.0

    def request(self, data: bytes, timeout: float | None = None) -> bytes:
        """Send a request and return the positive response payload (SID+0x40 ...)."""
        try:
            return self._request(data, timeout or self.timeout)
        finally:
            self._last = time.monotonic()

    def _request(self, data: bytes, timeout: float) -> bytes:
        if self.star:
            time.sleep(max(0.0, self._last + STAR_PAUSE - time.monotonic()))
            self.t.write(build_star_frame(self.target, self.source, data), STAR_BYTE_GAP)
        else:
            self.t.write(build_frame(self.target, self.source, data))
        parse = parse_star_frame if self.star else parse_frame
        deadline = time.monotonic() + 10.0
        while True:
            frame = parse(read_frame(self.t, timeout, self.star))
            if frame.source != self.target:
                continue  # someone else on the bus
            d = frame.data
            if d[0] == 0x7F and len(d) >= 3 and d[1] == data[0]:
                if d[2] == 0x78 and time.monotonic() < deadline:
                    timeout = 5.0  # ECU asked for more time
                    continue
                raise KwpNegativeResponse(data[0], d[2])
            if d[0] == (data[0] + 0x40) & 0xFF:
                return d
            raise KwpFrameError(f"unexpected reply {d.hex(' ')} to service 0x{data[0]:02X}")

    def start_communication(self) -> bytes:
        """Service 0x81; the reply carries the ECU's key bytes."""
        return self.request(b"\x81")

    def read_ecu_identification(self, option: int = 0x80) -> bytes:
        return self.request(bytes([0x1A, option]))

"""BMW DS2 framing, used by most E39 body and chassis modules (9600 Bd 8E1).

Frame:  ADDR LEN DATA... XOR
        LEN counts the whole frame including ADDR and XOR
        XOR = XOR of all previous bytes
Reply data starts with a status byte: 0xA0 OK, 0xA1 busy, 0xA2 rejected, 0xFF error.
"""

from __future__ import annotations

from functools import reduce

from .transport import Transport

STATUS_OK = 0xA0
STATUS_NAMES = {0xA0: "ok", 0xA1: "busy", 0xA2: "rejected", 0xB0: "parameter error", 0xFF: "error"}


class Ds2Error(Exception):
    pass


class Ds2Timeout(Ds2Error):
    pass


def xor(data: bytes) -> int:
    return reduce(lambda a, b: a ^ b, data, 0)


def build_frame(addr: int, data: bytes) -> bytes:
    frame = bytes([addr, len(data) + 3]) + data
    return frame + bytes([xor(frame)])


def parse_frame(raw: bytes) -> tuple[int, bytes]:
    if len(raw) < 4 or raw[1] != len(raw):
        raise Ds2Error(f"bad DS2 frame: {raw.hex(' ')}")
    if xor(raw[:-1]) != raw[-1]:
        raise Ds2Error(f"bad DS2 checksum: {raw.hex(' ')}")
    return raw[0], bytes(raw[2:-1])


def read_frame(t: Transport, timeout: float) -> bytes:
    head = t.read(2, timeout)
    if not head:
        raise Ds2Timeout("no reply from module")
    if len(head) < 2 or head[1] < 4:
        raise Ds2Error(f"bad DS2 header: {head.hex(' ')}")
    rest = t.read(head[1] - 2, 0.1 + head[1] * 0.005)
    raw = head + rest
    if len(raw) != head[1]:
        raise Ds2Error(f"truncated DS2 frame: {raw.hex(' ')}")
    return raw


class Ds2Client:
    def __init__(self, t: Transport, addr: int, timeout: float = 1.0):
        self.t, self.addr, self.timeout = t, addr, timeout

    def request(self, data: bytes) -> bytes:
        """Send a request; return the reply payload after the status byte."""
        self.t.write(build_frame(self.addr, data))
        addr, payload = parse_frame(read_frame(self.t, self.timeout))
        if addr != self.addr:
            raise Ds2Error(f"reply from 0x{addr:02X}, expected 0x{self.addr:02X}")
        if not payload or payload[0] != STATUS_OK:
            st = payload[0] if payload else -1
            raise Ds2Error(f"module status 0x{st:02X} {STATUS_NAMES.get(st, '')}".strip())
        return payload[1:]

    def ident(self) -> bytes:
        return self.request(b"\x00")

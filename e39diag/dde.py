"""Reading values and faults from the DDE 4.0.

Nothing here changes stored data. The one request that is not a plain read is
the cylinder test, which makes the DDE report its corrections per cylinder.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import kwp
from .defs import Definitions
from .transport import PARITY_EVEN, Transport

# Most addresses sent in one request on the car so far; BMW's own jobs stop at 7 too.
MAX_PER_REQUEST = 7
# The ident names the hardware (two digits) and the diagnosis index (two digits). BMW's
# group file D_0012 assigns these to DDE40KW0, the unit whose values and requests were
# checked on the car. Any other engine would show wrong numbers.
VARIANT = "DDE40KW0"
SUPPORTED = {"53" + index for index in ("03", "04", "05", "10", "11", "12", "13", "14", "15", "16")}


def is_supported(ident: bytes) -> bool:
    """ident: the whole reply to 1A 80."""
    return (ident[9:11] + ident[13:15]).decode("ascii", "replace") in SUPPORTED


class UnsupportedEngine(kwp.KwpError):
    def __init__(self):
        super().__init__("this engine control unit is not supported")


READ_TIMEOUT = 0.4  # a reply normally starts within 50 ms; now and then none comes

# BMW's jobs START_SYSTEMCHECK_ZYL_SEL_MENGENKOR and STOP_SYSTEMCHECK
CYLINDER_TEST_START = b"\x31\x40\x00"
CYLINDER_TEST_STOP = b"\x32\x40\x00"


@dataclass(frozen=True)
class Fault:
    code: str
    status: int

    def describe(self, defs: Definitions) -> dict:
        """The status byte is a bit field of causes, with its own meaning for every code."""
        d = defs.faults.get(self.code)
        causes = []
        for bit in range(8):
            if self.status >> bit & 1:
                text = d.causes[bit] if d else None
                causes.append(text or {"en": f"Unknown cause (bit {bit})",
                                       "cs": f"Neznámá příčina (bit {bit})",
                                       "de": f"Bit {bit}"})
        unknown = {"en": "Unknown fault", "cs": "Neznámá chyba", "de": "Unbekannter Fehlerort"}
        return {"code": self.code, "status": self.status,
                "label": d.label if d else unknown, "causes": causes}


class Dde:
    def __init__(self, t: Transport, defs: Definitions):
        self.t, self.defs = t, defs
        self.client = kwp.KwpClient(t, star=True)
        self.unsupported: set[str] = set()
        self.supported = False  # known after connect()
        self.cylinder_test = False
        self.missed = 0  # requests that had to be repeated

    def connect(self) -> str:
        """Set up the line and return the BMW hardware number."""
        self.t.set_lines(False, False)
        self.t.configure(9600, PARITY_EVEN)
        self.t.flush_input()
        reply = self.client.read_ecu_identification()
        self.supported = is_supported(reply)
        return reply[2:9].decode("ascii", "replace")

    def _check(self) -> None:
        if not self.supported:
            raise UnsupportedEngine

    def _read_raw(self, names: list[str]) -> list[int]:
        addrs = b"".join(self.defs.measurements[n].addr.to_bytes(2, "big") for n in names)
        try:
            reply = self.client.request(b"\x2c\x10" + addrs, READ_TIMEOUT)
        except kwp.KwpTimeout:
            self.missed += 1
            self.t.flush_input()
            reply = self.client.request(b"\x2c\x10" + addrs, READ_TIMEOUT)
        if reply[1:2] != b"\x10" or len(reply) != 2 + len(addrs):
            raise kwp.KwpFrameError(f"unexpected measurement reply: {reply.hex(' ')}")
        return [int.from_bytes(reply[i:i + 2], "big") for i in range(2, len(reply), 2)]

    def read(self, names: list[str]) -> dict[str, float | None]:
        self._check()
        names = [n for n in names if n not in self.unsupported]
        values: dict[str, float | None] = {}
        for i in range(0, len(names), MAX_PER_REQUEST):
            chunk = names[i:i + MAX_PER_REQUEST]
            try:
                raws = self._read_raw(chunk)
            except kwp.KwpNegativeResponse:
                if len(chunk) == 1:
                    self.unsupported.add(chunk[0])
                    continue
                # One bad address rejects the whole request: find it.
                for n in chunk:
                    values.update(self.read([n]))
                continue
            for n, raw in zip(chunk, raws):
                values[n] = self.defs.measurements[n].decode(raw)
        return values

    def set_cylinder_test(self, on: bool) -> None:
        self._check()
        self.client.request(CYLINDER_TEST_START if on else CYLINDER_TEST_STOP)
        self.cylinder_test = on

    def read_faults(self) -> list[Fault]:
        self._check()
        reply = self.client.request(b"\x18\x00\x00\x00")
        if len(reply) < 2 or len(reply) != 2 + 3 * reply[1]:
            raise kwp.KwpFrameError(f"unexpected fault reply: {reply.hex(' ')}")
        return [Fault(reply[i:i + 2].hex().upper(), reply[i + 2])
                for i in range(2, len(reply), 3)]

    def read_fault_detail(self, code: str) -> bytes:
        """Raw reply to service 0x17. Its layout has not been checked on the car yet."""
        return self.client.request(b"\x17" + bytes.fromhex(code))

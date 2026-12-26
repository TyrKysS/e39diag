"""Reads the faults of every control unit in the car, and clears them on request.

What the replies mean is decided in decode.py. The requests go over a link that lets
only known read requests through, so a mistake cannot erase, code or switch anything.

Clearing goes its own way: clear_module sends one of the few fixed requests in CLEAR
and nothing else.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from . import decode, ds2, kwp
from .dde import VARIANT as DDE_VARIANT, is_supported
from .defs import Definitions
from .transport import PARITY_EVEN, Transport


class UnitError(Exception):
    """The unit answered, but not with what was asked for."""


class NoAnswer(Exception):
    pass


NOT_SUPPORTED = "this version of the unit is not supported"


@dataclass(frozen=True)
class Module:
    addr: int
    en: str
    cs: str


# Units an E39 can have, the important ones first. Most cars have only some of them.
MODULES = [
    Module(kwp.DDE, "Engine", "Motor"),
    Module(0x56, "ABS / DSC", "ABS / DSC"),
    Module(0xA4, "Airbag", "Airbag"),
    Module(0x80, "Instrument cluster", "Přístrojový štít"),
    Module(0xD0, "Lights", "Světla"),
    Module(0x44, "Immobiliser (EWS)", "Imobilizér (EWS)"),
    Module(0x00, "Body electronics", "Karosérie a zamykání"),
    Module(0x5B, "Climate control", "Klimatizace"),
    Module(0x57, "Steering angle sensor", "Snímač natočení volantu"),
    Module(0xAC, "Air suspension", "Vzduchové pérování"),
    Module(0x60, "Parking sensors", "Parkovací senzory"),
    Module(0xE8, "Rain and light sensor", "Dešťový a světelný senzor"),
    Module(0x50, "Steering wheel buttons", "Tlačítka na volantu"),
    Module(0x72, "Seat memory", "Paměť sedadla"),
    Module(0x70, "Tyre pressure", "Tlak v pneumatikách"),
    Module(0x68, "Radio", "Rádio"),
    Module(0xF0, "On-board monitor", "Palubní monitor"),
    Module(0x3B, "Monitor graphics", "Grafika monitoru"),
    Module(0x7F, "Navigation", "Navigace"),
    Module(0x6A, "Audio amplifier (DSP)", "Zesilovač (DSP)"),
    Module(0xC8, "Telephone", "Telefon"),
    Module(0xED, "TV tuner", "TV tuner"),
]


# Every E39 has these. If one stays quiet, the reading failed; it is not "not fitted".
ALWAYS_FITTED = {kwp.DDE, 0x56, 0xA4, 0x80, 0xD0, 0x44, 0x00}

# Seconds to wait for a reply, before the next request and between the bytes of one. These are
# the times BMW's programs use for the units; the others get the defaults of CarLink.
LINES = {kwp.DDE: (2.0, 0.1, 0.004), 0x56: (1.0, 0.045, 0.0), 0xA4: (1.0, 0.025, 0.002), 0x80: (0.5, 0.035, 0.0)}


class Blocked(UnitError):
    pass


# DS2: ident, fault memory, extended ident. KWP2000*: faults, fault detail, ident.
DS2_READS = {0x00, 0x04, 0x53}
KWP_READS = {0x18, 0x17, 0x1A}
# Live values, by unit: the status reads of the DSC, of the steering angle sensor and of the climate control.
LIVE_READS = {0x56: {b"\x0b\x00", b"\x0b\x01", b"\x0b\x02"}, 0x57: {b"\x1b\x01"},
              0x5B: {b"\x0b\x01", b"\x0b\x02", b"\x0b\x04", b"\x0b\x06"}}
# On the car the first byte of a request sometimes arrives damaged. Another try helps then,
# while a unit that stays silent is mostly not fitted and would only slow the scan down.
TRIES_SILENT, TRIES_GARBLED = 2, 4


def check_request(request: bytes, addr: int) -> None:
    """Raise Blocked unless the request only reads, and from the expected unit."""
    ok = False
    if request[:1] == bytes([kwp.STAR_FMT]):
        ok = (len(request) >= 5 and request[1] == addr and request[3] == len(request) - 4
              and request[4] in KWP_READS)
    elif len(request) >= 3:
        ok = (request[0] == addr and request[1] == len(request) + 1
              and (request[2] in DS2_READS or request[2:] in LIVE_READS.get(addr, ())))
    if not ok:
        raise Blocked(f"request {request.hex(' ')} is not on the read-only list")


class CarLink:
    """Carries read requests to one control unit."""

    def __init__(self, t: Transport, addr: int):
        self.t, self.addr = t, addr
        self.timeout, self.pause, self.byte_gap = 0.5, 0.025, 0.0
        self.log: list[dict[str, str]] = []
        self._last = time.monotonic()  # the previous unit has only just finished talking

    def use_own_times(self) -> None:
        """Switch to the times of this unit, once it is known to be there."""
        self.timeout, self.pause, self.byte_gap = LINES.get(self.addr, (self.timeout, self.pause, self.byte_gap))

    def ask(self, data: bytes) -> bytes:
        """Send one request; returns the data of the reply, for DS2 without the status byte."""
        if self.addr == kwp.DDE:
            reply = self.transmit(bytes([kwp.STAR_FMT, self.addr, kwp.TESTER, len(data)]) + data)[4:-1]
            ok = reply[:1] == bytes([data[0] + 0x40])
        else:
            reply = self.transmit(bytes([self.addr, len(data) + 3]) + data)[2:-1]
            ok = reply[:1] == bytes([ds2.STATUS_OK])
            reply = reply[1:]
        if not ok:
            raise UnitError("the unit refused the request")
        return reply

    def transmit(self, request: bytes) -> bytes:
        """The whole request without its checksum -> the whole reply."""
        check_request(request, self.addr)
        for attempt in range(1, TRIES_GARBLED + 1):
            try:
                return self._exchange(request)
            except NoAnswer as e:
                self.log.append({"tx": request.hex(" "), "rx": "", "error": str(e)})
                silent = isinstance(e.__cause__, (ds2.Ds2Timeout, kwp.KwpTimeout))
                if attempt >= (TRIES_SILENT if silent else TRIES_GARBLED):
                    raise
        raise AssertionError

    def _exchange(self, request: bytes) -> bytes:
        star = request[0] == kwp.STAR_FMT
        time.sleep(max(0.0, self._last + self.pause - time.monotonic()))
        self.t.flush_input()
        self.t.write(request + bytes([ds2.xor(request)]),
                     max(self.byte_gap, kwp.STAR_BYTE_GAP) if star else self.byte_gap)
        try:
            if star:
                raw = kwp.read_frame(self.t, self.timeout, star=True)
                sender = kwp.parse_star_frame(raw).source
            else:
                raw = ds2.read_frame(self.t, self.timeout)
                sender = ds2.parse_frame(raw)[0]
        except (ds2.Ds2Error, kwp.KwpError) as e:
            raise NoAnswer(str(e)) from e
        finally:
            self._last = time.monotonic()
        if sender != self.addr:
            raise NoAnswer(f"reply from 0x{sender:02X}, expected 0x{self.addr:02X}")
        self.log.append({"tx": request.hex(" "), "rx": raw.hex(" ")})
        return raw


# -- clearing ----------------------------------------------------------------

# What BMW's programs send to clear the units found in this car. The airbag is left
# out on purpose. The lights keep their faults in blocks; these four are the ones shown.
CLEAR: dict[int, list[bytes]] = {
    kwp.DDE: [b"\x14\x00\x00"],
    **{addr: [b"\x05"] for addr in (0x56, 0x80, 0x44, 0x00, 0x5B, 0x57)},
    0xD0: [bytes([0x05, block]) for block in (1, 2, 3, 4)],
}
# The versions of the units these requests were checked for, against EDIABAS.
CLEAR_VARIANTS = {kwp.DDE: DDE_VARIANT, 0x56: "DSC57", 0x80: "KOMBI39C", 0xD0: "LCM_III", 0x44: "EWS3",
                  0x00: "ZKE3", 0x5B: "IHKA39_5", 0x57: "LWS5_1B"}
CLEAR_TIMEOUT = 3.0  # erasing takes a unit longer than answering


def clear_module(t: Transport, addr: int, variant: str) -> str:
    """Clear the stored faults of one unit. Returns what went wrong, or an empty string."""
    if addr not in CLEAR:
        raise Blocked(f"unit 0x{addr:02X} must not be cleared")
    if CLEAR_VARIANTS[addr] != variant:
        return "this version of the unit cannot be cleared"
    if addr == kwp.DDE:
        client = kwp.KwpClient(t, star=True, timeout=CLEAR_TIMEOUT)
    else:
        client = ds2.Ds2Client(t, addr, timeout=CLEAR_TIMEOUT)
    try:
        for request in CLEAR[addr]:
            time.sleep(0.1)
            t.flush_input()
            client.request(request)
    except (ds2.Ds2Error, kwp.KwpError) as e:
        return str(e)
    return ""


# -- reading ------------------------------------------------------------------

@dataclass
class Report:
    module: Module
    state: str = "silent"  # ok, silent (not fitted or no reply), failed
    variant: str = ""
    faults: list[dict] = field(default_factory=list)
    error: str = ""
    log: list[dict[str, str]] = field(default_factory=list)

    def as_dict(self) -> dict:
        m = self.module
        return {"addr": f"{m.addr:02X}", "name": {"en": m.en, "cs": m.cs}, "state": self.state,
                "variant": self.variant, "faults": self.faults, "error": self.error, "log": self.log}


def is_present(link: CarLink) -> bytes:
    """The reply to an ident request, without its status byte. Raises NoAnswer if the unit stays silent."""
    rounds = 3 if link.addr in ALWAYS_FITTED else 1
    for i in range(rounds):
        try:
            return link.transmit(bytes([link.addr, 4, 0]))[3:-1]
        except NoAnswer:
            if i == rounds - 1:
                raise
            time.sleep(0.3)
    raise AssertionError


def read_variant(link: CarLink) -> str:
    """The version of the unit, or an empty string when it is not a known one."""
    ident = is_present(link)
    link.use_own_times()
    extended = b""
    if link.addr == decode.DSC:
        try:
            extended = link.ask(b"\x53")
        except (NoAnswer, UnitError):
            pass  # the version stays unknown
    return decode.variant(link.addr, ident, extended)


def identify(t: Transport, addr: int) -> str:
    return read_variant(CarLink(t, addr))


def scan_module(t: Transport, module: Module, defs: Definitions) -> Report:
    report = Report(module)
    link = CarLink(t, module.addr)
    report.log = link.log
    try:
        if module.addr == kwp.DDE:
            if not is_supported(link.ask(b"\x1a\x80")):
                raise UnitError("this engine control unit is not supported")
            link.use_own_times()
            report.variant = DDE_VARIANT
        else:
            report.variant = read_variant(link)
            report.state = "failed"  # it is there; anything that goes wrong from here on is a failure
            if not report.variant:
                raise UnitError(NOT_SUPPORTED)
        report.faults = decode.read_faults(report.variant, link.ask, defs)
        report.state = "ok"
    except NoAnswer as e:
        if module.addr in ALWAYS_FITTED:
            report.state = "failed"
        report.error = "" if report.state == "silent" else str(e)
    except (UnitError, ValueError) as e:
        report.state, report.error = "failed", str(e)
    return report


def scan(t: Transport, defs: Definitions, progress: Callable[[int, Module], None] = lambda done, module: None,
         only: set[int] | None = None) -> list[Report]:
    t.configure(9600, PARITY_EVEN)
    reports = []
    for i, module in enumerate(MODULES):
        if only is not None and module.addr not in only:
            continue
        progress(i, module)
        reports.append(scan_module(t, module, defs))
    return reports

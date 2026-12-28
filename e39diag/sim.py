"""In-memory stand-in for the car, used for development and tests.

The simulated DDE only answers when the line is configured the way its
concept expects, like the real ECU, so probe fallbacks can be tested.
Every answer it gives is invented: nothing here comes from a real car.
"""

from __future__ import annotations

import math
import time

from . import ds2
from .defs import Definitions
from .kwp import (DDE, STAR_BYTE_GAP, TESTER, KwpFrameError, build_frame, build_star_frame, parse_frame,
                  parse_star_frame)
from .log import CommLog
from .transport import PARITY_EVEN, PARITY_NONE

# Concept -> (baud, parity, needs fast init)
CONCEPTS = {
    "kwp2000star": (9600, PARITY_EVEN, False),
    "kwp2000": (10400, PARITY_NONE, True),
}

FAKE_IDENT = bytes([0x5A, 0x80]) + b"SIM0000" + b"53" + b"01" + b"16" + b"SIMULATED DDE"

# Same two faults (code + cause bits) the car reported on 2026-12-20.
FAULTS = bytes.fromhex("350580 040420")

# Other control units: address -> {request data: reply data after the status byte}.
# The idents of 80, D0, 44, 56, 5B and 00 were sent by the car; every fault here is invented.
MODULES = {
    0x56: {"00": "06 75 89 71 55 10 16 3c 06 01 08 03 18",
           "53": "00 00 00 00 00 02 46 46 00 00 00 00", "04 01": "01 21 01 02 00 00 00"},
    0xA4: {"00": "00 00 00 00 29 37 29 40 00 00 97 c1 e0", "04 00": "00"},
    0x80: {"00": "f6 91 49 14 19 07 36 12 37 02 10 18 05 42", "04 01": "01 ce 04 02"},
    0xD0: {"00": "06 90 84 66 02 18 13 00 24 01 09 42", "04 00": "01", "04 01": "01 79 41",
           "04 02": "00", "04 03": "00", "04 04": "00"},
    0x44: {"00": "86 90 56 66 03 81 81 07 34 02 02 08", "04 00": "00", "04 01": "00"},
    0x5B: {"00": "86 91 66 41 60 03 50 10 36 02 21 63", "04 01": "00"},
    0x00: {"00": "86 92 21 52 21 05 22 e9 36 02 03 24", "00 00": "86 92 21 52 21 05 22 e9 36 02 03 24", "04 00": "00",
           "08 00": "00 00 03" + " 00" * 29},  # coded as an E39 Touring
    0x60: {"00": "00 24 01 7f 2c 23 00 25 3f 03 2b 60 00"},  # answers, but not to fault requests
    0x57: {"00": "06 76 02 32 04 01 30 60 33 02 02 04", "04 01": "00"},
}
T0 = time.monotonic()


def chassis(t: float) -> dict[str, float]:
    """An invented drive: about 30 km/h, the wheel turned left and right every 16 seconds."""
    w = 2 * math.pi / 16
    angle, rate = 90 * math.sin(w * t), 90 * w * math.cos(w * t)
    speed = 30 + 3 * math.sin(t / 5)
    yaw = speed / 3.6 * math.radians(angle / 16) / 2.9 * 180 / math.pi  # 16:1 steering, 2.9 m wheelbase
    return {"angle": angle, "rate": rate, "speed": speed, "yaw": yaw, "lateral": math.radians(yaw) * speed / 3.6,
            "pressure": max(0.0, 12 * math.sin(t / 3)), "brake": math.sin(t / 3) > 0.3}


def chassis_reply(addr: int, data: bytes) -> str | None:
    """Replies laid out the way decode.py reads them."""
    if (addr, data) not in ((0x56, b"\x0b\x00"), (0x56, b"\x0b\x01"), (0x56, b"\x0b\x02"), (0x57, b"\x1b\x01")):
        return None
    c = chassis(time.monotonic() - T0)
    le = lambda v, k: (round(v / k) & 0xFFFF).to_bytes(2, "little")  # noqa: E731
    be = lambda v, k: (round(v / k) & 0xFFFF).to_bytes(2, "big")  # noqa: E731
    if addr == 0x57:
        return (be(c["angle"], 45 / 1024) + be(c["rate"], 45 / 1024) + be(c["speed"], 1 / 16) + b"\x00\x0a").hex(" ")
    if data == b"\x0b\x00":
        inner = c["yaw"] / 100  # the outer wheels turn faster
        wheels = [c["speed"] * (1 + s * inner) for s in (-1, 1, 1, -1)]  # rear left, front right, rear right, front left
        return (b"\x00\x00" + b"".join(le(w, 1 / 16) for w in wheels)).hex(" ")
    if data == b"\x0b\x01":
        # the DSC sends the steering angle as sign and size, where -1 step is 0x8000
        steps = round(abs(c["angle"]) / 0.04375)
        angle = steps if c["angle"] >= 0 else 0x8000 | max(steps - 1, 0)
        return (b"\x00\x00" + angle.to_bytes(2, "little") + le(c["yaw"], 0.1358) + le(c["pressure"], 0.3255)
                + bytes([round(c["lateral"] / 0.192) & 0xFF, 0, 196 if c["brake"] else 0, 197, 255])).hex(" ")
    # the pedal switch reads 1 at rest, the valve relay is on
    return (b"\x02\x00" + bytes([0x10 if c["brake"] else 0x18, 0x01 if c["brake"] else 0, 0, 0, 0, 0])).hex(" ")


def heating(t: float) -> dict[str, float]:
    """An invented cold start: the coolant warms up within two minutes and the heater cores follow it."""
    coolant = 10 + 78 * min(1.0, t / 120)
    core_set = 60 + 5 * math.sin(t / 20)
    return {"coolant": coolant, "core_l": min(coolant - 4, core_set), "core_r": min(coolant - 5, core_set - 2),
            "core_set_l": core_set, "core_set_r": core_set - 2, "inside": 5 + 17 * min(1.0, t / 180), "outside": 3.0,
            "blower": 3.0, "supply": 13.8, "auc": 2.4, "set_l": 22.0, "set_r": 22.0, "demand_l": 60.0, "demand_r": 58.0,
            "valve": math.sin(t / 4) > 0, "pump": True,
            "flaps": [10, 100, 80, 40, 20, 100]}


FAULTY = ("flow", "control", "flaps")  # invented faults of the heating that depend on the revs
CYCLE, FASTER, SLOWER = 60, 25, 50  # seconds; the revs are high between the last two of every cycle


def faulty_drive(t: float, fault: str) -> tuple[dict[str, float], dict[str, float]]:
    """A warm car on a motorway, as (engine, heating). At high revs its heating fails in one of the ways above."""
    phase = t % CYCLE
    fast = ramp(phase, FASTER, 2) - ramp(phase, SLOWER, 2)
    rpm = 1800 + 1100 * fast + 6 * math.sin(t * 5)
    # the cores need some seconds to cool down and a little less to warm up again
    lost = 0.0
    if phase >= FASTER:
        lost = 1 - math.exp(-(min(phase, SLOWER) - FASTER) / 5)
        if phase > SLOWER:
            lost *= math.exp(-(phase - SLOWER) / 3)
    car = engine(1000) | {"dzmNmit": rpm, "fgmFGAKT": rpm / 27, "mrmPWGfi": 25 + 10 * fast, "anmWTF": 89.0,
                          "anmVDF": 3.4 - 0.0004 * (rpm - 760)}
    heat = heating(1000) | {"coolant": 88.0, "core_l": 62.0, "core_r": 60.0, "core_set_l": 62.0, "core_set_r": 60.0,
                            "demand_l": 55.0, "demand_r": 55.0, "valve": t % 4 < 2}
    if fault == "flaps":  # the cores stay hot, the air goes another way
        return car, heat | {"flaps": [10, 100, 80 - 70 * fast, 40, 20, 100]}
    heat |= {"core_l": 62 - 32 * lost, "core_r": 60 - 31 * lost}
    if fault == "flow":  # the unit asks for more heat, but none comes
        return car, heat | {"demand_l": 55 + 45 * lost, "demand_r": 55 + 45 * lost}
    return car, heat | {"demand_l": 55 - 50 * fast, "demand_r": 55 - 50 * fast, "valve": fast > 0.5 or heat["valve"]}


def heating_reply(data: bytes, h: dict[str, float] | None = None) -> str | None:
    """Laid out the way decode.py reads it."""
    h = h or heating(time.monotonic() - T0)
    byte = lambda v: min(255, max(0, round(v)))  # noqa: E731
    core, room, out = (lambda c: byte((c - 5) * 2)), (lambda c: byte((c - 10) * 6)), (lambda c: byte((c + 45) * 3))
    demand = lambda p: byte((p + 27) * 255 / 127)  # noqa: E731
    if data == b"\x0b\x01":
        reply = {0: byte(h["blower"] * 51), 1: room(h["inside"]), 3: byte(h["auc"] * 51), 4: core(h["core_r"]),
                 9: byte(h["supply"] * 10), 12: core(h["core_l"]), 16: out(h["outside"]), 17: byte(h["coolant"])}
        size = 18
    elif data == b"\x0b\x02":
        reply = {0: room(h["set_l"]), 1: room(h["set_r"]), 7: demand(h["demand_l"]), 8: demand(h["demand_r"]),
                 16: core(h["core_set_l"]), 17: core(h["core_set_r"])}
        size = 28
    elif data == b"\x0b\x04":
        reply, size = {1: 0x08, 2: 0x10 * h["pump"] | 0x60 * h["valve"]}, 3
    elif data == b"\x0b\x06":
        reply, size = {i: byte(p * 2.55) for i, p in enumerate(h["flaps"])}, 6
    else:
        return None
    return bytes(reply.get(i, 0) for i in range(size)).hex(" ")


def module_reply(raw: bytes, cleared: set[int], heat: dict[str, float] | None = None) -> bytes:
    try:
        addr, data = ds2.parse_frame(raw)
    except ds2.Ds2Error:
        return b""
    if addr not in MODULES:
        return b""
    reply = chassis_reply(addr, data) or (addr == 0x5B and heating_reply(data, heat)) or MODULES[addr].get(data.hex(" "))
    if addr in (0x80, 0x5B, 0x00, 0xD0) and data[:1] in (b"\x07", b"\x0c", b"\x30", b"\x9e", b"\x9f"):
        reply = ""  # component test
    if data[:1] == b"\x05":
        cleared.add(addr)
        reply = ""
    elif addr in cleared and data[:1] == b"\x04" and reply:
        reply = "00"
    return ds2.build_frame(addr, b"\xff" if reply is None else b"\xa0" + bytes.fromhex(reply))


START_AT, CRANKING = 2.0, 1.5  # seconds


def ramp(t: float, start: float, length: float) -> float:
    """0 before start, 1 after start + length, smooth in between."""
    x = min(1.0, max(0.0, (t - start) / length))
    return x * x * (3 - 2 * x)


def engine(t: float) -> dict[str, float]:
    """An invented drive: the engine is started, idles, then the car pulls away with full throttle every 20 seconds."""
    phase = t % 20
    pedal = 100 * (ramp(phase, 7, 1) - ramp(phase, 14, 1))
    load = 100 * (ramp(phase, 7.5, 2.5) - ramp(phase, 14, 2.5))  # turbo and revs lag the pedal
    rpm = 760 + 27 * load + 6 * math.sin(t * 5)
    if t < START_AT + CRANKING:
        rpm = 0 if t < START_AT else 240
    values = {
        "dzmNmit": rpm, "mrmPWGfi": pedal, "mrmM_EAKT": 7 + pedal * 0.4,
        "ldmP_Lsoll": 1010 + 11.5 * pedal, "ldmP_Llin": 985 + 11 * load + 5 * math.sin(t * 3),
        "zumPQsoll": 290 + 10.6 * pedal, "anmVDF": 4.0 - 0.002 * load,
        "anmKDF": (288 + 10.5 * load + 6 * math.sin(t * 7)) * ramp(t, START_AT, 0.8),
        "armM_Lsoll": 340 + 5 * pedal, "armM_List": 420 + 4.6 * load + 4 * math.sin(t * 4),
        "anmWTF": 88 - 70 * math.exp(-t / 60), "anmLTF": 24, "camT_UMG": 8,
        "anmUBT": 14.1 + 0.05 * math.sin(t), "fgmFGAKT": load, "fbmBSTZ_UB": 1234.5,
    }
    for i, base in enumerate((0.4, -0.7, 0.2, 1.6, -1.1, -0.4), start=1):
        values[f"dzmzMk{i}"] = base + 0.12 * math.sin(t * 2 + i)
    return values


class SimDde:
    def __init__(self, concept: str = "kwp2000star", pending_once: bool = False,
                 defs: Definitions | None = None, fault: str | None = None):
        self.fault = fault  # one of FAULTY: a drive with that fault instead of the usual one
        self.by_addr = {m.addr: m for m in defs.measurements.values()} if defs else {}
        self.star = concept == "kwp2000star"
        self.t0 = time.monotonic()
        self.baud, self.parity, self.needs_init = CONCEPTS[concept]
        self.parse = parse_star_frame if self.star else parse_frame
        self.build = build_star_frame if self.star else build_frame
        self.awake = not self.needs_init
        self.pending_once = pending_once
        self.cylinder_test = False
        self.faults = FAULTS
        self.ident = FAKE_IDENT

    def handle(self, raw: bytes, baud: int, parity: str, byte_gap: float = 0.0) -> bytes:
        if self.star and byte_gap < STAR_BYTE_GAP:
            return b""  # the real DDE ignores bytes sent back to back
        if (baud, parity) != (self.baud, self.parity) or not self.awake:
            return b""
        try:
            frame = self.parse(raw)
        except KwpFrameError:
            return b""
        if frame.target != DDE:
            return b""
        sid = frame.data[0]
        replies = []
        if self.pending_once:
            self.pending_once = False
            replies.append(bytes([0x7F, sid, 0x78]))
        if sid == 0x81:
            replies.append(bytes([0xC1, 0xEF, 0x8F]))
        elif sid == 0x1A:
            replies.append(self.ident)
        elif sid == 0x18:
            replies.append(bytes([0x58, len(self.faults) // 3]) + self.faults)
        elif frame.data == b"\x14\x00\x00":  # the glow fault is real, so it comes straight back
            self.faults = FAULTS[:3]
            replies.append(b"\x54\x00\x00")
        elif sid == 0x17:  # detail: code, counter, how often, state, 3 x (causes, conditions)
            glow = frame.data[1:3] == b"\x35\x05"
            stored = (b"\x80" if glow else b"\x20") + bytes.fromhex("20 78 18 50 59 10")
            replies.append(b"\x57\x01" + frame.data[1:3] + bytes([40, 3, 4 if glow else 0])
                           + stored * 3)
        elif sid == 0x2C and self.by_addr:
            replies.append(self._measure(frame.data[2:]))
        elif frame.data in (b"\x31\x40\x00", b"\x32\x40\x00"):
            self.cylinder_test = sid == 0x31
            replies.append(bytes([sid + 0x40]) + frame.data[1:])
        elif sid == 0x3E:
            replies.append(b"\x7E")
        else:
            replies.append(bytes([0x7F, sid, 0x11]))
        return b"".join(self.build(TESTER, DDE, r) for r in replies)

    def _measure(self, addrs: bytes) -> bytes:
        t = time.monotonic() - self.t0
        now = faulty_drive(t, self.fault)[0] if self.fault else engine(t)
        if not self.cylinder_test:  # like the car: zeros until the test is started
            now |= {f"dzmzMk{i}": 0 for i in range(1, 7)}
        out = b"\x6c\x10"
        for i in range(0, len(addrs), 2):
            m = self.by_addr.get(int.from_bytes(addrs[i:i + 2], "big"))
            if m is None:
                return b"\x7f\x2c\x31"
            # values the invented engine does not model read as "not available"
            raw = m.encode(now[m.name]) if m.name in now else 0x7FFF
            out += raw.to_bytes(2, "big")
        return out

    def wake(self, baud: int) -> None:
        if self.needs_init and baud == self.baud:
            self.awake = True


class SimTransport:
    def __init__(self, ecu: SimDde | None = None, echo: bool = True, log: CommLog | None = None,
                 delay: float = 0.0, modules: bool = False):
        self.delay = delay
        self.modules = modules
        self.ecu = ecu or SimDde()
        self.echo = echo
        self.log = log or CommLog()
        self.baud, self.parity = 9600, PARITY_EVEN
        self._rx = b""
        self.cleared: set[int] = set()
        self.echo_seen: bool | None = None

    def configure(self, baud: int, parity: str) -> None:
        self.baud, self.parity = baud, parity
        self._rx = b""
        self.log.note(f"configure {baud} 8{parity}1 (simulated)")

    def set_lines(self, dtr: bool, rts: bool) -> None:
        self.log.note(f"lines DTR={int(dtr)} RTS={int(rts)} (simulated)")

    def flush_input(self) -> None:
        self._rx = b""

    def write(self, data: bytes, byte_gap: float = 0.0) -> None:
        self.log.tx(data)
        reply = self.ecu.handle(data, self.baud, self.parity, byte_gap)
        if not reply and self.modules and (self.baud, self.parity) == (9600, PARITY_EVEN):
            if self.ecu.fault:
                reply = module_reply(data, self.cleared, faulty_drive(time.monotonic() - self.ecu.t0, self.ecu.fault)[1])
            else:
                reply = module_reply(data, self.cleared)
        if self.delay:
            time.sleep(self.delay)
        if self.echo:
            self.echo_seen = True
            self.log.note(f"echo ok ({len(data)} B)")
        else:
            self.echo_seen = False
        self._rx += reply

    def read(self, n: int, timeout: float) -> bytes:
        out, self._rx = self._rx[:n], self._rx[n:]
        if out:
            self.log.rx(out)
        return out

    def fast_init(self, method: str = "break") -> None:
        self.log.note(f"fast init ({method}, simulated)")
        self.ecu.wake(self.baud)

    def close(self) -> None:
        self.log.note("closed (simulated)")

"""Component test: moves a needle, sounds the gong, runs a flap, and gives control back.

Every request below is written out on purpose. They are exactly what BMW's own jobs send
through EDIABAS to these versions of the units; nothing is put together from user input.
Mostly parts that cannot be tried with a normal switch, the three washer pumps, and the tailgate and rear window of
the Touring. The starter, the immobiliser, the airbag, the brakes and the side windows must never be added.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from . import ds2, modules
from .transport import PARITY_EVEN, Transport, TransportError

KEEP_ALIVE = b"\x9e"  # DIAGNOSE_AUFRECHT
RELEASE = b"\x9f"     # DIAGNOSE_ENDE: the unit takes over again
KEEP_ALIVE_EVERY = 2.0
TRIES = 4
TIMEOUT = 1.0
CLUSTER, CLIMATE, BODY = 0x80, 0x5B, 0x00
VARIANTS = {CLUSTER: "KOMBI39C", CLIMATE: "IHKA39_5", BODY: "ZKE3"}
# BMW's job table for the cluster lists 02 as a good answer as well
GOOD = {CLUSTER: {ds2.STATUS_OK, 0x02}, CLIMATE: {ds2.STATUS_OK}, BODY: {ds2.STATUS_OK}}
# Other cars use the output of the rear window to enable the starter, so the coding has to say that this is a Touring
CODING = b"\x08\x00"  # COD_LESEN_ALLGEMEIN, read only
E39, TOURING_REAR = 0x01, 0x02  # COD_FZG_TYP, COD_E39_2_HECK_FKT: both in the third byte after the status
NOT_TOURING = "the coding does not show a Touring"
NOT_RELEASED = "the unit did not confirm the end of the test"


@dataclass(frozen=True)
class Component:
    key: str
    addr: int
    label: dict[str, str]
    expect: dict[str, str]
    steps: tuple[tuple[str, float], ...]  # request data in hex, seconds to hold it
    switch_off: tuple[str, ...] = ()  # sent before RELEASE, however the test ends
    keep_alive: bool = True
    lock: bool = False  # opens a lock of the Touring: the coding is checked, the request is sent only once


def _needle(key: str, number: str, en: str, cs: str) -> Component:
    # 10, 45 and 80 degrees; BMW allows 10 to 90
    steps = tuple((f"0c {number} 00 {angle}", 2.0) for angle in ("1c", "7f", "e3", "7f", "1c"))
    return Component(key, CLUSTER, {"en": en, "cs": cs},
                     {"en": "The needle deflects in two steps and returns.",
                      "cs": "Ručička se ve dvou krocích vychýlí a vrátí zpět."}, steps)


def _flap(key: str, position: int, en: str, cs: str) -> Component:
    def six(value: str) -> str:
        return " ".join(value if i == position else "00" for i in range(6))
    return Component(key, CLIMATE, {"en": f"Flap: {en}", "cs": f"Klapka: {cs}"},
                     {"en": "The flap opens fully and closes. With the blower on, the air flow changes.",
                      "cs": "Klapka se plně otevře a zavře. Při zapnutém ventilátoru se změní proudění vzduchu."},
                     ((f"07 01 00 01 aa 06 {six('01')}", 0.0), (f"07 04 00 01 57 06 {six('ff')}", 12.0),
                      (f"07 04 00 01 57 06 {six('00')}", 12.0)))


def _washer(key: str, output: str, en: str, cs: str, en_watch: str, cs_watch: str) -> Component:
    # short, the pump may be running dry; BMW has no keep-alive request for this unit
    return Component(key, BODY, {"en": en, "cs": cs},
                     {"en": f"The pump runs for 2 seconds. {en_watch}",
                      "cs": f"Čerpadlo se zapne na 2 sekundy. {cs_watch}"},
                     ((f"0c 00 {output} 01", 2.0),), switch_off=(f"0c 00 {output} 00",), keep_alive=False)


def _lock(key: str, output: str, en: str, cs: str, en_watch: str, cs_watch: str) -> Component:
    # a short pulse like a press of the button; the lock must not stay powered
    return Component(key, BODY, {"en": en, "cs": cs},
                     {"en": f"{en_watch} Keep the space behind the car clear.",
                      "cs": f"{cs_watch} Prostor za vozem musí být volný."},
                     ((f"0c 00 {output} 01", 0.5),), switch_off=(f"0c 00 {output} 00",), keep_alive=False, lock=True)


COMPONENTS = {c.key: c for c in (
    Component("cluster", CLUSTER, {"en": "Self-test of the cluster", "cs": "Vlastní test přístrojového štítu"},
              {"en": "The unit runs through its needles, warning lights and displays.",
               "cs": "Jednotka postupně prověří ručičky, kontrolky a displeje."},
              (("30", 12.0),), keep_alive=False),
    _needle("speed", "0a", "Speedometer", "Rychloměr"),
    _needle("rpm", "0b", "Rev counter", "Otáčkoměr"),
    _needle("fuel", "0c", "Fuel gauge", "Palivoměr"),
    _needle("coolant", "0d", "Coolant temperature gauge", "Teploměr chladicí kapaliny"),
    _needle("consumption", "0e", "Consumption gauge", "Ukazatel spotřeby"),
    Component("gong", CLUSTER, {"en": "Gong", "cs": "Akustický signál (gong)"},
              {"en": "The gong sounds.", "cs": "Zazní akustický signál."}, (("0c 11", 3.0),)),
    Component("display", CLIMATE, {"en": "Climate control display", "cs": "Displej klimatizace"},
              {"en": "Four test patterns appear one after another. No segment may be missing.",
               "cs": "Postupně se zobrazí čtyři zkušební obrazce. Všechny segmenty musí být čitelné."},
              tuple((f"07 04 00 01 86 01 {p}", 4.0) for p in ("c2", "e3", "e4", "a1")),
              switch_off=("07 04 00 01 86 01 00",)),
    _flap("flap-vent", 0, "face vents", "střední výdechy"),
    _flap("flap-ram", 1, "ram air", "náporový vzduch"),
    _flap("flap-foot", 2, "footwell", "prostor nohou"),
    _flap("flap-defrost", 3, "windscreen", "čelní sklo"),
    _flap("flap-rear", 4, "rear passengers", "zadní prostor"),
    _flap("flap-fresh", 5, "fresh air", "čerstvý vzduch"),
    Component("rear-window", CLIMATE, {"en": "Rear window heating", "cs": "Vyhřívání zadního skla"},
              {"en": "The heating is on for 60 seconds. The glass warms up slightly or starts to clear.",
               "cs": "Vyhřívání se zapne na 60 sekund. Sklo se mírně ohřeje, případně se začne odmlžovat."},
              (("07 01 00 01 c4 01 01", 0.0), ("07 01 00 08 29 01 08", 60.0)),
              switch_off=("07 01 00 01 c4 01 01", "07 00 00 08 29 01 08")),
    _washer("washer", "4b", "Windscreen and rear window washers", "Ostřikovače čelního a zadního skla",
            "Fluid sprays on the windscreen and the rear window.", "Kapalina stříká na čelní a zadní sklo."),
    _washer("washer-lights", "3a", "Headlight washers", "Ostřikovače světlometů",
            "Fluid sprays on the headlights at high pressure; the bonnet must be closed.", "Kapalina stříká na světlomety pod vysokým tlakem, kapota musí být zavřená."),
    _washer("washer-intensive", "3b", "Intensive windscreen cleaning", "Intenzivní čištění čelního skla",
            "Fluid sprays on the windscreen.", "Kapalina stříká na čelní sklo."),
    _lock("tailgate", "3f", "Tailgate release (Touring)", "Otevření zadních dveří (Touring)",
          "The lock clicks and the tailgate can be lifted.", "Zámek cvakne a zadní dveře lze zvednout."),
    _lock("tailgate-window", "3e", "Rear window release (Touring)", "Otevření okna zadních dveří (Touring)",
          "The lock clicks and the rear window can be lifted.", "Zámek cvakne a okno zadních dveří lze zvednout."),
)}


def _send(t: Transport, addr: int, data: bytes, tries: int = TRIES) -> bytes:
    """Repeating is safe: every request sets a state, none of them counts or toggles."""
    for attempt in range(1, tries + 1):
        time.sleep(0.05)
        t.flush_input()
        t.write(ds2.build_frame(addr, data))
        try:
            sender, payload = ds2.parse_frame(ds2.read_frame(t, TIMEOUT))
            if sender != addr:
                raise ds2.Ds2Error(f"reply from 0x{sender:02X}, expected 0x{addr:02X}")
        except ds2.Ds2Error:  # damaged on the wire, or nothing came
            if attempt == tries:
                raise
            continue
        if payload[0] in GOOD[addr]:
            return payload
        if payload[0] != 0xA1 or attempt == tries:  # A1 means busy
            raise ds2.Ds2Error(f"the control unit refused: {ds2.STATUS_NAMES.get(payload[0], hex(payload[0]))}")


@dataclass
class Hold:
    """Waits during a step; ends early when the test is stopped."""
    stopped: threading.Event
    closing: threading.Event = field(default_factory=threading.Event)

    def done(self) -> bool:
        return self.stopped.is_set() or self.closing.is_set()


def check_unit(t: Transport, c: Component) -> None:
    """Only the version of the unit the requests were checked for."""
    t.configure(9600, PARITY_EVEN)
    if modules.identify(t, c.addr) != VARIANTS[c.addr]:
        raise ds2.Ds2Error("this version of the unit cannot be tested")
    if c.lock:
        coding = _send(t, c.addr, CODING)
        if len(coding) < 4 or coding[3] & (E39 | TOURING_REAR) != E39 | TOURING_REAR:
            raise ds2.Ds2Error(NOT_TOURING)


def run(t: Transport, c: Component, hold: Hold) -> None:
    """Run one component. Whatever happens, it is switched off and the unit gets control back."""
    try:
        for request, seconds in c.steps:
            if hold.done():
                break
            _send(t, c.addr, bytes.fromhex(request), 1 if c.lock else TRIES)
            end = beat = time.monotonic()
            end += seconds
            while not hold.done() and time.monotonic() < end:
                if c.keep_alive and time.monotonic() - beat >= KEEP_ALIVE_EVERY:
                    _send(t, c.addr, KEEP_ALIVE)
                    beat = time.monotonic()
                hold.stopped.wait(0.05)
    finally:
        failed = None
        for data in (*map(bytes.fromhex, c.switch_off), RELEASE):
            try:
                _send(t, c.addr, data)
            except (ds2.Ds2Error, TransportError, OSError) as e:
                failed = e
        if failed:
            raise TransportError(NOT_RELEASED) from failed

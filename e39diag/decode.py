"""What the replies of the control units mean: versions, stored faults and live values.

Only bytes go in and only values come out; nothing here talks to the car. The layouts were
compared with BMW's own programs over tens of thousands of replies (tools/compare_bmw.py).
A version of a unit that is not listed here is never guessed.
"""

from __future__ import annotations

from typing import Callable

from .dde import VARIANT as ENGINE, Fault
from .defs import Definitions, UNKNOWN_FAULT, Text

DSC, AIRBAG, CLUSTER, LIGHTS, EWS = 0x56, 0xA4, 0x80, 0xD0, 0x44
BODY, CLIMATE, STEERING, WHEEL_BUTTONS = 0x00, 0x5B, 0x57, 0x50


class TooShort(ValueError):
    def __init__(self) -> None:
        super().__init__("reply is too short")


# -- versions ----------------------------------------------------------------

# The DSC names its form number in the extended ident; these belong to the DSC57.
DSC57_FORMS = set("""
024646 024884 024918 024938 025012 025062 025444 024478 024444 025552 025553 025572 025622 025630 025632 025628
025629 025648 025570 025666 025682 024878 025702 025760 025694 024802 025970 025996 028112 028100 028200 025816
028176 028198 028180 028274 028188 028028 028394 028412 028422 028496 028918 028632 028916 036716 038660""".split())
CLUSTERS = {0x2C, 0x2D, 0x2E, 0x2F, *range(0x32, 0x3B), 0x40}


def variant(addr: int, ident: bytes, extended: bytes = b"") -> str:
    """The version of a unit by its ident, or an empty string when it is not a known one.

    ident and extended are the data after the status byte. Only the DSC needs the extended ident.
    """
    if len(ident) < 7:
        return ""
    index, other_maker = ident[6], ident[0] >> 4 == 0xD
    if addr == DSC:
        known = extended[5:8].hex() in DSC57_FORMS and ident[10:11] != b"\x04"
        return "DSC57" if known else ""
    if addr == AIRBAG and index & 0x0F == 9:
        return "MRS4"
    if addr == CLUSTER and index in CLUSTERS and not other_maker:
        return "KOMBI39C"
    if addr == LIGHTS and index == 0x13:
        return "LCM_III"
    if addr == EWS and index >= 0x80 and index != 0x82:
        return "EWS3"
    if addr == BODY and 0x20 <= index <= 0x3F:
        return "ZKE3"
    if addr == CLIMATE and index == 0x50:
        return "IHKA39_5"
    if addr == STEERING and index in (0x20, 0x30):
        return "LWS5_1B"
    if addr == WHEEL_BUTTONS and index in (2, 3) and not other_maker:
        return "MFL2"
    return ""


# -- faults ------------------------------------------------------------------

def _t(en: str, cs: str) -> Text:
    return {"en": en, "cs": cs}


IMPLAUSIBLE = _t("Value makes no sense", "Nesmyslná hodnota")
BATTERY = _t("Shorted to battery", "Zkrat na baterii")
GROUND = _t("Shorted to ground", "Zkrat na kostru")
OPEN = _t("Open circuit", "Přerušený obvod")
SPORADIC = _t("Comes and goes", "Objevuje se občas")
LASTING = _t("Lasting fault", "Trvalá závada")
NO_LINK = _t("Communication disturbed", "Narušená komunikace")
SENDS_FAULT = _t("The part itself reports a fault", "Díl sám hlásí závadu")
LINKED = _t("Circuits are linked", "Okruhy jsou propojené")

# The notes of the airbag unit by status bit. Bit 1 says whether the fault is present, bit 7 whether it is sporadic.
_FIRING = {0: IMPLAUSIBLE, 3: GROUND, 4: BATTERY, 5: _t("Resistance too low", "Příliš malý odpor"),
           6: _t("Resistance too high", "Příliš velký odpor")}
_LAMP = {0: IMPLAUSIBLE, 3: _t("Shorted to ground or open circuit", "Zkrat na kostru nebo přerušený obvod"),
         4: _t("Shorted to battery or output defective", "Zkrat na baterii nebo vadné ovládání")}
_BUCKLE = {0: IMPLAUSIBLE, 2: _t("Resistance undefined", "Neurčitý odpor"),
           5: _t("Shorted to ground or resistance too low", "Zkrat na kostru nebo příliš malý odpor"),
           6: _t("Shorted to battery, open circuit or resistance too high",
                 "Zkrat na baterii, přerušený obvod nebo příliš velký odpor")}
_REPORTING = {0: IMPLAUSIBLE, 2: NO_LINK, 3: SENDS_FAULT}
_BACK_LOCK = {0: IMPLAUSIBLE, 2: NO_LINK, 3: _t("The module reports a fault", "Modul hlásí závadu"),
              4: _t("Group fault of the seat back lock", "Souhrnná závada zajištění opěradla")}
_SENSOR = {**_REPORTING, 4: _t("Wrong triggering parameters", "Chybné parametry vyhodnocení nárazu"),
           5: _t("Wrong sensor type", "Nesprávný typ snímače")}
_WIRING = {0: IMPLAUSIBLE, 2: _t("Wiring fault", "Závada vedení"),
           3: _t("Wire shorted to ground", "Vodič, zkrat na kostru"),
           4: _t("Wire shorted to battery", "Vodič, zkrat na baterii")}
_PROGRAMMING = {0: IMPLAUSIBLE, 2: _t("Programming failed", "Neúspěšné programování")}
_LINES = {0: IMPLAUSIBLE, 3: _t("Lines are linked", "Vedení jsou propojená")}
AIRBAG_NOTES: dict[int, dict[int, Text]] = {
    **dict.fromkeys(range(0x01, 0x17), _FIRING),
    **dict.fromkeys(range(0x30, 0x46), {0: IMPLAUSIBLE, 3: LINKED}),
    0x50: {0: IMPLAUSIBLE, 5: _t("Voltage too low", "Příliš nízké napětí")},
    **dict.fromkeys((0x51, 0x52), _LAMP),
    **dict.fromkeys(range(0x60, 0x65), _BUCKLE),
    0x70: {0: IMPLAUSIBLE, 2: NO_LINK, 3: _t("Wire shorted to ground", "Vodič, zkrat na kostru"),
           4: _t("Wire shorted to battery", "Vodič, zkrat na baterii"),
           5: _t("Seat mat, open circuit", "Rohož sedadla, přerušený obvod"),
           6: _t("Seat mat, short circuit", "Rohož sedadla, zkrat")},
    **dict.fromkeys((0x71, 0x75), _REPORTING),
    0x72: {0: _t("Coded, but not found on the K-bus", "Nakódováno, ale na sběrnici K-bus chybí")},
    **dict.fromkeys((0x73, 0x74), _BACK_LOCK),
    0x80: {0: IMPLAUSIBLE, 3: _t("Sensors of different types", "Snímače různých typů")},
    **dict.fromkeys((0x81, 0x84), _SENSOR), **dict.fromkeys((0x82, 0x85), _WIRING),
    **dict.fromkeys((0x83, 0x86), _PROGRAMMING), **dict.fromkeys((0x87, 0x88), _LINES),
    0x90: {0: IMPLAUSIBLE, 3: _t("Checksum wrong after writing the coding", "Chybný kontrolní součet po zápisu kódování")},
    0x91: {0: IMPLAUSIBLE, 2: _t("At least one crash is stored", "Je uložen nejméně jeden náraz")},
    0xF0: {0: IMPLAUSIBLE},
}
AIRBAG_SPORADIC = {7: SPORADIC}

# What was active in the DSC when the fault was stored, in the order it is shown
DSC_NOTES = {4: _t("Stability control was switched off", "Kontrola stability byla vypnutá"),
             5: _t("ABS was working", "Pracovalo ABS"), 6: _t("Brake pedal was pressed", "Brzdový pedál byl sešlápnutý"),
             7: _t("Traction control was working", "Pracovala kontrola trakce"),
             0: _t("Cornering brake control was working (ACB)", "Pracovala stabilizace při brzdění (ACB)"),
             1: _t("Brake assistant was working (HBA)", "Pracoval brzdový asistent (HBA)"),
             2: _t("Braking for the cruise control was on (ECD)", "Probíhalo brzdění pro tempomat (ECD)"),
             3: _t("Hill descent control was working (HDC)", "Pracoval asistent sjíždění svahu (HDC)")}
CLIMATE_NOTES = {0: BATTERY, 1: GROUND, 2: OPEN, 3: _t("Value out of range", "Hodnota mimo rozsah"), 7: SPORADIC}
CLUSTER_NOTES = {**CLIMATE_NOTES, 4: _t("Caused by another control unit", "Způsobila jiná řídicí jednotka")}

KMH = _t("km/h", "km/h")
SECONDS = _t("s", "s")
# Values the DDE stores with a fault: name -> factor, offset, unit, text
CONDITIONS = {
    "rpm": (24.975025, 0.0, _t("rpm", "ot/min"), _t("Engine speed", "Otáčky motoru")),
    "coolant": (0.6826871, -41.0264009, _t("°C", "°C"), _t("Coolant", "Chladicí kapalina")),
    "injected": (0.5120328, 0.0, _t("mm³", "mm³"), _t("Injected fuel", "Vstřikovaná dávka")),
    "rail": (6.0240963855, 0.0, _t("bar", "bar"), _t("Rail pressure", "Tlak v railu")),
    "supply": (0.1157263393, 0.0, _t("V", "V"), _t("Supply voltage", "Napájecí napětí")),
    "supply_fine": (0.0967467, 0.0, _t("V", "V"), _t("Supply voltage", "Napájecí napětí")),
    "air": (0.6826871, -41.0264009, _t("°C", "°C"), _t("Air temperature", "Teplota vzduchu")),
    "boost": (16.0, 0.0, _t("mbar", "mbar"), _t("Boost pressure", "Plnicí tlak")),
    "ambient": (16.0, 0.0, _t("mbar", "mbar"), _t("Air pressure outside", "Atmosférický tlak")),
    "pedal1": (0.3938558, 0.0, _t("%", "%"), _t("Accelerator, first sensor", "Plynový pedál, první snímač")),
    "pedal2": (0.3938558, 0.0, _t("%", "%"), _t("Accelerator, second sensor", "Plynový pedál, druhý snímač")),
    "speed": (1.0235415, 0.0, KMH, _t("Road speed", "Rychlost vozu")),
    "feed": (0.016, 0.0, _t("bar", "bar"), _t("Feed pressure", "Podávací tlak")),
    "fan": (0.3938558, 0.0, _t("%", "%"), _t("Electric fan", "Elektrický ventilátor")),
    "restart": (1.0, 0.0, _t("", ""), _t("Restart code", "Kód restartu")),
}
MILEAGE = _t("Mileage", "Stav tachometru")
NO_MILEAGE = 0xFFFF  # the DDE did not store it


def _value(label: Text, value: float, unit: Text) -> dict:
    return {"label": label, "value": round(value, 1), "unit": unit}


def _notes(status: int, meaning: dict[int, Text]) -> list[Text]:
    return [text for bit, text in meaning.items() if status >> bit & 1]


def _fault(label: Text, code: str, count: int, notes: list[Text], present: bool | None = None,
           conditions: list[list[dict]] | None = None, raw: bytes = b"") -> dict:
    return {"code": code, "label": label, "present": present, "count": count, "notes": notes,
            "conditions": conditions or [], "raw": raw.hex(" ")}


def _records(data: bytes, count: int, size: int) -> list[bytes]:
    if len(data) < count * size:
        raise TooShort
    return [data[i * size:(i + 1) * size] for i in range(count)]


Ask = Callable[[bytes], bytes]  # request data -> reply data, without the status byte


def _counted(reply: bytes, size: int) -> list[bytes]:
    """A reply that starts with the number of faults. The units fill the rest of it up with zeros."""
    if not reply:
        raise TooShort
    return _records(reply[1:], reply[0], size)


def _count(reply: bytes) -> int:
    if not reply:
        raise TooShort
    return reply[0]


def dsc_faults(ask: Ask, texts: dict[int, Text]) -> list[dict]:
    ask(b"\x00")
    faults = []
    for r in _counted(ask(b"\x04\x01"), 5):
        speed = int.from_bytes(r[3:5], "big") * 0.0625
        faults.append(_fault(texts.get(r[0], UNKNOWN_FAULT), f"{r[0]:02X}", r[2], _notes(r[1], DSC_NOTES),
                             conditions=[[_value(CONDITIONS["speed"][3], speed, KMH)]]))
    return faults


def airbag_faults(ask: Ask, texts: dict[int, Text]) -> list[dict]:
    ask(b"\x00")
    faults = []
    for n in range(_count(ask(b"\x04\x00")), 0, -1):  # one at a time, the last one first
        reply = ask(bytes([4, n]))
        r = _records(reply[1:], 1, 9)[0]
        notes = _notes(r[1], AIRBAG_NOTES.get(r[0], AIRBAG_NOTES[0xF0]) | AIRBAG_SPORADIC)
        times = [_value(_t("First seen, operating time", "Poprvé, doba provozu"), int.from_bytes(r[3:6], "big"), SECONDS),
                 _value(_t("Last seen, operating time", "Naposledy, doba provozu"), int.from_bytes(r[6:9], "big"), SECONDS)]
        faults.append(_fault(texts.get(r[0], UNKNOWN_FAULT), f"{r[0]:02X}", r[2], notes, bool(r[1] & 2), [times], r))
    return faults


def cluster_faults(ask: Ask, texts: dict[int, Text]) -> list[dict]:
    reply = ask(b"\x04\x01")
    records = _records(reply[1:], min(_count(reply), 5), 3)  # the reply has room for five
    return [_fault(texts.get(r[0], UNKNOWN_FAULT), f"{r[0]:02X}", r[2], _notes(r[1], CLUSTER_NOTES),
                   True if r[1] & 0x40 else None, raw=r) for r in records]


def climate_faults(ask: Ask, texts: dict[int, Text]) -> list[dict]:
    records: list[bytes] = []
    count = 1
    while len(records) < count:  # two in one reply
        reply = ask(bytes([4, len(records) + 1]))
        count = _count(reply)
        records += _records(reply[1:], min(2, count - len(records)), 11)
    return [_fault(texts.get(r[0], UNKNOWN_FAULT), f"{r[0]:02X}", r[2], _notes(r[1], CLIMATE_NOTES),
                   True if r[1] & 0x40 else None, raw=r) for r in records]


def light_faults(ask: Ask, texts: dict[int, Text]) -> list[dict]:
    if not _count(ask(b"\x04\x00")):
        return []
    records = [r for block in (1, 2, 3, 4) for r in _counted(ask(bytes([4, block])), 2)]
    return [_fault(texts.get(r[0], UNKNOWN_FAULT), f"{r[0]:02X}", r[1] & 0x1F, [], bool(r[1] & 0x20), raw=r)
            for r in records if r[1] & 0x1F]  # never seen: an empty place


def _simple(records: list[bytes], texts: dict[int, Text], raw: bool = True) -> list[dict]:
    """Code and a status with the count in bits 0 to 4 and lasting or sporadic in bit 5."""
    return [_fault(texts.get(r[0], UNKNOWN_FAULT), f"{r[0]:02X}", r[1] & 0x1F,
                   [LASTING if r[1] & 0x20 else SPORADIC], raw=r if raw else b"") for r in records]


def ews_faults(ask: Ask, texts: dict[int, Text]) -> list[dict]:
    return _simple(_counted(ask(b"\x04\x01"), 2), texts) if _count(ask(b"\x04\x00")) else []


def body_faults(ask: Ask, texts: dict[int, Text]) -> list[dict]:
    ask(b"\x00\x00")
    count = _count(ask(b"\x04\x00"))
    return _simple(_records(ask(b"\x04\x01"), count, 2), texts, raw=False) if count else []


def steering_faults(ask: Ask, texts: dict[int, Text]) -> list[dict]:
    ask(b"\x00")
    return _simple(_counted(ask(b"\x04\x01"), 3), texts)


def engine_faults(ask: Ask, defs: Definitions, listed_causes: bool = True) -> list[dict]:
    """The DDE lists its codes first, then it is asked for every one. ask takes and gives KWP2000 data.

    The list names causes too; with listed_causes they are used where the details gave none.
    """
    listed = ask(b"\x18\x00\x00\x00")
    if len(listed) < 2:
        raise TooShort
    faults = []
    for r in _records(listed[2:], listed[1], 3):
        fault = engine_fault(ask(b"\x17" + r[:2]), r[:2], defs)
        if listed_causes and not fault["notes"]:
            fault["notes"] = Fault(fault["code"], r[2]).describe(defs)["causes"]
        faults.append(fault)
    return faults


def engine_fault(reply: bytes, code: bytes, defs: Definitions) -> dict:
    """57 n, code, readiness counter, times seen, state, then three sets of causes, four values and the mileage."""
    if len(reply) < 28:
        raise TooShort
    if reply[2:4] != code:
        raise ValueError("the unit answered for another fault")
    name, count, state = code.hex().upper(), reply[5], reply[6]
    known = defs.faults.get(name)
    sets = [reply[i:i + 7] for i in (7, 14, 21)]
    causes = sets[0][0] | sets[1][0] | sets[2][0]
    notes = [SPORADIC] if state & 8 else []
    for bit, text in enumerate(known.causes if known else []):
        if text and causes >> bit & 1 and text not in notes:  # two bits can mean the same
            notes.append(text)
    conditions = []
    for s in sets[:min(max(count, 1), 3)] if known else []:
        group = []
        for raw, key in zip(s[1:5], known.conditions):
            factor, offset, unit, label = CONDITIONS[key]
            group.append(_value(label, raw * factor + offset, unit))
        mileage = int.from_bytes(s[5:7], "big")
        if mileage != NO_MILEAGE:
            group.append(_value(MILEAGE, mileage * 10, _t("km", "km")))
        if group:
            conditions.append(group)
    return _fault(known.label if known else UNKNOWN_FAULT, name, count, notes, bool(state & 4), conditions, reply[2:27])


FAULTS: dict[str, Callable[[Ask, dict[int, Text]], list[dict]]] = {
    "DSC57": dsc_faults, "MRS4": airbag_faults, "KOMBI39C": cluster_faults, "LCM_III": light_faults,
    "EWS3": ews_faults, "ZKE3": body_faults, "IHKA39_5": climate_faults, "LWS5_1B": steering_faults,
    "MFL2": lambda ask, texts: [],  # has no fault memory
}


def read_faults(name: str, ask: Ask, defs: Definitions) -> list[dict]:
    """All stored faults of a unit of this version."""
    if name == ENGINE:
        return engine_faults(ask, defs)
    return FAULTS[name](ask, defs.unit_faults.get(name, {}))


# -- live values -------------------------------------------------------------

def _signed(data: bytes, order: str = "little") -> int:
    return int.from_bytes(data, order, signed=True)  # type: ignore[arg-type]


def _wheel(data: bytes) -> float:
    raw = int.from_bytes(data, "little")
    return raw / 16 if raw >= 37 else 0.0  # slower than about 2.3 km/h the DSC counts as standing


def _bit(value: int, bit: int) -> float:
    return float(value >> bit & 1)


def _demand(raw: int) -> float:
    percent = raw * 127 / 255 - 27
    return float(round(percent) if percent < 0 else int(percent))


def _dsc_analog(d: bytes) -> dict[str, float]:
    steps = int.from_bytes(d[2:4], "little")  # sign and size, where 0x8000 is one step below zero
    if steps & 0x8000:
        steps = -(steps & 0x7FFF) - 1
    return {"dsc.angle": steps * 0.04375,
            "dsc.yaw": _signed(d[4:6]) * 0.1358, "dsc.pressure": _signed(d[6:8]) * 0.3255,
            "dsc.lateral": _signed(d[8:9]) * 0.192, "dsc.button_u": d[9] * 0.0196, "dsc.brake_light_u": d[10] * 0.071,
            "dsc.ignition": d[11] * 0.071, "dsc.sensor_u": d[12] * 0.0196}


def _dsc_speed(d: bytes) -> dict[str, float]:
    return {"dsc.wheel_rl": _wheel(d[2:4]), "dsc.wheel_fr": _wheel(d[4:6]),
            "dsc.wheel_rr": _wheel(d[6:8]), "dsc.wheel_fl": _wheel(d[8:10])}


def _dsc_digital(d: bytes) -> dict[str, float]:
    return {"dsc.handbrake": _bit(d[2], 0), "dsc.relay": _bit(d[2], 4),
            "dsc.brake": 1.0 - _bit(d[2], 3),  # on the car: 1 with the pedal released, 0 with it pressed
            "dsc.brake_light": _bit(d[3], 0), "dsc.button": _bit(d[3], 7), "dsc.pump": _bit(d[7], 5)}


def _lws_online(d: bytes) -> dict[str, float]:
    return {"lws.angle": _signed(d[0:2], "big") * 45 / 1024, "lws.rate": _signed(d[2:4], "big") * 45 / 1024,
            "lws.speed": int.from_bytes(d[4:6], "big") / 16}


def _heat_analog(d: bytes) -> dict[str, float]:
    return {"heat.blower": d[0] / 51, "heat.inside": 10 + d[1] / 6, "heat.auc": d[3] / 51, "heat.core_r": 5 + d[4] / 2,
            "heat.supply": d[9] / 10, "heat.core_l": 5 + d[12] / 2, "heat.outside": d[16] / 3 - 45,
            "heat.coolant": float(_signed(d[17:18]))}


def _heat_control(d: bytes) -> dict[str, float]:
    return {"heat.set_l": 10 + d[0] / 6, "heat.set_r": 10 + d[1] / 6, "heat.demand_l": _demand(d[7]),
            "heat.demand_r": _demand(d[8]), "heat.core_set_l": 5 + d[16] / 2, "heat.core_set_r": 5 + d[17] / 2}


def _heat_io(d: bytes) -> dict[str, float]:
    return {"heat.jets": _bit(d[2], 2), "heat.rear": _bit(d[2], 3), "heat.pump": _bit(d[2], 4),
            "heat.valve_l": _bit(d[2], 5), "heat.valve_r": _bit(d[2], 6)}


def _heat_flaps(d: bytes) -> dict[str, float]:
    names = ("vent", "ram", "foot", "defrost", "rear", "fresh")
    return {f"heat.flap_{name}": float(round(raw / 2.55)) for name, raw in zip(names, d)}


LIVE: dict[str, Callable[[bytes], dict[str, float]]] = {
    "dsc_analog": _dsc_analog, "dsc_speed": _dsc_speed, "dsc_digital": _dsc_digital, "lws_online": _lws_online,
    "heat_analog": _heat_analog, "heat_control": _heat_control, "heat_io": _heat_io, "heat_flaps": _heat_flaps}


def live(key: str, data: bytes) -> dict[str, float]:
    """The values of one live reply by channel name; data is what follows the status byte."""
    return {name: round(value, 4) for name, value in LIVE[key](data).items()}

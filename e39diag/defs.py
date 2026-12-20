"""Measurement and fault definitions, with English and Czech texts."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

PRIVATE_DIR = Path(__file__).resolve().parent.parent / "data" / "private"
LANGS = ("en", "cs", "de")

# SGBD unit -> (English, Czech)
UNITS = {
    "-": ("", ""),
    "Grad C": ("°C", "°C"),
    "1/min": ("rpm", "ot/min"),
    "mg/Hub Luft": ("mg/stroke", "mg/zdvih"),
    "mm^3": ("mm³", "mm³"),
    "m/s^2": ("m/s²", "m/s²"),
    "Grad KW": ("° crank", "° kliky"),
    "uS": ("µs", "µs"),
    "ul": ("µl", "µl"),
    "Sek.": ("s", "s"),
    "(km/h)/(1/min)": ("km/h per rpm", "km/h na ot/min"),
}


# In the D40M57A1 file only. This car has a DDE40KW0, where these addresses hold something else.
NOT_IN_THIS_CAR = {"admKTF", "anmKTF"}


class DefsMissing(Exception):
    pass


@dataclass(frozen=True)
class Measurement:
    name: str
    addr: int
    signed: bool
    factor: float
    offset: float
    unit: dict[str, str]
    label: dict[str, str]

    def decode(self, raw: int) -> float | None:
        """Physical value of a 16-bit reading, or None when the ECU has no value."""
        # Seen on the car: 7FFF for air mass with the engine off, FFFF for the odometer.
        if raw == 0x7FFF or (raw == 0xFFFF and not self.signed):
            return None
        if self.signed and raw & 0x8000:
            raw -= 0x10000
        return round(raw * self.factor + self.offset, 4)

    def encode(self, value: float) -> int:
        """Inverse of decode(), used by the simulator."""
        raw = round((value - self.offset) / self.factor)
        low, high = (-0x8000, 0x7FFE) if self.signed else (0, 0xFFFE)
        return max(low, min(high, raw)) & 0xFFFF


@dataclass(frozen=True)
class FaultDef:
    code: str
    label: dict[str, str]
    causes: list[dict[str, str] | None]


@dataclass
class Definitions:
    source: str = ""
    measurements: dict[str, Measurement] = field(default_factory=dict)
    faults: dict[str, FaultDef] = field(default_factory=dict)
    texts: dict[str, tuple[str, str]] = field(default_factory=dict)  # German cause -> (English, Czech)

    @classmethod
    def build(cls, raw: dict, translations: dict[tuple[str, str], tuple[str, str]]) -> Definitions:
        def texts(kind: str, key: str, german: str) -> dict[str, str]:
            en, cs = translations.get((kind, key), (german, german))
            return {"en": en, "cs": cs, "de": german}

        d = cls(raw["source"], texts={k: v for (kind, k), v in translations.items() if kind == "c"})
        for m in raw["measurements"]:
            if m["name"] in NOT_IN_THIS_CAR:
                continue
            en, cs = UNITS.get(m["unit"], (m["unit"], m["unit"]))
            d.measurements[m["name"]] = Measurement(
                m["name"], m["addr"], m["signed"], m["factor"], m["offset"],
                {"en": en, "cs": cs, "de": m["unit"]}, texts("m", m["name"], m["de"]))
        for code, f in raw["faults"].items():
            d.faults[code] = FaultDef(code, texts("f", code, f["de"]),
                                      [texts("c", c, c) if c else None for c in f["causes"]])
        return d


def read_translations(path: Path) -> dict[tuple[str, str], tuple[str, str]]:
    result = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            kind, key, en, cs = line.split("|")
            result[kind, key] = (en, cs)
    return result


def load(folder: Path = PRIVATE_DIR) -> Definitions:
    path = folder / "dde.json"
    if not path.exists():
        raise DefsMissing(f"{path} is missing. Run 'e39diag extract' on the PC that has EDIABAS, "
                          "or copy the data/private folder from it.")
    trans = folder / "translations.txt"
    return Definitions.build(json.loads(path.read_text(encoding="utf-8")),
                             read_translations(trans) if trans.exists() else {})

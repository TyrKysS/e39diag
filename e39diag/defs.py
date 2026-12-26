"""Measurement and fault definitions, with English and Czech texts."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path

PRIVATE_DIR = Path(__file__).resolve().parent.parent / "data" / "private"
VALUES = Path(__file__).resolve().parent / "data" / "engine_values.csv"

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

# Units that are written differently in Czech
UNIT_CS = {"rpm": "ot/min", "mg/stroke": "mg/zdvih", "° crank": "° kliky", "km/h per rpm": "km/h na ot/min"}

# In the D40M57A1 file only. This car has a DDE40KW0, where these addresses hold something else.
NOT_IN_THIS_CAR = {"admKTF", "anmKTF"}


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


def read_values(path: Path = VALUES) -> dict[str, Measurement]:
    """The app's own list of what the engine control unit can report."""
    values = {}
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader((line for line in f if not line.startswith("#")), delimiter=";"):
            unit = row["unit"]
            values[row["name"]] = Measurement(
                row["name"], int(row["address"], 16), row["signed"] == "yes", float(row["factor"]), float(row["offset"]),
                {"en": unit, "cs": UNIT_CS.get(unit, unit)}, {"en": row["English"], "cs": row["Czech"]})
    return values


def load(folder: Path = PRIVATE_DIR) -> Definitions:
    """The values come with the app. The fault texts still come from the BMW files, when they are there."""
    path, trans = folder / "dde.json", folder / "translations.txt"
    raw = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"source": "", "faults": {}}
    d = Definitions.build(raw | {"measurements": []}, read_translations(trans) if trans.exists() else {})
    d.measurements = read_values()
    return d

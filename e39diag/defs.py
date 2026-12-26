"""What the control units can report: values and faults, with English and Czech texts."""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

DATA = Path(__file__).resolve().parent / "data"

Text = dict[str, str]  # language -> text

UNKNOWN_FAULT: Text = {"en": "Unknown fault", "cs": "Neznámá závada"}

# Units that are written differently in Czech
UNIT_CS = {"rpm": "ot/min", "mg/stroke": "mg/zdvih", "° crank": "° kliky", "km/h per rpm": "km/h na ot/min"}


@dataclass(frozen=True)
class Measurement:
    name: str
    addr: int
    signed: bool
    factor: float
    offset: float
    unit: Text
    label: Text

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
    label: Text
    causes: list[Text | None]  # by the bits of the cause byte
    conditions: tuple[str, ...] = ()  # the values stored with the fault, see decode.CONDITIONS


@dataclass
class Definitions:
    measurements: dict[str, Measurement] = field(default_factory=dict)
    faults: dict[str, FaultDef] = field(default_factory=dict)  # of the engine
    unit_faults: dict[str, dict[int, Text]] = field(default_factory=dict)  # version of a unit -> code -> text


def _rows(name: str) -> Iterator[dict[str, str]]:
    with open(DATA / name, encoding="utf-8", newline="") as f:
        yield from csv.DictReader((line for line in f if not line.startswith("#")), delimiter=";")


def _text(row: dict[str, str]) -> Text:
    return {"en": row["English"], "cs": row["Czech"]}


def read_values() -> dict[str, Measurement]:
    """What the engine control unit can report."""
    return {row["name"]: Measurement(
        row["name"], int(row["address"], 16), row["signed"] == "yes", float(row["factor"]), float(row["offset"]),
        {"en": row["unit"], "cs": UNIT_CS.get(row["unit"], row["unit"])}, _text(row))
        for row in _rows("engine_values.csv")}


def read_engine_faults() -> dict[str, FaultDef]:
    causes = {row["name"]: _text(row) for row in _rows("engine_causes.csv")} | {"-": None}
    return {row["code"]: FaultDef(row["code"], _text(row), [causes[c] for c in row["causes"].split()],
                                  tuple(row["conditions"].split()))
            for row in _rows("engine_faults.csv")}


def read_unit_faults() -> dict[str, dict[int, Text]]:
    faults: dict[str, dict[int, Text]] = {}
    for row in _rows("unit_faults.csv"):
        faults.setdefault(row["unit"], {})[int(row["code"], 16)] = _text(row)
    return faults


def load() -> Definitions:
    return Definitions(read_values(), read_engine_faults(), read_unit_faults())

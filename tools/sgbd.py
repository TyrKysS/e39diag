"""Extract measurement and fault definitions from a BMW SGBD file (*.prg).

Only the tables are read; no SGBD code is executed. The result contains BMW
material, so it is written to data/private/, which is never committed.

File layout used here (little endian):
  0x84  offset of the table directory
  Everything from 0xA0 on is XORed with 0xF7.
  Directory: u32 count, then 0x50 bytes per table:
    name[0x40], u32 cell offset, u32 unused, u32 columns, u32 rows (w/o header)
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

HEADER = 0xA0
KEY = 0xF7
ENTRY = 0x50


class SgbdError(Exception):
    pass


def read_grid(raw: bytes) -> dict[str, list[list[str]]]:
    """Return {TABLE NAME: [header row, row, ...]}."""
    if not raw.startswith(b"@EDIABAS OBJECT"):
        raise SgbdError("not an EDIABAS object file")
    data = raw[:HEADER] + bytes(b ^ KEY for b in raw[HEADER:])
    directory = struct.unpack_from("<I", raw, 0x84)[0]
    tables: dict[str, list[list[str]]] = {}
    if directory in (0, 0xFFFFFFFF):
        return tables  # file without tables
    try:
        count = struct.unpack_from("<I", data, directory)[0]
        for i in range(count):
            pos = directory + 4 + i * ENTRY
            name = data[pos:pos + 0x40].split(b"\0")[0].decode("cp1252", "replace").upper()
            offset, _, cols, rows = struct.unpack_from("<4I", data, pos + 0x40)
            cells = []
            for _ in range(cols * (rows + 1)):
                end = data.index(b"\0", offset)
                cells.append(data[offset:end].decode("cp1252", "replace"))
                offset = end + 1
            tables[name] = [cells[r * cols:(r + 1) * cols] for r in range(rows + 1)]
    except (struct.error, ValueError) as e:
        raise SgbdError(f"unexpected file structure: {e}") from e
    return tables


def read_tables(raw: bytes) -> dict[str, list[dict[str, str]]]:
    """Return {TABLE NAME: [row dict, ...]}."""
    return {name: [{h.strip().upper(): cell.strip() for h, cell in zip(grid[0], row)} for row in grid[1:]]
            for name, grid in read_grid(raw).items()}


def _number(text: str) -> float:
    return float(text.replace(",", "."))


def build_definitions(tables: dict[str, list[dict[str, str]]], source: str) -> dict:
    missing = {"BETRIEBSWTAB", "FORTTEXTE", "FARTTYP", "FARTTEXTEINDIVIDUELL"} - tables.keys()
    if missing:
        raise SgbdError(f"tables not found: {', '.join(sorted(missing))}")
    measurements = [
        {
            "name": r["NAME"],
            "addr": int(r["ADR"], 16),
            "signed": r["DATA_TYPE"] == "7",
            "factor": _number(r["FACT_A"]),
            "offset": _number(r["FACT_B"]),
            "unit": r["MEAS"],
            "de": r["LNAME"],
        }
        for r in tables["BETRIEBSWTAB"]
    ]
    faults = {}
    for r in tables["FORTTEXTE"]:
        code = f"{int(r['ORT'], 16):04X}"
        if code != "0000":
            # the text repeats the code in front: "0100  Luftmassenmesser"
            faults[code] = {"de": r["ORTTEXT"].removeprefix(code).strip(), "causes": [None] * 8}
    texts = {int(r["ARTNR"], 16): r["ARTTEXT"] for r in tables["FARTTEXTEINDIVIDUELL"]}
    for r in tables["FARTTYP"]:
        fault = faults.get(f"{int(r['ORT'], 16):04X}")
        if fault:
            refs = [int(r[f"BIT{b}"], 16) for b in range(8)]
            fault["causes"] = [texts.get(x) if x else None for x in refs]
    return {"source": source, "measurements": measurements, "faults": faults}


def extract(prg: Path, out: Path) -> dict:
    defs = build_definitions(read_tables(prg.read_bytes()), prg.stem.upper())
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(defs, ensure_ascii=False, indent=1), encoding="utf-8")
    return defs

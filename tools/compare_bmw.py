"""Compares the app's own decoding with BMW's programs, over the same replies.

    uv run python tools/compare_bmw.py            every part
    uv run python tools/compare_bmw.py --cases    only count the cases and check BMW's side

For development only, on a computer that has the BMW files in data/private/. No car is
involved: the replies are the ones the car once sent and made-up ones that go through every
fault code and every status byte. Texts are never compared word for word, because the app's
own are written anew. What is checked is that one BMW text always gets the same own text.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Callable, Iterator

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]

import bmw  # noqa: E402
import sgbd  # noqa: E402
from best2 import Best2Error, Interpreter, Program  # noqa: E402
from e39diag import chassis, decode, defs as defs_mod, ds2, kwp, modules  # noqa: E402
from e39diag.modules import NoAnswer  # noqa: E402

SCANS = Path(__file__).resolve().parent.parent / "logs" / "scans"
SHOWN = 5  # differences printed for one part


@dataclass(frozen=True)
class Unit:
    addr: int
    variant: str
    ident: str           # what the unit in the car answers to the ident request
    record: int = 0      # bytes stored for one fault; 0: the unit has no fault memory
    more: tuple[tuple[str, str], ...] = ()  # other requests of the program and their replies


UNITS = [
    Unit(kwp.DDE, "DDE40KW0", "", 27),
    Unit(0x56, "DSC57", "06 75 89 71 55 10 16 3c 06 01 08 03 18", 5, (("53", "02 65 95 00 02 02 84 22"),)),
    Unit(0xA4, "MRS4", "86 91 97 89 03 12 09 00 36 02 24 37", 9),
    Unit(0x80, "KOMBI39C", "f6 91 49 14 19 07 36 12 37 02 10 18 05 42", 3),
    Unit(0xD0, "LCM_III", "06 90 84 66 02 18 13 00 24 01 09 42", 2),
    Unit(0x44, "EWS3", "86 90 56 66 03 81 81 07 34 02 02 08", 2),
    Unit(0x00, "ZKE3", "86 92 21 52 21 05 22 e9 36 02 03 24", 2, (("00 00", "86 92 21 52 21 05 22 e9 36 02 03 24"),)),
    Unit(0x5B, "IHKA39_5", "86 91 66 41 60 03 50 10 36 02 21 63", 11),
    Unit(0x57, "LWS5_1B", "06 76 02 32 04 01 30 60 33 02 02 04", 3),
    Unit(0x50, "MFL2", "00 00 00 00 01 00 03 78 00 00 02 10"),
]
BY_VARIANT = {u.variant: u for u in UNITS}

Answer = Callable[[bytes], bytes | None]  # whole request without checksum -> whole reply, None: silence


# -- replies -----------------------------------------------------------------

def ds2_reply(addr: int, data: bytes) -> bytes:
    frame = bytes([addr, len(data) + 4, ds2.STATUS_OK]) + data
    return frame + bytes([ds2.xor(frame)])


def star_reply(data: bytes) -> bytes:
    frame = bytes([kwp.STAR_FMT, kwp.TESTER, kwp.DDE, len(data)]) + data
    return frame + bytes([ds2.xor(frame)])


def with_faults(unit: Unit, records: list[bytes]) -> Answer:
    """A unit that has these faults stored."""
    def dde(request: bytes) -> bytes | None:
        data = request[4:]
        if data[0] == 0x18:
            return star_reply(bytes([0x58, len(records)]) + b"".join(r[:3] for r in records))
        if data[0] == 0x17:
            found = next((r for r in records if r[:2] == data[1:3]), None)
            return found and star_reply(b"\x57\x02" + found[:2] + found[3:])
        return None

    def other(request: bytes) -> bytes | None:
        data = request[2:]
        fixed = {b"\0": unit.ident, **{bytes.fromhex(k): v for k, v in unit.more}}
        if data in fixed:
            return ds2_reply(unit.addr, bytes.fromhex(fixed[data]))
        if data[:1] != b"\x04":
            return None
        if unit.addr == 0xD0 and data[1] > 1:  # the lights have four blocks; the made-up faults are in the first
            return ds2_reply(unit.addr, bytes(31))
        count, page = bytes([len(records)]), data[1]
        if page == 0:
            return ds2_reply(unit.addr, count)
        if unit.addr == 0xA4:  # one fault at a time, by its number
            body = bytes([page]) + records[page - 1]
        elif unit.addr == 0x5B:  # two at a time, from the given one on
            body = count + b"".join(records[page - 1:page + 1])
        elif unit.addr == 0x00:  # all of them, without their number
            body = b"".join(records)
        else:
            body = count + b"".join(records)
        return ds2_reply(unit.addr, body)
    return dde if unit.addr == kwp.DDE else other


def recorded(log: list[dict[str, str]]) -> Answer:
    replies = {bytes.fromhex(e["tx"]): bytes.fromhex(e["rx"]) for e in log if e["rx"]}
    return replies.get


@dataclass
class Case:
    name: str
    answer: Answer
    codes: list[str] | None = None  # the faults BMW's program has to find, None: not known beforehand


def fault_cases(unit: Unit) -> Iterator[Case]:
    if not unit.record:
        return
    rnd = random.Random(unit.variant)  # the same replies on every run
    width = 2 if unit.addr == kwp.DDE else 1
    if width == 2:
        table = program(unit.variant).tables["FORTTEXTE"][1:]
        numbers = sorted({int(row[0], 16) for row in table if row[0].lower().startswith("0x")} | {0x1234})
    else:
        numbers = list(range(256))

    def record(number: int, status: int | None = None) -> bytes:
        rest = bytes(rnd.randrange(256) for _ in range(unit.record - width))
        if status is not None:
            rest = bytes([status]) * width + rest[width:]
        return number.to_bytes(width, "big") + rest

    def case(name: str, faults: list[bytes]) -> Case:
        return Case(f"{unit.variant} {name}: {' | '.join(f.hex(' ') for f in faults)}", with_faults(unit, faults),
                    [f[:width].hex().upper() for f in (reversed(faults) if unit.addr == 0xA4 else faults)])

    yield case("no fault", [])
    for n in numbers:
        for _ in range(4):
            yield case("code", [record(n)])
    if unit.record > width:
        for n in rnd.sample(numbers, min(6, len(numbers))):
            for status in range(256):
                yield case("status", [record(n, status)])
    for _ in range(150):
        yield case("several", [record(n) for n in rnd.sample(numbers, rnd.randint(2, 6))])


def car_cases(folder: Path = SCANS) -> Iterator[tuple[str, Case]]:
    """What the car itself answered, from the stored readings of the whole car."""
    for path in sorted(folder.glob("*.json")):
        for m in json.loads(path.read_text(encoding="utf-8"))["modules"]:
            if m["state"] == "ok" and m["variant"] in BY_VARIANT:
                yield m["variant"], Case(f"{m['variant']} car {path.stem}", recorded(m["log"]),
                                         [f["code"] for f in m["faults"]])


# -- BMW's side --------------------------------------------------------------

class ReplayLink(modules.CarLink):
    """Answers from memory, without a line to wait for. Still lets only reading through."""

    def __init__(self, addr: int, answer: Answer):
        super().__init__(None, addr)
        self.answer = answer

    def set_parameters(self, values: list[int]) -> None:
        pass  # no line, so no times

    def transmit(self, request: bytes) -> bytes:
        if self.addr == 0xA4 and request[2] == 0x95:  # BMW's airbag program logs in first, the app never does
            return ds2_reply(self.addr, b"")
        return super().transmit(request)

    def _exchange(self, request: bytes) -> bytes:
        reply = self.answer(request)
        if reply is None:
            raise NoAnswer("no reply")
        self.log.append({"tx": request.hex(" "), "rx": reply.hex(" ")})
        return reply


@lru_cache(None)
def program(name: str, suffix: str = ".prg") -> Program:
    path = bmw.find_file(bmw.SGBD_DIR, name, suffix)
    if path is None:
        raise SystemExit(f"{name}{suffix} is missing in {bmw.SGBD_DIR}")
    return Program(path)


def bmw_faults(unit: Unit, answer: Answer) -> list[dict]:
    sgbd = program(unit.variant)
    if "FS_LESEN" not in sgbd.jobs:
        return []
    sets = Interpreter(sgbd, ReplayLink(unit.addr, answer)).run("FS_LESEN")
    status = next((s["JOB_STATUS"] for s in reversed(sets) if "JOB_STATUS" in s), "no result")
    if status != "OKAY":
        raise Best2Error(f"refused: {status}")
    faults = [bmw.describe_fault(s, unit.addr == kwp.DDE) for s in sets if "F_ORT_NR" in s]
    for f in faults:
        if unit.addr == kwp.DDE and "nbekannt" in f["label"]["de"]:
            # for a code it does not know, BMW's program names the causes of another one; the app does not
            f["notes"] = [n for n in f["notes"] if n["de"] == "sporadischer Fehler"]
    return faults


def bmw_variant(addr: int, ident: bytes, more: dict[bytes, bytes]) -> str:
    def answer(request: bytes) -> bytes | None:
        data = ident if request[2:] == b"\0" else more.get(request[2:])
        return None if data is None else ds2_reply(addr, data)
    try:
        found = Interpreter(program(f"D_{addr:04X}", ".grp"), ReplayLink(addr, answer)).run("IDENTIFIKATION")
    except (modules.UnitError, NoAnswer):
        return ""
    return str(found[0].get("VARIANTE", "")).upper() if found else ""


def bmw_live(key: str, data: bytes) -> dict[str, float | None]:
    """The values of one live request, by channel name."""
    job = chassis.JOBS[key]
    unit = next(u for u in UNITS if u.addr == job.addr)

    def answer(request: bytes) -> bytes | None:
        return ds2_reply(job.addr, data if request[2:] == job.request else bytes.fromhex(unit.ident))
    sets = Interpreter(program(unit.variant), ReplayLink(job.addr, answer)).run(bmw.JOBS[key])
    results = {k: v for s in sets for k, v in s.items()}
    if results.get("JOB_STATUS") != "OKAY":
        raise Best2Error(f"refused: {results.get('JOB_STATUS')}")
    values = {c.name: float(results[bmw.RESULTS[c.name]]) for c in chassis.CHANNELS.values() if c.job == key}
    return {n: 1.0 - bool(v) if n in bmw.INVERTED else round(v, 4) for n, v in values.items()}


def ident_cases(unit: Unit) -> Iterator[bytes]:
    """The ident of the car, and the same with every single byte changed to every other value."""
    ident = bytes.fromhex(unit.ident)
    yield ident
    for i in range(len(ident)):
        for value in range(256):
            if value != ident[i]:
                yield ident[:i] + bytes([value]) + ident[i + 1:]


def live_cases(key: str) -> Iterator[bytes]:
    """Every value of every byte, and random replies."""
    size, rnd = chassis.JOBS[key].data, random.Random(key)
    yield bytes(size)
    for i in range(size):
        for value in range(256):
            yield bytes(rnd.randrange(256) for _ in range(i)) + bytes([value]) + bytes(
                rnd.randrange(256) for _ in range(size - i - 1))


# -- the app's own side ------------------------------------------------------

def own_values() -> dict[str, defs_mod.Measurement]:
    return defs_mod.read_values()


@lru_cache(None)
def definitions() -> defs_mod.Definitions:
    return defs_mod.load()


def own_faults(unit: Unit, answer: Answer) -> list[dict]:
    ask = ReplayLink(unit.addr, answer).ask
    if unit.addr == kwp.DDE:  # BMW's program does not look at the causes in the list
        return decode.engine_faults(ask, definitions(), listed_causes=False)
    return decode.read_faults(unit.variant, ask, definitions())


def own_variant(addr: int, ident: bytes, more: dict[bytes, bytes]) -> str:
    return decode.variant(addr, ident, more.get(b"\x53", b""))


# Each takes the same arguments as its bmw_ counterpart.
OWN: dict[str, Callable] = {"values": own_values, "faults": own_faults, "variant": own_variant, "live": decode.live}


# -- comparing ---------------------------------------------------------------

class TextMap:
    """Checks that one BMW text always gets the same own text, and never an empty one."""

    def __init__(self) -> None:
        self.seen: dict[tuple[str, str], str] = {}

    def problem(self, kind: str, german: str, own: str) -> str:
        if not own.strip():
            return f"{kind} '{german}' has no text"
        before = self.seen.setdefault((kind, german), own)
        return "" if before == own else f"{kind} '{german}' is once '{before}' and once '{own}'"


def compare_faults(expected: list[dict], got: list[dict], texts: TextMap) -> str:
    """What differs first, or an empty string."""
    if [f["code"] for f in expected] != [f["code"] for f in got]:
        return f"codes {[f['code'] for f in expected]} != {[f['code'] for f in got]}"
    for e, g in zip(expected, got):
        def values(f: dict) -> list:
            return [[(c["value"], c["unit"]["en"]) for c in group] for group in f["conditions"]]
        for what, a, b in (("present", e["present"], g["present"]), ("count", e["count"], g["count"]),
                           ("raw", e["raw"], g["raw"]), ("conditions", values(e), values(g)),
                           ("number of notes", len(e["notes"]), len(g["notes"]))):
            if a != b:
                return f"{e['code']} {what}: {a} != {b}"
        pairs = [(f"label {e['code']}", e["label"], g["label"])]
        pairs += [("note", a, b) for a, b in zip(e["notes"], g["notes"])]
        pairs += [("condition", a["label"], b["label"]) for x, y in zip(e["conditions"], g["conditions"])
                  for a, b in zip(x, y)]
        for kind, a, b in pairs:
            for lang in ("en", "cs"):
                if problem := texts.problem(f"{kind} ({lang})", a["de"], b[lang]):
                    return problem
    return ""


def compare_values(expected: dict, got: dict) -> str:
    if expected.keys() != got.keys():
        return f"names differ: {sorted(expected.keys() ^ got.keys())}"
    for name, a in expected.items():
        b = got[name]
        if a != b and (a is None or b is None or abs(a - b) > 1e-3):
            return f"{name}: {a} != {b}"
    return ""


@dataclass
class Result:
    part: str
    cases: int = 0
    faults: int = 0
    differences: int = 0
    shown: list[str] = field(default_factory=list)
    own: bool = False

    def differs(self, case: str, what: str) -> None:
        self.differences += 1
        if len(self.shown) < SHOWN:
            self.shown.append(f"{what}   [{case}]")


def check_faults(variant: str, own: Callable | None) -> Result:
    unit, texts = BY_VARIANT[variant], TextMap()
    result = Result(f"faults {variant}", own=own is not None)
    cases = [*fault_cases(unit), *(c for v, c in car_cases() if v == variant)]
    for case in cases:
        result.cases += 1
        expected = bmw_faults(unit, case.answer)
        result.faults += len(expected)
        # BMW's program leaves out the records it takes for empty, so it may find fewer, never others
        left = iter(case.codes or [])
        if not all(any(c == f["code"] for c in left) for f in expected):
            result.differs(case.name, f"BMW's program read {[f['code'] for f in expected]}, the reply is made wrongly")
        elif own and (problem := compare_faults(expected, own(unit, case.answer), texts)):
            result.differs(case.name, problem)
    return result


def check_variant(variant: str, own: Callable | None) -> Result:
    unit = BY_VARIANT[variant]
    result = Result(f"version {variant}", own=own is not None)
    more = {bytes.fromhex(k): bytes.fromhex(v) for k, v in unit.more}
    for i, ident in enumerate(ident_cases(unit)):
        result.cases += 1
        expected = bmw_variant(unit.addr, ident, more)
        if i == 0 and expected != variant:
            result.differs(ident.hex(" "), f"BMW's program says {expected or 'unknown'} for the unit of the car")
        if own:
            got = own(unit.addr, ident, more)
            # an own "unknown" is safe, a wrong version is not; the unit of the car has to be known
            if got != expected and (got or i == 0):
                result.differs(ident.hex(" "), f"{expected or 'unknown'} != {got or 'unknown'}")
    return result


def check_live(key: str, own: Callable | None) -> Result:
    result = Result(f"live {key}", own=own is not None)
    for data in live_cases(key):
        result.cases += 1
        expected = bmw_live(key, data)
        if own and (problem := compare_values(expected, own(key, data))):
            result.differs(data.hex(" "), problem)
    return result


def check_values(sgbd: str, own: Callable | None) -> Result:
    """The list of engine values against the table in BMW's file."""
    result = Result(f"values {sgbd}", own=own is not None)
    expected = bmw.measurements(json.loads((bmw.PRIVATE_DIR / "dde.json").read_text(encoding="utf-8")))
    result.cases = len(expected)
    if own:
        got = own()
        for name in sorted(expected.keys() ^ got.keys()):
            result.differs(name, "only in BMW's file" if name in expected else "not in BMW's file")
        for name in expected.keys() & got.keys():
            for what in ("addr", "signed", "factor", "offset"):
                a, b = getattr(expected[name], what), getattr(got[name], what)
                if a != b:
                    result.differs(name, f"{what}: {a} != {b}")
            if any(expected[name].unit[lang] != got[name].unit[lang] for lang in ("en", "cs")):
                result.differs(name, f"unit: {expected[name].unit} != {got[name].unit}")
    return result


def run(task: tuple[str, str, bool]) -> Result:
    kind, name, cases_only = task
    own = None if cases_only else OWN[kind]
    return {"values": check_values, "faults": check_faults, "variant": check_variant, "live": check_live}[kind](name, own)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cases", action="store_true", help="only count the cases and check BMW's side")
    parser.add_argument("--only", metavar="NAME", help="only the parts with this in their name, e.g. DSC57 or heat_io")
    parser.add_argument("--jobs", type=int, default=4, help="processes running at once (default 4)")
    parser.add_argument("--extract", type=Path, metavar="FOLDER", help="first copy BMW's files from EDIABAS/Ecu")
    args = parser.parse_args()
    if args.extract:
        sgbd.extract(args.extract / "D40M57A1.prg", bmw.PRIVATE_DIR / "dde.json")
        print(f"{bmw.copy_files(args.extract)} files copied to {bmw.SGBD_DIR}")
    if not bmw.SGBD_DIR.is_dir():
        raise SystemExit(f"The BMW files are missing in {bmw.SGBD_DIR}, see --extract.")
    tasks = [("values", "D40M57A1")]
    tasks += [("faults", u.variant) for u in UNITS if u.record]
    tasks += [("variant", u.variant) for u in UNITS if u.addr != kwp.DDE]
    tasks += [("live", key) for key in chassis.JOBS]
    tasks = [t for t in tasks if not args.only or args.only in t[1]]
    with ProcessPoolExecutor(args.jobs) as pool:
        results = list(pool.map(run, [(*t, args.cases) for t in tasks]))
    for r in results:
        state = f"{r.differences} DIFFERENT" if r.differences else "same" if r.own else "BMW's side only"
        print(f"{r.part:22} {r.cases:6} cases {r.faults or '':>6}{' faults' if r.faults else '       '}  {state}")
        for line in r.shown:
            print(f"    {line}")
    return 1 if any(r.differences for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())

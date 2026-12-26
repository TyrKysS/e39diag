"""Reads the faults of every control unit in the car, and clears them on request.

BMW's own programs (see best2) find out which version of a unit is fitted and
decode its faults. They run against a link that lets only known read requests
through, so even a surprising program cannot erase, code or switch anything.

Clearing does not use BMW's programs: clear_module sends one of the few fixed
requests in CLEAR and nothing else.
"""

from __future__ import annotations

import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import ds2, kwp
from .best2 import Best2Error, Interpreter, NoAnswer, Program
from .defs import PRIVATE_DIR, UNITS, Definitions
from .dde import VARIANT as DDE_SGBD, Fault, is_supported
from .sgbd import SgbdError
from .transport import PARITY_EVEN, Transport

SGBD_DIR = PRIVATE_DIR / "sgbd"


@dataclass(frozen=True)
class Module:
    addr: int
    en: str
    cs: str

    @property
    def group(self) -> str:
        return f"D_{self.addr:04X}"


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
NO_ODOMETER = 655350  # 0xFFFF * 10 km: the DDE did not store the mileage


class Blocked(Best2Error):
    pass


# DS2: ident, fault memory, extended ident. KWP2000*: idents, faults, fault detail, tester present.
DS2_READS = {0x00, 0x04, 0x53}
DS2_EXACT = {b"\x90\xff\xff"}  # airbag manufacturer data
KWP_READS = {0x18, 0x17, 0x1A, 0xA2, 0x3E}
DS2_LOGIN = 0x95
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
              and (request[2] in DS2_READS or request[2:] in DS2_EXACT
                   or request[2:] in LIVE_READS.get(addr, ())))
    if not ok:
        raise Blocked(f"request {request.hex(' ')} is not on the read-only list")


class CarLink:
    """Carries the requests of a BMW program to one control unit."""

    def __init__(self, t: Transport, addr: int):
        self.t, self.addr = t, addr
        self.timeout, self.pause, self.byte_gap = 0.5, 0.025, 0.0
        self.log: list[dict[str, str]] = []
        self._last = time.monotonic()  # the previous unit has only just finished talking

    def set_parameters(self, values: list[int]) -> None:
        concept, baud = (values + [0, 0])[:2]
        if concept not in (5, 6) or baud != 9600:
            raise NoAnswer(f"protocol {concept:#x} at {baud} Bd is not used in the E39")
        rest = (values + [0] * 9)[5:9]
        self.timeout = min(max(rest[0] / 1000, 0.3), 3.0)
        self.pause = min(rest[1] / 1000, 0.2)
        self.byte_gap = min(rest[3] / 1000, 0.01)

    def transmit(self, request: bytes) -> bytes:
        if len(request) > 2 and request[0] == self.addr and request[2] == DS2_LOGIN:
            # The airbag program logs in before reading. The login is never sent: the unit
            # either reports its faults without it, or the scan says it could not read them.
            reply = bytes([self.addr, 4, ds2.STATUS_OK])
            return reply + bytes([ds2.xor(reply)])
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

# What BMW's FS_LOESCHEN jobs send to the units found in this car. The airbag is left
# out on purpose. The lights keep their faults in blocks; these four are the ones shown.
CLEAR: dict[int, list[bytes]] = {
    kwp.DDE: [b"\x14\x00\x00"],
    **{addr: [b"\x05"] for addr in (0x56, 0x80, 0x44, 0x00, 0x5B, 0x57)},
    0xD0: [bytes([0x05, block]) for block in (1, 2, 3, 4)],
}
# The versions of the units these requests were checked for, against EDIABAS.
CLEAR_VARIANTS = {kwp.DDE: DDE_SGBD, 0x56: "DSC57", 0x80: "KOMBI39C", 0xD0: "LCM_III", 0x44: "EWS3",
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


# -- BMW files ---------------------------------------------------------------

def find_file(folder: Path, name: str, suffix: str) -> Path | None:
    wanted = (name + suffix).lower()
    return next((f for f in folder.iterdir() if f.name.lower() == wanted), None) if folder.is_dir() else None


def copy_files(source: Path, target: Path = SGBD_DIR) -> int:
    """Copy the files the scan needs, so it also works on a computer without EDIABAS."""
    target.mkdir(parents=True, exist_ok=True)
    programs = {f.stem.upper(): f for f in source.iterdir() if f.suffix.lower() == ".prg"}
    wanted = [programs[DDE_SGBD]] if DDE_SGBD in programs else []
    for m in MODULES:
        group = find_file(source, m.group, ".grp")
        if group is None or m.addr == kwp.DDE:
            continue
        wanted.append(group)
        # the variants a group can choose appear in it as plain names
        names = {n.decode("ascii").upper() for n in re.findall(rb"[A-Za-z0-9_]{2,12}(?=\0)", Program(group).code)}
        wanted += [programs[n] for n in sorted(names & programs.keys())]
    for f in wanted:
        shutil.copyfile(f, target / f.name)
    return len(wanted)


# -- results -----------------------------------------------------------------

PRESENT = {
    **dict.fromkeys(("Fehler momentan vorhanden", "Fehler aktuell vorhanden", "Fehler zur Zeit aktiv",
                     "Fehler aktiv"), True),
    **dict.fromkeys(("Fehler momentan nicht vorhanden", "Fehler nicht vorhanden", "Fehler zur Zeit nicht aktiv",
                     "Fehler nicht aktiv", "Fehler inaktiv"), False),
}
NOISE = {"", "--", "-", "nicht belegt", "Fehler nicht sporadisch", "Fehler ist nicht sporadisch"}
# The DSC lists the state of every function; only the ones that were switched on matter.
QUIET = re.compile(r"(-Regelung|ACB|HBA|ECD|HDC) passiv$|nicht passiv geschaltet$|^BLS nicht betaetigt$")


def read_texts(path: Path = PRIVATE_DIR / "module_texts.txt") -> dict[str, tuple[str, str]]:
    """German text -> (English, Czech), one 'de|en|cs' per line."""
    texts = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("#"):
                de, en, cs = line.split("|")
                texts[de] = (en, cs)
    return texts


class Texts:
    def __init__(self, defs: Definitions, texts: dict[str, tuple[str, str]]):
        self.defs, self.texts = defs, texts

    def get(self, german: str) -> dict[str, str]:
        german = " ".join(german.split())
        en, cs = self.texts.get(german) or self.defs.texts.get(german) or (german, german)
        return {"en": en, "cs": cs, "de": german}


def describe_fault(result: dict, dde: bool, texts: Texts) -> dict:
    """One result set of FS_LESEN -> what the app shows."""
    number = int(result["F_ORT_NR"]) & 0xFFFF
    code = f"{number:04X}" if dde else f"{number:02X}"
    known = texts.defs.faults.get(code) if dde else None
    present, notes = None, []
    count = int(result.get("F_ART_ANZ", 0) or 0)
    for i in range(1, min(count, 20) + 1):
        text = " ".join(str(result.get(f"F_ART{i}_TEXT", "")).split())
        if text in PRESENT:
            present = PRESENT[text]
        elif text not in NOISE and not QUIET.search(text) and texts.get(text) not in notes:
            notes.append(texts.get(text))
    # Values stored with the fault. A unit can keep several sets: the first time, the last time...
    conditions: list[list[dict]] = []
    for i in range(1, 20):
        text, value = str(result.get(f"F_UW{i}_TEXT", "--")).strip(), result.get(f"F_UW{i}_WERT")
        unit = str(result.get(f"F_UW{i}_EINH", "")).strip()
        if text in NOISE or "nbekannt" in text or not isinstance(value, (int, float)):
            continue
        if text == "Fehler aufgetreten bei" and value >= NO_ODOMETER:
            continue
        if not conditions or any(c["label"]["de"] == text for c in conditions[-1]):
            conditions.append([])
        if "=" in unit:
            unit = "-"  # "1=ein / 0=aus"
        en, cs = UNITS.get(unit, ("", "") if unit.startswith("-") else (unit, unit))
        conditions[-1].append({"label": texts.get(text), "value": round(value, 1), "unit": {"en": en, "cs": cs}})
    raw = result.get("F_HEX_CODE", b"")
    return {"code": code, "label": known.label if known else texts.get(str(result.get("F_ORT_TEXT", ""))),
            "present": present, "count": int(result.get("F_HFK", 0) or 0), "notes": notes,
            "conditions": conditions, "raw": raw.hex(" ") if isinstance(raw, bytes) else ""}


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


def add_causes(report: Report, defs: Definitions) -> None:
    """The DDE's short fault list names causes too; use them where the detail gave none."""
    lists = [bytes.fromhex(e["rx"])[4:-1] for e in report.log if bytes.fromhex(e["tx"])[4] == 0x18]
    status = {d[i:i + 2].hex().upper(): d[i + 2] for d in lists if d[:1] == b"\x58"
              for i in range(2, len(d) - 2, 3)}
    for f in report.faults:
        if not f["notes"] and f["code"] in status:
            f["notes"] = Fault(f["code"], status[f["code"]]).describe(defs)["causes"]


def is_present(link: CarLink) -> None:
    """Raise NoAnswer if the unit does not reply to an ident request."""
    rounds = 3 if link.addr in ALWAYS_FITTED else 1
    for i in range(rounds):
        try:
            link.transmit(bytes([link.addr, 4, 0]))
            return
        except NoAnswer:
            if i == rounds - 1:
                raise
            time.sleep(0.3)


def read_variant(link: CarLink, folder: Path) -> str:
    """The version of the unit, found by BMW's own group file."""
    name = f"D_{link.addr:04X}"
    group = find_file(folder, name, ".grp")
    if group is None:
        raise SgbdError(f"{name}.grp is missing, run 'e39diag extract'")
    found = Interpreter(Program(group), link).run("IDENTIFIKATION")
    variant = str(found[0].get("VARIANTE", "")).upper() if found else ""
    if not variant:
        raise Best2Error("the control unit version is not known")
    return variant


def identify(t: Transport, addr: int, folder: Path = SGBD_DIR) -> str:
    link = CarLink(t, addr)
    is_present(link)
    return read_variant(link, folder)


def scan_module(t: Transport, module: Module, texts: Texts, folder: Path = SGBD_DIR) -> Report:
    report = Report(module)
    link = CarLink(t, module.addr)
    report.log = link.log
    dde = module.addr == kwp.DDE
    try:
        if dde:
            ident = link.transmit(bytes([kwp.STAR_FMT, kwp.DDE, kwp.TESTER, 2, 0x1A, 0x80]))
            if not is_supported(ident[4:-1]):
                raise Best2Error("this engine control unit is not supported")
            report.variant = DDE_SGBD
        else:
            is_present(link)
            report.state = "failed"
            report.variant = read_variant(link, folder)
        path = find_file(folder, report.variant, ".prg")
        if path is None:
            raise SgbdError(f"{report.variant}.prg is missing, run 'e39diag extract'")
        program = Program(path)
        if "FS_LESEN" not in program.jobs:
            report.state = "ok"  # units without a fault memory
            return report
        sets = Interpreter(program, link).run("FS_LESEN")
        status = next((str(s["JOB_STATUS"]) for s in reversed(sets) if "JOB_STATUS" in s), "no result")
        if status != "OKAY":
            raise Best2Error(f"the control unit refused: {status}")
        report.faults = [describe_fault(s, dde, texts) for s in sets if "F_ORT_NR" in s]
        if dde:
            add_causes(report, texts.defs)
        report.state = "ok"
    except NoAnswer as e:
        if module.addr in ALWAYS_FITTED:
            report.state = "failed"
        report.error = "" if report.state == "silent" else str(e)
    except (Best2Error, SgbdError, IndexError, ValueError) as e:
        report.state, report.error = "failed", str(e)
    return report


def scan(t: Transport, defs: Definitions, texts: dict[str, tuple[str, str]], folder: Path = SGBD_DIR,
         progress: Callable[[int, Module], None] = lambda done, module: None,
         only: set[int] | None = None) -> list[Report]:
    if find_file(folder, DDE_SGBD, ".prg") is None:
        raise SgbdError(f"BMW files are missing in {folder}. Run 'e39diag extract' on the PC with EDIABAS.")
    t.configure(9600, PARITY_EVEN)
    reports = []
    for i, module in enumerate(MODULES):
        if only is not None and module.addr not in only:
            continue
        progress(i, module)
        reports.append(scan_module(t, module, Texts(defs, texts), folder))
    return reports

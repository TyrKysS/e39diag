"""The interpreter for BMW's programs that the comparison tool uses, on small programs assembled here."""

import struct
import sys
from pathlib import Path

import pytest

from e39diag.modules import CarLink
from e39diag.sim import SimTransport

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import best2  # noqa: E402
import bmw  # noqa: E402
import sgbd  # noqa: E402
from best2 import Best2Error, Interpreter, Program  # noqa: E402

B0, I0, S1, S2, F0, F1 = 0x00, 0x10, 0x1D, 0x1E, 0x24, 0x25


def s(value) -> tuple[int, bytes]:
    data = value.encode() + b"\0" if isinstance(value, str) else value
    return 8, struct.pack("<H", len(data)) + data


def op(code, a=(0, b""), b=(0, b"")) -> bytes:
    return bytes([code, a[0] << 4 | b[0]]) + a[1] + b[1]


def reg(mode, r):
    return mode, bytes([r])


def idx(r, i):
    return 9, bytes([r]) + struct.pack("<H", i)


EOJ = op(0x1D)
SETUP = op(0x28, s(struct.pack("<9H", 6, 9600, 0x80, 0, 0, 500, 0, 20, 0))) + EOJ
IDENT = op(0x2A, reg(1, S1), s(b"\x80\x04\x00")) + op(0x39, s("VARIANTE"), s("TESTUNIT")) + EOJ
FAULTS = (
    op(0x2A, reg(1, S1), s(b"\x80\x05\x04\x01"))      # ask for faults
    + op(0x7B, s("FORTTEXTE"))                        # look the code up
    + op(0x00, reg(2, B0), idx(S1, 4))
    + op(0x79, reg(1, S2), reg(2, B0))
    + op(0x7C, s("ORT"), reg(1, S2))
    + op(0x7D, reg(1, S2), s("TEXT"))
    + op(0x34, s("F_ORT_NR"), reg(2, B0)) + op(0x39, s("F_ORT_TEXT"), reg(1, S2))
    + op(0x34, s("F_ART_ANZ"), (5, b"\x02"))
    + op(0x39, s("F_ART1_TEXT"), s("Fehler momentan vorhanden"))
    + op(0x39, s("F_ART2_TEXT"), s("Grund"))
    + op(0x40) + op(0x39, s("JOB_STATUS"), s("OKAY")) + EOJ)


def build(jobs: dict[str, bytes], table=(("ORT", "TEXT"), ("0xCE", "Teil"), ("0xXY", "unbekannt"))) -> bytes:
    body, starts = b"", {}
    for name, code in jobs.items():
        starts[name] = 0xA0 + len(body)
        body += code
    cells = 0xA0 + len(body)
    body += b"".join(c.encode() + b"\0" for row in table for c in row)
    tables = 0xA0 + len(body)
    body += struct.pack("<I", 1) + b"FortTexte".ljust(0x40, b"\0") + struct.pack("<4I", cells, 0, 2, len(table) - 1)
    directory = 0xA0 + len(body)
    body += b"".join(n.encode().ljust(0x40, b"\0") + struct.pack("<I", a) for n, a in starts.items())
    head = bytearray(0xA0)
    head[:15] = b"@EDIABAS OBJECT"
    struct.pack_into("<II", head, 0x84, tables, directory + 0)
    coded = bytes(b ^ 0xF7 for b in body)
    at = directory - 0xA0
    return bytes(head) + coded[:at] + struct.pack("<I", len(jobs)) + coded[at:]


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "d_0080.GRP").write_bytes(build({"INITIALISIERUNG": SETUP, "IDENTIFIKATION": IDENT}))
    (tmp_path / "testunit.prg").write_bytes(
        build({"INITIALISIERUNG": SETUP, "FS_LESEN": FAULTS, "FS_LOESCHEN": EOJ}))
    return tmp_path


def program(tmp_path, code):
    (tmp_path / "x.prg").write_bytes(build({"INITIALISIERUNG": EOJ, "FS_LESEN": code}))
    return Program(tmp_path / "x.prg")


class Link(CarLink):
    def set_parameters(self, values):
        pass


def test_the_fault_is_read_and_described(folder):
    link = Link(SimTransport(modules=True), 0x80)
    assert Interpreter(Program(folder / "d_0080.GRP"), link).run("IDENTIFIKATION")[0]["VARIANTE"] == "TESTUNIT"
    results = Interpreter(Program(folder / "testunit.prg"), link).run("FS_LESEN")
    (f,) = [bmw.describe_fault(r, False) for r in results if "F_ORT_NR" in r]
    assert (f["code"], f["label"]["de"], f["present"]) == ("CE", "Teil", True)
    assert [n["de"] for n in f["notes"]] == ["Grund"]


def test_only_reading_jobs_run(folder):
    with pytest.raises(Best2Error, match="not allowed"):
        Interpreter(Program(folder / "testunit.prg"), Link(SimTransport(), 0x80)).run("FS_LOESCHEN")


def test_float_registers_do_not_touch_strings(tmp_path):
    code = (op(0x00, reg(1, S1), s("keep")) + op(0x3A, reg(1, F1), s("2,5")) + op(0x00, reg(1, F0), reg(1, F1))
            + op(0x3D, reg(1, F0), reg(1, F1)) + op(0x38, s("R"), reg(1, F0)) + op(0x39, s("T"), reg(1, S1)) + EOJ)
    assert Interpreter(program(tmp_path, code), None).run("FS_LESEN") == [{"R": 6.25, "T": "keep"}]


def test_unknown_instruction_and_endless_loop_stop(tmp_path, monkeypatch):
    with pytest.raises(Best2Error, match="unknown instruction"):
        Interpreter(program(tmp_path, b"\xf0\x00"), None).run("FS_LESEN")
    monkeypatch.setattr(best2, "MAX_STEPS", 1000)
    with pytest.raises(Best2Error, match="does not finish"):
        Interpreter(program(tmp_path, op(0x0B, (7, struct.pack("<i", -6)))), None).run("FS_LESEN")


def test_reading_past_the_buffer_is_an_error(tmp_path):
    with pytest.raises(Best2Error, match="too short"):
        Interpreter(program(tmp_path, op(0x00, reg(2, B0), idx(S1, 1024)) + EOJ), None).run("FS_LESEN")


def test_conditions_are_grouped_by_occurrence():
    r = {"F_ORT_NR": 1, "F_ORT_TEXT": "Teil"}
    for i, (name, v) in enumerate([("A", 1), ("B", 2), ("A", 3), ("B", 4)], start=1):
        r |= {f"F_UW{i}_TEXT": name, f"F_UW{i}_WERT": v, f"F_UW{i}_EINH": "km"}
    groups = bmw.describe_fault(r, False)["conditions"]
    assert [[c["value"] for c in g] for g in groups] == [[1, 2], [3, 4]]


def test_mileage_that_was_not_stored_is_left_out():
    r = {"F_ORT_NR": 1, "F_UW1_TEXT": "Fehler aufgetreten bei", "F_UW1_WERT": 655350.0, "F_UW1_EINH": "km"}
    assert bmw.describe_fault(r, False)["conditions"] == []


def test_sgbd_tables():
    cells = b"NAME\0TEXT\0A\0gr\xfcn\0"
    body = cells + struct.pack("<I", 1) + b"tab".ljust(0x40, b"\0") + struct.pack("<4I", 0xA0, 0, 2, 1)
    head = bytearray(0xA0)
    head[:15] = b"@EDIABAS OBJECT"
    struct.pack_into("<I", head, 0x84, 0xA0 + len(cells))
    raw = bytes(head) + bytes(b ^ 0xF7 for b in body)
    assert sgbd.read_tables(raw) == {"TAB": [{"NAME": "A", "TEXT": "grün"}]}
    with pytest.raises(sgbd.SgbdError):
        sgbd.read_tables(b"something else")

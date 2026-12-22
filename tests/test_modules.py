"""The SGBD interpreter and the whole-car scan, on small programs assembled here."""

import struct

import pytest

from e39diag import best2, modules, sim
from e39diag.best2 import Best2Error, Interpreter, NoAnswer, Program
from e39diag.defs import Definitions, load as defs_load
from e39diag.modules import Blocked, CarLink, Module, check_request, describe_fault, scan_module, Texts
from e39diag.sim import SimDde, SimTransport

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


DEFS = Definitions()
TEXTS = Texts(DEFS, {"Teil": ("Part", "Díl")})


def program(tmp_path, code):
    (tmp_path / "x.prg").write_bytes(build({"INITIALISIERUNG": EOJ, "FS_LESEN": code}))
    return Program(tmp_path / "x.prg")


def test_scan_finds_the_variant_and_decodes_the_fault(folder):
    t = SimTransport(modules=True)
    r = scan_module(t, Module(0x80, "Cluster", "Budíky"), TEXTS, folder)
    assert (r.state, r.variant, r.error) == ("ok", "TESTUNIT", "")
    (f,) = r.faults
    assert (f["code"], f["label"]["cs"], f["present"]) == ("CE", "Díl", True)
    assert [n["en"] for n in f["notes"]] == ["Grund"]  # no translation: German stays
    assert r.as_dict()["log"][-1]["tx"] == "80 05 04 01"


def test_absent_unit_is_silent_not_an_error(folder):
    r = scan_module(SimTransport(modules=True), Module(0x7F, "Navigation", "Navigace"), TEXTS, folder)
    assert (r.state, r.error, r.faults) == ("silent", "", [])


def test_only_reading_jobs_run(folder):
    with pytest.raises(Best2Error, match="not allowed"):
        Interpreter(Program(folder / "testunit.prg"), CarLink(SimTransport(), 0x80)).run("FS_LOESCHEN")


@pytest.mark.parametrize("request_hex", [
    "80 04 05",                 # clear faults
    "80 05 0c 01",              # drive an output
    "80 06 07 00 01",           # write memory
    "d0 04 00",                 # another unit
    "80 09 00",                 # wrong length
    "b8 80 f1 03 14 ff ff",     # KWP clear faults
    "b8 80 f1 02 10 85",        # KWP programming session
    "",
])
def test_anything_but_reading_is_blocked(request_hex):
    with pytest.raises(Blocked):
        check_request(bytes.fromhex(request_hex), 0x80)


def test_reading_is_allowed():
    for r in ("80 04 00", "80 05 04 01", "80 04 53", "b8 80 f1 04 18 00 00 00", "b8 80 f1 03 17 35 05"):
        check_request(bytes.fromhex(r), 0x80)


def test_airbag_login_never_reaches_the_car():
    class Wire(SimTransport):
        def write(self, data, byte_gap=0.0):
            raise AssertionError("sent")
    assert CarLink(Wire(), 0xA4).transmit(bytes.fromhex("a4 08 95 01 02 03 04")) == bytes.fromhex("a4 04 a0 00")


def test_damaged_reply_is_no_answer():
    t = SimTransport(modules=True)
    real = t.read
    t.read = lambda n, timeout: real(n, timeout).replace(b"\xf6", b"\xf7")
    with pytest.raises(NoAnswer):
        CarLink(t, 0x80).transmit(b"\x80\x04\x00")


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
    groups = describe_fault(r, False, TEXTS)["conditions"]
    assert [[c["value"] for c in g] for g in groups] == [[1, 2], [3, 4]]


@pytest.mark.skipif(not modules.SGBD_DIR.is_dir(), reason="BMW files are only on the owner's computers")
def test_whole_car_with_the_real_bmw_programs():
    defs = defs_load()
    t = SimTransport(SimDde(defs=defs), modules=True)
    found = {r.module.addr: r for r in modules.scan(t, defs, {})}
    assert {a: r.variant for a, r in found.items() if r.state == "ok"} == {
        0x12: "DDE40KW0", 0x56: "DSC57", 0xA4: "MRS4", 0x80: "KOMBI39C", 0xD0: "LCM_III", 0x44: "EWS3",
        0x5B: "IHKA39_5", 0x00: "ZKE3"}
    assert found[0x60].state == "failed" and "NACK" in found[0x60].error
    engine = {f["code"]: f["present"] for f in found[0x12].faults}
    assert engine == {"3505": True, "0404": False}
    assert [f["code"] for f in found[0xD0].faults] == ["79"]


class DeafAtFirst(SimTransport):
    """Swallows the first requests, as a busy unit would."""

    def __init__(self, deaf: int):
        super().__init__(modules=True)
        self.deaf = deaf

    def write(self, data, byte_gap=0.0):
        if self.deaf:
            self.deaf -= 1
        else:
            super().write(data, byte_gap)


class Garbled(SimTransport):
    """Reads the first requests back with a damaged first byte, as seen on the car."""

    def __init__(self, bad: int):
        super().__init__(modules=True)
        self.bad = bad

    def write(self, data, byte_gap=0.0):
        if self.bad:
            self.bad -= 1
            self._rx = bytes([data[0] << 1 & 0xFF]) + data[1:]
        else:
            super().write(data, byte_gap)


@pytest.mark.parametrize("bad, works", [(3, True), (4, False)])
def test_damaged_request_is_repeated(bad, works):
    link = modules.CarLink(Garbled(bad), 0x56)
    if works:
        assert link.transmit(bytes.fromhex("56 04 00"))[:1] == b"\x56"
    else:
        with pytest.raises(modules.NoAnswer):
            link.transmit(bytes.fromhex("56 04 00"))
    assert len(link.log) == 4


def test_unit_that_is_always_fitted_gets_more_chances(folder):
    r = scan_module(DeafAtFirst(3), Module(0x80, "Cluster", "Budíky"), TEXTS, folder)
    assert r.state == "ok" and [e["rx"] for e in r.log[:3]] == ["", "", ""]


def test_unit_that_is_always_fitted_is_never_reported_as_missing(folder):
    r = scan_module(DeafAtFirst(99), Module(0x80, "Cluster", "Budíky"), TEXTS, folder)
    assert r.state == "failed" and r.error


def test_mileage_that_was_not_stored_is_left_out():
    r = {"F_ORT_NR": 1, "F_UW1_TEXT": "Fehler aufgetreten bei", "F_UW1_WERT": 655350.0, "F_UW1_EINH": "km"}
    assert describe_fault(r, False, TEXTS)["conditions"] == []


def test_clear_sends_exactly_what_bmw_sends():
    class Wire(SimTransport):
        sent = []

        def write(self, data, byte_gap=0.0):
            self.sent.append(data.hex(" "))
            super().write(data, byte_gap)

    t = Wire(modules=True)
    for addr in (0x12, 0x56, 0x80, 0xD0):
        assert modules.clear_module(t, addr, modules.CLEAR_VARIANTS[addr]) == ""
    assert t.sent == ["b8 12 f1 03 14 00 00 4c", "56 04 05 57", "80 04 05 81",
                      "d0 05 05 01 d1", "d0 05 05 02 d2", "d0 05 05 03 d3", "d0 05 05 04 d4"]
    with pytest.raises(Blocked):
        modules.clear_module(t, 0xA4, "MRS4")
    assert "version" in modules.clear_module(t, 0x80, "KOMBI46R")
    assert len(t.sent) == 7
    assert modules.CLEAR_VARIANTS.keys() == modules.CLEAR.keys()


def test_a_unit_that_refuses_to_clear_is_reported(monkeypatch):
    monkeypatch.setattr(modules, "CLEAR_TIMEOUT", 0.01)
    monkeypatch.delitem(sim.MODULES, 0x57)  # the simulated steering angle sensor stays silent here
    assert "no reply" in modules.clear_module(SimTransport(modules=True), 0x57, "LWS5_1B")

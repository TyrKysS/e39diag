"""Reading and clearing the faults of the whole car, on the simulator."""

import pytest

from e39diag import modules, sim
from e39diag.defs import load
from e39diag.modules import Blocked, CarLink, Module, NoAnswer, check_request, scan_module
from e39diag.sim import SimDde, SimTransport

DEFS = load()
CLUSTER = Module(0x80, "Cluster", "Budíky")


def test_the_whole_simulated_car():
    found = {r.module.addr: r for r in modules.scan(SimTransport(SimDde(defs=DEFS), modules=True), DEFS)}
    assert {a: r.variant for a, r in found.items() if r.state == "ok"} == {
        0x12: "DDE40KW0", 0x56: "DSC57", 0xA4: "MRS4", 0x80: "KOMBI39C", 0xD0: "LCM_III", 0x44: "EWS3",
        0x5B: "IHKA39_5", 0x00: "ZKE3", 0x57: "LWS5_1B"}
    engine = {f["code"]: f["present"] for f in found[0x12].faults}
    assert engine == {"3505": True, "0404": False}
    assert [f["code"] for f in found[0xD0].faults] == ["79"]
    (f,) = found[0x80].faults
    assert (f["code"], f["label"]["en"], f["count"]) == ("CE", "Outside temperature sensor", 2)
    assert found[0x7F].as_dict() | {"log": 0} == {"addr": "7F", "name": {"en": "Navigation", "cs": "Navigace"},
                                                 "state": "silent", "variant": "", "faults": [], "error": "", "log": 0}


def test_a_unit_that_is_not_known_is_never_guessed():
    r = scan_module(SimTransport(modules=True), Module(0x60, "Parking sensors", "Parkovací senzory"), DEFS)
    assert (r.state, r.variant, r.faults, r.error) == ("failed", "", [], modules.NOT_SUPPORTED)


def test_a_refused_request_is_reported(monkeypatch):
    monkeypatch.delitem(sim.MODULES[0x80], "04 01")
    r = scan_module(SimTransport(modules=True), CLUSTER, DEFS)
    assert (r.state, r.error) == ("failed", "the unit refused the request")


def test_a_reply_that_ends_early_is_reported(monkeypatch):
    monkeypatch.setitem(sim.MODULES[0x80], "04 01", "02 ce 04 02")
    r = scan_module(SimTransport(modules=True), CLUSTER, DEFS)
    assert (r.state, r.faults, r.error) == ("failed", [], "reply is too short")


@pytest.mark.parametrize("request_hex", [
    "80 04 05",                 # clear faults
    "80 08 95 01 02 03 04",     # log in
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


def test_damaged_reply_is_no_answer():
    t = SimTransport(modules=True)
    real = t.read
    t.read = lambda n, timeout: real(n, timeout).replace(b"\xf6", b"\xf7")
    with pytest.raises(NoAnswer):
        CarLink(t, 0x80).transmit(b"\x80\x04\x00")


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


def test_unit_that_is_always_fitted_gets_more_chances():
    r = scan_module(DeafAtFirst(3), CLUSTER, DEFS)
    assert r.state == "ok" and [e["rx"] for e in r.log[:3]] == ["", "", ""]


def test_unit_that_is_always_fitted_is_never_reported_as_missing():
    r = scan_module(DeafAtFirst(99), CLUSTER, DEFS)
    assert r.state == "failed" and r.error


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

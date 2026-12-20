"""Definitions, DDE reading, the background session and the web API. No BMW data needed."""

import struct
import time

import pytest
from fastapi.testclient import TestClient

from e39diag import modules, sgbd
from e39diag.dde import Dde, Fault
from e39diag.defs import Definitions
from e39diag.kwp import KwpTimeout
from e39diag.session import Session
from e39diag.sim import SimDde, SimTransport
from e39diag.web import create_app

RAW = {
    "source": "TEST",
    "measurements": [
        {"name": n, "addr": a, "signed": s, "factor": f, "offset": o, "unit": u, "de": n}
        for n, a, s, f, o, u in [
            ("dzmNmit", 1, False, 1, 0, "1/min"), ("anmWTF", 2, False, 0.1, -273.14, "Grad C"),
            ("dzmzMk2", 3, True, 0.01, 0, "mm^3"), ("mrmKM_akt", 4, False, 10, 0, "km")]
    ],
    "faults": {"3505": {"de": "Teil", "causes": [None] * 7 + ["Grund"]}},
}
DEFS = Definitions.build(RAW, {("c", "Grund"): ("Reason", "Důvod")})
APP = {"X-E39diag": "1"}


def make_session(tmp_path, transport=None, simulated=True):
    return Session(DEFS, transport or (lambda: SimTransport(SimDde(defs=DEFS), delay=0.005)),
                   tmp_path / "recordings", simulated=simulated)


def until(check, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return
        time.sleep(0.01)
    raise AssertionError("condition not reached in time")


def test_decode_values_seen_on_the_car():
    assert DEFS.measurements["anmWTF"].decode(0x0B16) == pytest.approx(10.66)
    assert DEFS.measurements["dzmzMk2"].decode(0xFFFF) == pytest.approx(-0.01)
    assert DEFS.measurements["mrmKM_akt"].decode(0xFFFF) is None
    assert DEFS.measurements["dzmNmit"].decode(0x7FFF) is None


def test_status_byte_is_a_list_of_causes():
    d = Fault("3505", 0x80).describe(DEFS)
    assert [c["en"] for c in d["causes"]] == ["Reason"]
    assert "bit 0" in Fault("3505", 0x01).describe(DEFS)["causes"][0]["en"]
    assert Fault("ABCD", 0).describe(DEFS)["label"]["en"] == "Unknown fault"


def test_unsupported_address_does_not_spoil_the_others():
    ecu = SimDde(defs=DEFS)
    del ecu.by_addr[4]
    dde = Dde(SimTransport(ecu), DEFS)
    dde.connect()
    values = dde.read(["dzmNmit", "mrmKM_akt", "anmWTF"])
    assert set(values) == {"dzmNmit", "anmWTF"}
    assert dde.unsupported == {"mrmKM_akt"}


def test_dde_ignores_requests_without_byte_gap():
    t = SimTransport(SimDde(defs=DEFS))
    t.write(bytes.fromhex("b812f1021a80c3"))
    assert t.read(1, 0.1) == b""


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


def test_session_reconnects_after_the_link_drops(tmp_path, monkeypatch):
    monkeypatch.setattr("e39diag.session.RETRY_SECONDS", 0.01)
    made = []

    def open_transport():
        made.append(SimTransport(SimDde(defs=DEFS), delay=0.005))
        return made[-1]

    s = make_session(tmp_path, open_transport)
    s.start()
    try:
        until(lambda: s.state == "connected" and s.samples_since(0)[1])

        def dead(*args, **kwargs):
            raise KwpTimeout("no reply from ECU")
        made[0].write = dead
        until(lambda: len(made) > 1 and s.state == "connected")
        assert len(s.faults()) == 2
    finally:
        s.stop()


def test_web_api(tmp_path):
    with TestClient(create_app(make_session(tmp_path))) as c:
        until(lambda: c.get("/api/status").json()["state"] == "connected")
        assert c.post("/api/faults").status_code == 403  # sent by another website
        assert c.get("/api/status", headers={"Host": "evil.example"}).status_code == 400
        codes = [f["code"] for f in c.post("/api/faults", headers=APP).json()["faults"]]
        assert codes == ["3505", "0404"]
        picked = c.post("/api/channels", headers=APP, json={"names": ["anmWTF", "nope"]}).json()
        assert picked == {"selected": ["anmWTF"]}

        c.post("/api/recording", headers=APP, json={"lang": "en"})
        until(lambda: c.get("/api/status").json()["recording"]["rows"] > 2)
        name = c.delete("/api/recording", headers=APP).json()["file"]
        lines = c.get(f"/api/recordings/{name}").content.decode("utf-8-sig").splitlines()
        assert lines[0] == "t [s];anmWTF [°C]"
        assert lines[1].startswith("0,00;")
        assert c.get("/api/recordings/..%2fsecret.csv").status_code == 404
        assert "<title>" in c.get("/").text


def test_whole_car_scan_is_saved_and_shown_again(tmp_path, monkeypatch):
    def scan(t, defs, texts, folder=None, progress=None, only=None):
        return [modules.Report(modules.Module(0x80, "Cluster", "Budíky"), "ok", "KOMBI39C")]
    monkeypatch.setattr(modules, "scan", scan)
    with TestClient(create_app(make_session(tmp_path))) as c:
        until(lambda: c.get("/api/status").json()["state"] == "connected")
        assert c.get("/api/scan").json() is None
        assert c.post("/api/scan").status_code == 403
        done = c.post("/api/scan", headers=APP).json()
        assert done["modules"][0]["variant"] == "KOMBI39C"
        assert c.get("/api/scan").json() == done
        assert c.get("/api/status").json()["scan"] is None
        until(lambda: c.post("/api/faults", headers=APP).status_code == 200)  # live reading goes on


def test_cylinder_corrections_need_the_test(tmp_path):
    ecu = SimDde(defs=DEFS)
    with TestClient(create_app(make_session(tmp_path, lambda: SimTransport(ecu, delay=0.005)))) as c:
        until(lambda: c.get("/api/status").json()["state"] == "connected")
        s = c.app.state.session
        until(lambda: s.samples_since(0)[1])
        assert not any("dzmzMk2" in x["v"] for x in s.samples_since(0)[1])
        assert c.post("/api/cylinder-test", json={"on": True}).status_code == 403
        assert c.post("/api/cylinder-test", headers=APP, json={"on": True}).json()["cylinder_test"]
        until(lambda: any(x["v"].get("dzmzMk2") for x in s.samples_since(0)[1]))
    assert not ecu.cylinder_test  # closing the app ends it


def test_one_missed_reply_is_repeated():
    t = SimTransport(SimDde(defs=DEFS))
    dde = Dde(t, DEFS)
    dde.connect()
    write, lost = t.write, []

    def lossy(data, gap=0.0):
        if lost:
            write(data, gap)
        else:
            lost.append(data)
    t.write = lossy
    assert "dzmNmit" in dde.read(["dzmNmit"]) and dde.missed == 1


def fake_scan(calls):
    def scan(t, defs, texts, folder=None, progress=None, only=None):
        calls.append(only)
        out = []
        for m in modules.MODULES:
            if only is None or m.addr in only:
                faults = [{"code": "1"}] if m.addr in (0x80, 0x44, 0xA4) and m.addr not in t.cleared else []
                out.append(modules.Report(m, "failed" if m.addr == 0x56 else "ok", "X", faults))
        return out
    return scan


def test_only_the_chosen_units_are_cleared(tmp_path, monkeypatch):
    calls, t = [], SimTransport(SimDde(defs=DEFS), delay=0.005, modules=True)
    monkeypatch.setattr(modules, "scan", fake_scan(calls))
    monkeypatch.setattr("e39diag.session.CLEAR_SETTLE", 0)
    with TestClient(create_app(make_session(tmp_path, lambda: t))) as c:
        until(lambda: c.get("/api/status").json()["state"] == "connected")
        assert c.post("/api/clear", json={"units": ["80"]}).status_code == 403
        for bad in ([], ["A4"], ["80", "A4"], ["7F"], ["xx"]):  # nothing, airbag, unknown
            assert c.post("/api/clear", headers=APP, json={"units": bad}).status_code == 400
        assert not t.cleared and not calls
        # 56 could not be read and 00 has no faults, so both are left alone
        done = c.post("/api/clear", headers=APP, json={"units": ["80", "56", "00"]}).json()
        assert t.cleared == {0x80}
        assert calls == [{0x80, 0x56, 0x00}, None]
        assert {x["addr"]: bool(x["error"]) for x in done["cleared"]} == {"80": False, "56": True}
        left = [m["addr"] for m in done["modules"] if m["faults"]]
        assert sorted(left) == ["44", "A4"]
        (backup,) = (tmp_path / "recordings" / "cleared").glob("*.json")
        assert '"code": "1"' in backup.read_text(encoding="utf-8")
        assert c.get("/api/scan").json() == done


def test_nothing_is_cleared_while_the_engine_runs(tmp_path, monkeypatch):
    calls, t = [], SimTransport(SimDde(defs=DEFS), delay=0.005, modules=True)
    monkeypatch.setattr(modules, "scan", fake_scan(calls))
    with TestClient(create_app(make_session(tmp_path, lambda: t, simulated=False))) as c:
        until(lambda: c.get("/api/status").json()["state"] == "connected")
        r = c.post("/api/clear", headers=APP, json={"units": ["80"]})
        assert (r.status_code, r.json()["detail"]) == (503, "the engine is running")
        assert not t.cleared and not calls

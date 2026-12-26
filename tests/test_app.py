"""Definitions, DDE reading, the background session and the web API. No BMW data needed."""

import struct
import time

import pytest
from fastapi.testclient import TestClient

from e39diag import modules, sgbd
from e39diag.dde import Dde, Fault, is_supported
from e39diag.defs import Definitions
from e39diag.kwp import KwpTimeout
from e39diag.log import CommLog
from e39diag.session import Session
from e39diag.sim import SimDde, SimTransport
from e39diag.transport import explain_open_error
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


def test_browser_does_not_keep_an_old_page(tmp_path):
    with TestClient(create_app(make_session(tmp_path))) as c:
        for path in ("/", "/app.js", "/text.js", "/style.css"):
            r = c.get(path)
            assert (r.status_code, r.headers["cache-control"]) == (200, "no-cache")
            again = c.get(path, headers={"If-None-Match": r.headers["etag"]})
            assert (again.status_code, again.headers["cache-control"]) == (304, "no-cache")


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


def fake_scan(calls, versions=modules.CLEAR_VARIANTS):
    def scan(t, defs, texts, folder=None, progress=None, only=None):
        calls.append(only)
        out = []
        for m in modules.MODULES:
            if only is None or m.addr in only:
                faults = [{"code": "1"}] if m.addr in (0x80, 0x44, 0xA4) and m.addr not in t.cleared else []
                out.append(modules.Report(m, "failed" if m.addr == 0x56 else "ok", versions.get(m.addr, "X"), faults))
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


def test_reading_again_decides_whether_a_busy_unit_was_cleared(tmp_path, monkeypatch):
    t = SimTransport(SimDde(defs=DEFS), delay=0.005, modules=True)

    def busy(_, addr, variant):  # both units answer "busy", only the first one erases
        if addr == 0x80:
            t.cleared.add(addr)
        return "module status 0xA1 busy"

    monkeypatch.setattr(modules, "scan", fake_scan([], {0x80: "KOMBI39C", 0x44: "EWS3"}))
    monkeypatch.setattr(modules, "clear_module", busy)
    monkeypatch.setattr("e39diag.session.CLEAR_SETTLE", 0)
    with TestClient(create_app(make_session(tmp_path, lambda: t))) as c:
        until(lambda: c.get("/api/status").json()["state"] == "connected")
        done = c.post("/api/clear", headers=APP, json={"units": ["80", "44"]}).json()["cleared"]
        assert {x["addr"]: x["error"] for x in done} == {"80": "", "44": "module status 0xA1 busy"}


def test_nothing_is_cleared_while_the_engine_runs(tmp_path, monkeypatch):
    calls, t = [], SimTransport(SimDde(defs=DEFS), delay=0.005, modules=True)
    t.ecu.t0 -= 10  # the simulated engine has been started
    monkeypatch.setattr(modules, "scan", fake_scan(calls))
    with TestClient(create_app(make_session(tmp_path, lambda: t, simulated=False))) as c:
        until(lambda: c.get("/api/status").json()["state"] == "connected")
        r = c.post("/api/clear", headers=APP, json={"units": ["80"]})
        assert (r.status_code, r.json()["detail"]) == (503, "the engine is running")
        assert not t.cleared and not calls


@pytest.mark.parametrize("ident, ok", [
    ("7789376530116603001", True),     # the car
    ("7789376530110603001", True),
    ("7789376530170603001", False),    # D40M57A1
    ("7789376530120603001", False),    # not in BMW's table
    ("7789376540116603001", False),    # DDE 4.1
    ("", False),
])
def test_engine_version_decides_as_in_ediabas(ident, ok):
    assert is_supported(b"\x5a\x80" + ident.encode()) is ok


def test_another_engine_gets_no_live_values_and_no_clearing(tmp_path, monkeypatch):
    calls, ecu = [], SimDde(defs=DEFS)
    ecu.ident = b"\x5a\x807789376540116603001"
    t = SimTransport(ecu, delay=0.005, modules=True)
    monkeypatch.setattr(modules, "scan", fake_scan(calls))
    with TestClient(create_app(make_session(tmp_path, lambda: t))) as c:
        until(lambda: c.get("/api/status").json()["state"] == "connected")
        assert c.get("/api/status").json()["supported"] is False
        for path, body in (("clear", {"units": ["80"]}), ("faults", None), ("cylinder-test", {"on": True})):
            r = c.post(f"/api/{path}", headers=APP, json=body)
            assert (r.status_code, "not supported" in r.json()["detail"]) == (503, True)
        assert not t.cleared and not calls and not ecu.cylinder_test
        assert c.post("/api/scan", headers=APP).status_code == 200  # other units can be read
        assert c.app.state.session.samples_since(0)[1] == []


def test_another_version_of_a_unit_is_not_cleared(tmp_path, monkeypatch):
    t = SimTransport(SimDde(defs=DEFS), delay=0.005, modules=True)
    monkeypatch.setattr(modules, "scan", fake_scan([], {0x80: "KOMBI46R", 0x44: "EWS3"}))
    monkeypatch.setattr("e39diag.session.CLEAR_SETTLE", 0)
    with TestClient(create_app(make_session(tmp_path, lambda: t))) as c:
        until(lambda: c.get("/api/status").json()["state"] == "connected")
        done = c.post("/api/clear", headers=APP, json={"units": ["80", "44"]}).json()["cleared"]
        assert {x["addr"]: "version" in x["error"] for x in done} == {"80": True, "44": False}
        assert t.cleared == {0x44}


@pytest.mark.parametrize("raised, shown", [
    ("could not open port 'COM6': PermissionError(13, 'Access is denied.', None, 5)", "used by another program"),
    ("could not open port 'COM6': PermissionError(13, 'Přístup byl odepřen.', None, 5)", "used by another program"),
    ("[Errno 16] could not open port /dev/cu.usbserial: [Errno 16] Resource busy", "used by another program"),
    ("[Errno 13] could not open port /dev/ttyUSB0: [Errno 13] Permission denied", "no permission"),
    ("something new", "something new"),
])
def test_port_errors_are_explained(raised, shown):
    assert shown in explain_open_error(OSError(raised))


def test_lost_connection_says_what_is_wrong(tmp_path, monkeypatch):
    monkeypatch.setattr("e39diag.session.RETRY_SECONDS", 0.01)
    t = SimTransport(SimDde(defs=DEFS), delay=0.005)
    s = make_session(tmp_path, lambda: t)
    s.start()
    try:
        until(lambda: s.state == "connected")
        t.ecu.handle = lambda *a: b""  # ignition off: the wire echoes, nobody answers
        until(lambda: s.error == "no reply from ECU")
        t.echo = False  # cable pulled out of the OBD socket
        until(lambda: s.error == "no echo from the car")

        def unplugged(*a):
            raise OSError("ClearCommError failed")
        t.write = unplugged  # cable pulled out of the computer
        until(lambda: s.error == "the cable was disconnected")
    finally:
        s.stop()


def test_communication_log_can_be_downloaded(tmp_path):
    log = CommLog()
    s = Session(DEFS, lambda: SimTransport(SimDde(defs=DEFS), log=log, delay=0.005), tmp_path, True, log)
    with TestClient(create_app(s)) as c:
        until(lambda: s.samples_since(0)[1])
        r = c.get("/api/log")
        assert "TX  b8 12 f1 02 1a 80 c3" in r.text and "attachment" in r.headers["content-disposition"]

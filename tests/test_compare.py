"""Comparison of two scans and the saved communication log."""

import json

from fastapi.testclient import TestClient

from e39diag import modules
from e39diag.compare import compare
from e39diag.log import CommLog
from e39diag.sim import SimDde, SimTransport
from e39diag.transport import TransportError
from e39diag.web import create_app
from test_app import APP, DEFS, make_session, until


def unit(addr, *faults, state="ok"):
    return {"addr": addr, "name": {"en": addr, "cs": addr}, "state": state,
            "faults": [{"code": c, "count": n} for c, n in faults]}


def scan(time, *units):
    return {"time": time, "modules": list(units)}


def test_new_gone_and_staying_faults():
    r = compare(scan("1", unit("12", ("3505", 132), ("0404", 255)), unit("D0"), unit("7F", state="silent")),
                scan("2", unit("12", ("3505", 1)), unit("D0", ("28", 1)), unit("7F", state="silent")))
    engine, lights = r["units"]
    assert [f["code"] for f in engine["gone"]] == ["0404"] and not engine["new"]
    assert [(f["code"], f["before"], f["count"]) for f in engine["stayed"]] == [("3505", 132, 1)]
    assert [f["code"] for f in lights["new"]] == ["28"]


def test_a_unit_that_was_not_read_is_not_reported_as_repaired():
    for state in ("failed", "silent"):
        (u,) = compare(scan("1", unit("56", ("61", 1))), scan("2", unit("56", state=state)))["units"]
        assert not u["readable"] and not u["gone"]


def test_saved_scans_are_compared_in_order_of_time(tmp_path):
    s = make_session(tmp_path)
    s.scans.mkdir(parents=True)
    (s.scans / "2026-12-20_10-00-00.json").write_text(json.dumps(scan("1", unit("80", ("8C", 0)))), encoding="utf-8")
    (s.scans / "2026-12-20_11-00-00.json").write_text(json.dumps(scan("2", unit("80"))), encoding="utf-8")
    (s.scans / "2026-12-20_12-00-00.json").write_text("{", encoding="utf-8")
    with TestClient(create_app(s)) as c:
        names = [x["name"] for x in c.get("/api/scans").json()]
        assert names == ["2026-12-20_11-00-00", "2026-12-20_10-00-00"]
        r = c.get("/api/scans/compare", params={"a": names[0], "b": names[1]}).json()
        assert [f["code"] for f in r["units"][0]["gone"]] == ["8C"]
        assert c.get("/api/scans/compare", params={"a": names[0], "b": "../x"}).status_code == 404


def test_the_communication_is_saved_also_when_reading_fails(tmp_path, monkeypatch):
    def broken(t, *args, **kwargs):
        t.log.note("inside the scan")
        raise TransportError("link lost")

    monkeypatch.setattr(modules, "scan", broken)
    log = CommLog()
    s = make_session(tmp_path, lambda: SimTransport(SimDde(defs=DEFS), delay=0.005, log=log))
    s.log = log
    log.note("before the scan")
    with TestClient(create_app(s)) as c:
        until(lambda: s.state == "connected")
        assert c.post("/api/scan", headers=APP).status_code == 503
        (saved,) = s.comm.glob("*_scan.log")
        text = saved.read_text(encoding="utf-8")
        assert "link lost" in text and "inside the scan" in text and "before the scan" not in text

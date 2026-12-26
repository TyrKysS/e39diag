"""Component test: what is sent, and that the unit always gets control back."""

import dataclasses
import json
import threading

import pytest
from fastapi.testclient import TestClient

from e39diag import components, ds2, modules
from e39diag.components import COMPONENTS, NOT_RELEASED, Hold, run
from e39diag.sim import MODULES, SimDde, SimTransport
from e39diag.transport import TransportError
from e39diag.web import create_app
from test_app import APP, DEFS, make_session, until


class Wire(SimTransport):
    """Remembers what was sent; `broken` requests get no answer."""

    def __init__(self, broken=(), **kwargs):
        super().__init__(modules=True, **kwargs)
        self.sent, self.broken = [], broken

    def write(self, data, byte_gap=0.0):
        if data[0] in components.VARIANTS:
            self.sent.append(ds2.parse_frame(data)[1].hex(" "))
            if self.sent[-1] in self.broken:
                return
        super().write(data, byte_gap)


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(modules, "identify", lambda t, addr: components.VARIANTS[addr])
    for key, c in COMPONENTS.items():
        monkeypatch.setitem(COMPONENTS, key, dataclasses.replace(
            c, steps=tuple((r, min(s, 0.06)) for r, s in c.steps)))


def test_every_component_ends_by_giving_control_back():
    for c in COMPONENTS.values():
        t = Wire()
        run(t, c, Hold(threading.Event()))
        assert t.sent == [r for r, _ in c.steps] + [*c.switch_off, "9f"], c.key


def test_nothing_but_the_chosen_parts_is_touched():
    assert {c.addr for c in COMPONENTS.values()} == {0x80, 0x5B, 0x00, 0xD0}
    body = {c.key: [r for r, _ in c.steps] + [*c.switch_off] for c in COMPONENTS.values() if c.addr == 0x00}
    assert body == {"washer": ["0c 00 4b 01", "0c 00 4b 00"], "washer-lights": ["0c 00 3a 01", "0c 00 3a 00"],
                    "washer-intensive": ["0c 00 3b 01", "0c 00 3b 00"],
                    "tailgate": ["0c 00 3f 01", "0c 00 3f 00"], "tailgate-window": ["0c 00 3e 01", "0c 00 3e 00"]}
    for c in COMPONENTS.values():
        for request in [r for r, _ in c.steps] + list(c.switch_off):
            assert request.split()[0] in {0x80: ("30", "0c"), 0x5B: ("07", "9e"), 0x00: ("0c",), 0xD0: ("0c",)}[c.addr], c.key


def test_a_failed_step_still_switches_off():
    c = COMPONENTS["rear-window"]
    t = Wire(broken=[c.steps[1][0]])
    with pytest.raises(ds2.Ds2Error):
        run(t, c, Hold(threading.Event()))
    assert t.sent[-3:] == [*c.switch_off, "9f"]


def test_lights_come_on_one_at_a_time():
    lamps = {}
    for key in ("lights-front", "lights-rear"):
        c, shown = COMPONENTS[key], []
        run(Wire(), c, Hold(threading.Event()), shown.append)
        assert [s["en"] for s in shown] == [n["en"] for n in c.names] and len(c.names) == len(c.steps)
        assert c.switch_off == ("0c" + " 00" * 12,)
        lamps |= {n["en"]: bytes.fromhex(r)[1:] for (r, _), n in zip(c.steps, c.names)}
    # only lamp outputs (bytes 4 to 7), never an input, the levelling (byte 6, 02) or a mode of the unit
    assert len(lamps) == 25 == len(set(lamps.values()))
    for data in lamps.values():
        assert len(data) == 12 and sum(b.bit_count() for b in data) == 1 and any(data[4:8]) and not data[6] & 0x02
    assert COMPONENTS["lights"].names == COMPONENTS["lights-front"].names + COMPONENTS["lights-rear"].names


@pytest.mark.parametrize("key", ["tailgate", "tailgate-window"])
def test_locks_open_only_on_a_touring(key, monkeypatch):
    c = COMPONENTS[key]
    t = Wire()
    components.check_unit(t, c)
    assert c.lock and t.sent == ["08 00"]
    for third in ("00", "01", "02"):  # E38; E39 saloon; not an E39
        monkeypatch.setitem(MODULES[0x00], "08 00", f"00 00 {third}" + " 00" * 29)
        with pytest.raises(ds2.Ds2Error, match=components.NOT_TOURING):
            components.check_unit(Wire(), c)


def test_a_lock_is_not_powered_again_when_the_reply_is_lost():
    c = COMPONENTS["tailgate"]
    t = Wire(broken=[c.steps[0][0]])
    with pytest.raises(ds2.Ds2Error):
        run(t, c, Hold(threading.Event()))
    assert t.sent == [c.steps[0][0], *c.switch_off, "9f"]


def test_a_unit_that_is_not_released_is_reported():
    with pytest.raises(TransportError, match=NOT_RELEASED):
        run(Wire(broken=["9f"]), COMPONENTS["gong"], Hold(threading.Event()))


def test_long_steps_keep_the_diagnosis_alive_and_can_be_stopped(monkeypatch):
    monkeypatch.setattr(components, "KEEP_ALIVE_EVERY", 0.05)
    c = COMPONENTS["rear-window"]
    long = components.Component(c.key, c.addr, c.label, c.expect, ((c.steps[1][0], 60.0),), c.switch_off)
    t, stop = Wire(), threading.Event()
    threading.Timer(0.4, stop.set).start()
    run(t, long, Hold(stop))
    assert "9e" in t.sent and t.sent[-3:] == [*c.switch_off, "9f"]


def test_from_the_app(tmp_path):
    t = Wire(ecu=SimDde(defs=DEFS), delay=0.005)
    s = make_session(tmp_path, lambda: t)
    with TestClient(create_app(s)) as c:
        until(lambda: s.state == "connected")
        assert c.post("/api/test", json={"key": "gong"}).status_code == 403
        assert c.post("/api/test", headers=APP, json={"key": "starter"}).status_code == 404
        assert c.post("/api/test", headers=APP, json={"key": "gong"}).json()["test"]["key"] == "gong"
        until(lambda: not s.testing)
        assert s.test["error"] == "" and t.sent == ["0c 11", "9f"]
        c.post("/api/test/result", headers=APP, json={"key": "gong", "works": True})
        status = c.post("/api/test/result", headers=APP, json={"key": "rpm", "works": False}).json()
        assert status["results"] == {"gong": True, "rpm": False}
        (saved,) = s.tests.glob("*.json")
        assert json.loads(saved.read_text(encoding="utf-8"))["results"]["rpm"]["works"] is False


def test_nothing_moves_with_a_running_engine_or_another_version(tmp_path, monkeypatch):
    for simulated, variant, error in ((False, "KOMBI39C", "stop the engine"), (True, "KOMBI46R", "version")):
        monkeypatch.setattr(modules, "identify", lambda t, addr: variant)
        t = Wire(ecu=SimDde(defs=DEFS), delay=0.005)
        t.ecu.t0 -= 10  # the simulated engine has been started
        s = make_session(tmp_path, lambda: t, simulated=simulated)
        with TestClient(create_app(s)) as c:
            until(lambda: s.state == "connected")
            c.post("/api/test", headers=APP, json={"key": "gong"})
            until(lambda: not s.testing)
            assert error in s.test["error"] and not t.sent
            assert any(error in f.read_text(encoding="utf-8") for f in s.comm.glob("*test-gong.log"))


def test_a_test_is_never_started_later(tmp_path):
    s = make_session(tmp_path)
    s.state, s.scanning = "connected", {"phase": "read"}
    with pytest.raises(TransportError, match="being read"):
        s.start_test("gong")
    assert s._jobs.empty() and not s.testing

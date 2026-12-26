"""Live values of the DSC and the steering angle sensor."""

import time

import pytest
from fastapi.testclient import TestClient

from e39diag import chassis, ds2, modules, sim
from e39diag.best2 import NoAnswer
from e39diag.chassis import ChassisReader, UnitLink
from e39diag.session import Session
from e39diag.sim import SimDde, SimTransport
from e39diag.web import create_app
from test_app import APP, DEFS, until

BMW_FILES = pytest.mark.skipif(not modules.SGBD_DIR.is_dir(), reason="BMW files are only on the owner's computers")


@pytest.mark.parametrize("request_hex, allowed", [
    ("56 05 0b 00", True), ("56 05 0b 01", True), ("56 05 0b 02", True), ("57 05 1b 01", True),
    ("56 05 0b 03", False),  # not used, so not allowed
    ("5b 05 0b 01", True), ("5b 05 0b 02", True), ("5b 05 0b 04", True), ("5b 05 0b 06", True),
    ("5b 05 0b 03", False), ("5b 0a 07 04 00 01 86 01 c2", False),  # operates the display
    ("57 05 0b 01", False),  # a live read of another unit
    ("56 04 90", False),  # DSC login
    ("57 04 42", False),  # writes the steering angle calibration
    ("56 06 31 05 00", False),  # loads code into the DSC
])
def test_only_the_live_reads_are_let_through(request_hex, allowed):
    request = bytes.fromhex(request_hex)
    if allowed:
        modules.check_request(request, request[0])
    else:
        with pytest.raises(modules.Blocked):
            modules.check_request(request, request[0])


class Counting(SimTransport):
    def __init__(self, short=False):
        super().__init__(SimDde(), modules=True)
        self.sent, self.short = [], short

    def write(self, data, byte_gap=0.0):
        self.sent.append(data[:-1].hex(" "))
        super().write(data, byte_gap)
        if self.short and data[2:4] == b"\x0b\x01":
            self._rx = ds2.build_frame(0x56, b"\xa0\x00\x00")  # two bytes where the job reads thirteen


def test_the_dsc_is_identified_again_after_a_break():
    t = Counting()
    link = UnitLink(t, 0x56)
    first = link.transmit(bytes.fromhex("56 04 00"))
    assert link.transmit(bytes.fromhex("56 04 00")) == first
    link.transmit(bytes.fromhex("56 05 0b 01"))
    assert t.sent == ["56 04 00", "56 05 0b 01"]
    link.heard -= 10  # another tab was open meanwhile
    link.transmit(bytes.fromhex("56 04 00"))
    assert t.sent[2:] == ["56 04 00"]


class LikeTheCar(SimTransport):
    """Behaves the way the car did in the log of 26. 12. 2026."""

    def __init__(self):
        super().__init__(SimDde(defs=DEFS), modules=True)
        self.last, self.replied, self.ready, self.ignored = 0, 0.0, set(), []

    def write(self, data, byte_gap=0.0):
        unit, gap = data[0], time.monotonic() - self.replied
        super().write(data, byte_gap)
        if unit != self.last and gap < 0.005:  # too soon after the reply of another unit
            self.ignored.append(data.hex(" "))
            self._rx = b""
        elif unit in (0x56, 0x57) and data[2] == 0:
            self.ready.add(unit)
        elif unit == 0x57 and data[2] == 0x1B:
            if unit not in self.ready:
                self._rx = bytes.fromhex("57 04 b0 e3")
            self.ready.discard(unit)
        if self._rx:
            self.last = unit

    def read(self, n, timeout):
        out = super().read(n, timeout)
        self.replied = time.monotonic()
        return out


@BMW_FILES
def test_no_request_is_lost_between_the_engine_and_the_chassis_units(tmp_path):
    car = LikeTheCar()
    session = Session(DEFS, lambda: car, tmp_path / "recordings", simulated=True)
    session.select(["dzmNmit", *chassis.CHANNELS])
    session.start()
    try:
        until(lambda: session._seq > 25 and len(session.status()["chassis"]["variants"]) == 3, 20)
        status = session.status()
        assert car.ignored == [] and status["missed"] == 0
        assert status["chassis"] == {"variants": {"56": "DSC57", "57": "LWS5_1B", "5B": "IHKA39_5"}, "errors": {}}
        assert session._latest["lws.angle"] is not None
        assert "refused" not in session.log.recent() and "refused" not in car.log.recent()
    finally:
        session.stop()


@BMW_FILES
def test_a_unit_is_reported_only_when_it_keeps_failing():
    t = SimTransport(SimDde(), modules=True)
    reader = ChassisReader(t)
    assert reader.read("lws_online")["lws.angle"] is not None
    write, refuse = t.write, True

    def refusing(data, byte_gap=0.0):
        write(data, byte_gap)
        if refuse and data[2] == 0x1B:
            t._rx = bytes.fromhex("57 04 b0 e3")

    t.write = refusing
    assert reader.read("lws_online") == {} and reader.failing == {}
    assert reader.read("lws_online") == {"lws.angle": None, "lws.rate": None, "lws.speed": None}
    assert reader.failing == {0x57: "the unit refused the request"}
    refuse = False
    assert reader.read("lws_online")["lws.angle"] is not None and reader.failing == {}


@BMW_FILES
@pytest.mark.parametrize("reply, pressed", [
    ("56 10 a0 02 00 18 00 00 00 00 00 00 00 ff ff fc", 0),
    ("56 10 a0 02 00 10 01 00 00 00 00 00 00 ff ff f5", 1),
])
def test_brake_switches_as_the_car_sent_them(monkeypatch, reply, pressed):
    real = sim.module_reply
    monkeypatch.setattr(sim, "module_reply", lambda raw, cleared: bytes.fromhex(reply)
                        if raw[:4] == b"\x56\x05\x0b\x02" else real(raw, cleared))
    values = ChassisReader(SimTransport(SimDde(), modules=True)).read("dsc_digital")
    assert values["dsc.brake"] == values["dsc.brake_light"] == pressed and values["dsc.relay"] == 1


def test_a_short_reply_is_not_read_as_zeros():
    link = UnitLink(Counting(short=True), 0x56)
    with pytest.raises(NoAnswer, match="too short"):
        link.transmit(bytes.fromhex("56 05 0b 01"))


@BMW_FILES
@pytest.mark.parametrize("angle", [-123.4, 0.0, 45.0, 400.0])
def test_values_are_read_by_the_bmw_jobs(monkeypatch, angle):
    car = {"angle": angle, "rate": -20.0, "speed": 30.0, "yaw": 2.5, "lateral": 1.2, "pressure": 8.0, "brake": True}
    monkeypatch.setattr(sim, "chassis", lambda t: car)
    reader = ChassisReader(SimTransport(SimDde(), modules=True))
    values = {k: v for job in chassis.JOBS for k, v in reader.read(job).items()}
    assert values.keys() == chassis.CHANNELS.keys()
    assert reader.variants == {0x56: "DSC57", 0x57: "LWS5_1B", 0x5B: "IHKA39_5"}
    assert values["dsc.angle"] == pytest.approx(angle, abs=0.05)
    assert values["lws.angle"] == pytest.approx(angle, abs=0.05)
    assert values["lws.rate"] == pytest.approx(-20, abs=0.05) and values["lws.speed"] == 30
    assert values["dsc.yaw"] == pytest.approx(2.5, abs=0.1) and values["dsc.lateral"] == pytest.approx(1.2, abs=0.1)
    assert values["dsc.pressure"] == pytest.approx(8, abs=0.2)
    assert values["dsc.brake_light"] == values["dsc.brake"] == 1 and values["dsc.handbrake"] == 0
    assert 25 < values["dsc.wheel_fl"] < 35 and 13 < values["dsc.ignition"] < 15


@BMW_FILES
def test_heating_values_are_read_by_the_bmw_jobs(monkeypatch):
    car = sim.heating(60) | {"core_l": 55.0, "core_set_r": 61.0, "coolant": 88.0, "inside": 21.0, "outside": -7.0,
                             "valve": True, "pump": False, "flaps": [0, 20, 40, 60, 80, 100]}
    monkeypatch.setattr(sim, "heating", lambda t: car)
    t = Counting()
    reader = ChassisReader(t)
    keys = [k for k in chassis.JOBS if k.startswith("heat_")]
    values = {k: v for job in keys for k, v in reader.read(job).items()}
    assert values.keys() == {n for n in chassis.CHANNELS if n.startswith("heat.")} and None not in values.values()
    expected = {"heat.core_l": 55, "heat.core_set_r": 61, "heat.coolant": 88, "heat.inside": 21, "heat.outside": -7,
                "heat.set_l": 22, "heat.blower": 3, "heat.supply": 13.8, "heat.demand_l": 60}
    assert {n: values[n] for n in expected} == pytest.approx(expected, abs=1)
    assert (values["heat.valve_l"], values["heat.valve_r"], values["heat.pump"], values["heat.rear"]) == (1, 1, 0, 0)
    assert [values[n] for n in chassis.CHANNELS if "flap" in n] == pytest.approx([0, 20, 40, 60, 80, 100], abs=1)
    # identified at the start and again only after a break
    before = len(t.sent)
    reader.read("heat_io")
    assert t.sent[before:] == ["5b 05 0b 04"]
    reader.units[0x5B].link.heard -= 10
    reader.read("heat_io")
    assert t.sent[before + 1:] == ["5b 04 00", "5b 05 0b 04"]


@BMW_FILES
def test_another_version_of_a_unit_is_not_read(monkeypatch):
    monkeypatch.setattr(modules, "read_variant", lambda link, folder: "DSC5" if link.addr == 0x56 else "LWS5_1B")
    reader = ChassisReader(SimTransport(SimDde(), modules=True))
    assert reader.read("dsc_analog") == {}
    assert reader.errors == {0x56: "this version of the unit is not supported"}
    assert reader.read("lws_online")["lws.speed"] > 0


@BMW_FILES
def test_session_reads_chassis_values_and_records_them(tmp_path):
    session = Session(DEFS, lambda: SimTransport(SimDde(defs=DEFS), delay=0.002, modules=True),
                      tmp_path / "recordings", simulated=True)
    with TestClient(create_app(session)) as c:
        until(lambda: c.get("/api/status").json()["state"] == "connected")
        names = ["dzmNmit", "dsc.angle", "dsc.wheel_fl", "lws.angle"]
        assert c.post("/api/channels", headers=APP, json={"names": names}).json() == {"selected": names}
        c.post("/api/recording", headers=APP, json={"lang": "cs"})
        until(lambda: session.status()["chassis"]["variants"] == {"56": "DSC57", "57": "LWS5_1B"}, 10)
        until(lambda: all(n in session._latest for n in names), 10)
        name = c.delete("/api/recording", headers=APP).json()["file"]
        head = c.get(f"/api/recordings/{name}").content.decode("utf-8-sig").splitlines()[0]
        assert head == "t [s];dzmNmit [ot/min];Úhel natočení volantu (DSC) [°];Levé přední kolo [km/h];" \
                       "Úhel natočení volantu (snímač) [°]"
        assert {c["name"] for c in c.get("/api/definitions").json()["chassis"]} == chassis.CHANNELS.keys()

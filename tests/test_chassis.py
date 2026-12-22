"""Live values of the DSC and the steering angle sensor."""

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


def test_the_ident_is_asked_for_once():
    t = Counting()
    link = UnitLink(t, 0x56)
    first = link.transmit(bytes.fromhex("56 04 00"))
    assert link.transmit(bytes.fromhex("56 04 00")) == first
    link.transmit(bytes.fromhex("56 05 0b 01"))
    assert t.sent == ["56 04 00", "56 05 0b 01"]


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
    assert reader.variants == {0x56: "DSC57", 0x57: "LWS5_1B"}
    assert values["dsc.angle"] == pytest.approx(angle, abs=0.05)
    assert values["lws.angle"] == pytest.approx(angle, abs=0.05)
    assert values["lws.rate"] == pytest.approx(-20, abs=0.05) and values["lws.speed"] == 30
    assert values["dsc.yaw"] == pytest.approx(2.5, abs=0.1) and values["dsc.lateral"] == pytest.approx(1.2, abs=0.1)
    assert values["dsc.pressure"] == pytest.approx(8, abs=0.2)
    assert values["dsc.brake_light"] == 1 and values["dsc.handbrake"] == 0
    assert 25 < values["dsc.wheel_fl"] < 35 and 13 < values["dsc.ignition"] < 15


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

"""Drive analysis: each fault is recognised from decoded replies, and doubtful data gives no verdict."""

import pytest
from fastapi.testclient import TestClient

from e39diag import chassis, decode, defs, drive, sim
from e39diag.cli import main
from e39diag.session import Recorder, Session
from e39diag.web import create_app

DEFS = defs.load()
JOBS = [j for k, j in chassis.JOBS.items() if k.startswith("heat_")]


def recorded(fault, seconds=190, change=None, step=0.6):
    """Rows as the app records them: the engine every time, one job of the climate control in turn."""
    rows, latest = [], {}
    for i in range(int(seconds / step)):
        t = i * step
        car, heat = sim.faulty_drive(t, fault)
        job = JOBS[i % len(JOBS)]
        latest |= {n: car[n] for n in (drive.RPM, drive.COOLANT, drive.SPEED, drive.PEDAL, drive.FEED)}
        latest |= decode.live(job.key, bytes.fromhex(sim.heating_reply(job.request, heat)))
        rows.append((t, latest | (change(t, latest) if change else {})))
    return rows


@pytest.mark.parametrize("fault, result, cooled", [("flow", "flow", ["l", "r"]), ("control", "control", ["l", "r"]), ("flaps", "hot", [])])
def test_each_fault_is_recognised(fault, result, cooled):
    r = drive.heating(recorded(fault))
    assert (r["result"], r["reason"], r["cooled"]) == (result, "", cooled)
    assert len(r["events"]) == 3 and {e["result"] for e in r["events"]} == {result}
    assert ("heat.flap_foot" in r["events"][0]["flaps"]) == (fault == "flaps")


def test_a_valve_that_opens_in_reply_is_not_the_cause():
    """The valves lose power, which opens them, and the demand does not move."""
    r = drive.heating(recorded("flow", change=lambda t, v: {"heat.demand_l": 55, "heat.demand_r": 55}
                               | {n: float(v[drive.RPM] < 2200) for n in ("heat.valve_l", "heat.valve_r")}))
    assert (r["result"], r["cooled"]) == ("flow", ["l", "r"])


@pytest.mark.parametrize("change", [
    lambda t, v: {"heat.pump": float(v[drive.RPM] < 2200)},
    lambda t, v: {"heat.demand_l": 55, "heat.demand_r": 55, "heat.valve_l": float(v[drive.RPM] > 2200)},
    lambda t, v: {"heat.demand_l": 55, "heat.demand_r": 55, "heat.valve_l": 1.0},
])
def test_an_output_that_switches_is_the_cause(change):
    assert drive.heating(recorded("flow", change=change))["result"] == "control"


def test_one_side_only():
    r = drive.heating(recorded("flow", change=lambda t, v: {"heat.core_r": 60}))
    assert (r["result"], r["cooled"]) == ("flow", ["l"])


@pytest.mark.parametrize("change, reason", [
    (lambda t, v: {drive.COOLANT: 50, "heat.coolant": 50}, "cold"),
    (lambda t, v: {"heat.coolant": 20}, "implausible"),
    (lambda t, v: {"heat.core_l": 120}, "implausible"),
    (lambda t, v: {"heat.core_l": 20, "heat.core_r": 20}, "unheated"),
    (lambda t, v: {"heat.blower": 1 if v[drive.RPM] < 2200 else 4}, "settings"),
    (lambda t, v: {"heat.set_l": 22 if v[drive.RPM] < 2200 else 16}, "settings"),
    (lambda t, v: {"heat.core_l": 62 - t / 4, "heat.core_r": 60 - t / 4}, "no_return"),
    (lambda t, v: {"heat.core_l": 62 if v[drive.RPM] < 2200 else 56, "heat.core_r": 60}, "slight"),
    (lambda t, v: {"heat.core_l": None if v[drive.RPM] > 2200 else 62}, "missing"),
    (lambda t, v: {n: None for n in v if n.startswith("heat.")}, "missing"),
    (lambda t, v: {drive.RPM: 1800}, "no_events"),
])
def test_doubtful_data_gives_no_verdict(change, reason):
    r = drive.heating(recorded("flow", change=change))
    assert (r["result"], r["reason"]) == ("unclear", reason)


def test_one_stretch_is_not_enough_and_different_causes_give_none():
    assert drive.heating(recorded("flow", 60))["reason"] == "few"
    first, second = recorded("flow", 60), [(t + 60, v) for t, v in recorded("control", 60)]
    r = drive.heating(first + second)
    assert ([e["result"] for e in r["events"]], r["reason"]) == (["flow", "control"], "mixed")


def test_a_gear_change_does_not_split_a_stretch_but_a_gap_does():
    dip = recorded("flow", 60, lambda t, v: {drive.RPM: 1900} if 36 < t < 37.5 else {})
    assert len(drive.heating(dip)["events"]) == 1
    gap = [r for r in recorded("flow", 60) if not 32 < r[0] < 40]
    assert [e["seconds"] < 12 for e in drive.heating(gap)["events"]] == [True]


def pressures(bar, seconds=1300):
    """Revs and pedal change every 10 seconds, so that every pair of them comes up."""
    rows = []
    for t in range(seconds):
        rpm, pedal = 800 + 400 * (t // 10 % 8), (0, 30, 100)[t // 80 % 3]
        rows.append((float(t), {drive.RPM: rpm, drive.PEDAL: pedal, drive.FEED: bar(rpm, pedal, t)}))
    return rows


@pytest.mark.parametrize("bar, result", [
    (lambda rpm, pedal, t: 4.0, "ok"),
    (lambda rpm, pedal, t: 2.8, "low"),
    (lambda rpm, pedal, t: 3.4 - rpm / 3000 - pedal / 1000, "revs"),
    (lambda rpm, pedal, t: 3.4 - rpm / 10000 - pedal / 100, "load"),
])
def test_feed_pressure(bar, result):
    r = drive.feed(pressures(bar))
    assert (r["result"], r["reason"], r["trend"]) == (result, "", pytest.approx(0, abs=0.01))


def test_feed_pressure_that_gets_worse():
    assert drive.feed(pressures(lambda rpm, pedal, t: 3.4 - rpm / 3000 - t / 2000))["trend"] <= -drive.WORSE


def test_no_verdict_on_the_feed_pressure():
    rows = pressures(lambda rpm, pedal, t: 3.4 - rpm / 3000)
    assert drive.feed([r for r in rows if r[1][drive.RPM] < 2000])["reason"] == "revs"
    assert drive.feed([r for r in rows if r[1][drive.PEDAL] < 50])["reason"] == "load"
    assert drive.feed([(t, v | {drive.FEED: None}) for t, v in rows])["missing"] == [drive.FEED]
    assert drive.analyse([])["heating"]["reason"] == "missing"


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_api_gives_the_same_from_a_recording(tmp_path, lang):
    rows = recorded("flow")
    rec = Recorder(tmp_path, drive.CHANNELS, DEFS, lang)
    for t, v in rows:
        rec.write(t, v)
    rec.close()
    s = Session(DEFS, lambda: sim.SimTransport(sim.SimDde(defs=DEFS), delay=0.005), tmp_path, simulated=True)
    with TestClient(create_app(s)) as c:
        r = c.get(f"/api/drive?recording={rec.path.name}").json()
        assert r["heating"]["result"] == "flow" and len(r["heating"]["events"]) == 3
        assert r["feed"]["fell"] == drive.feed(rows)["fell"]
        assert c.get("/api/drive?recording=../x.csv").status_code == 404
        (tmp_path / "empty.csv").write_text("", encoding="utf-8")
        assert c.get("/api/drive?recording=empty.csv").json()["feed"]["reason"] == "missing"


def test_the_simulator_drives_with_the_fault():
    t = sim.SimTransport(sim.SimDde(defs=DEFS, fault="flow"), modules=True)
    values = chassis.ChassisReader(t).read("heat_control")
    assert values["heat.demand_l"] == pytest.approx(55, abs=1)
    with pytest.raises(SystemExit):
        main(["app", "--fault", "flow"])  # never on the real car

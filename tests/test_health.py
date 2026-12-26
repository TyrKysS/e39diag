"""Engine health: every check needs its condition, and a recording gives the same result as live values."""

import math

import pytest
from fastapi.testclient import TestClient

from e39diag import health
from e39diag.defs import Definitions
from e39diag.session import Recorder, Session
from e39diag.sim import SimDde, SimTransport, engine
from e39diag.web import create_app

UNITS = {"dzmNmit": "1/min", "anmWTF": "Grad C", "anmVDF": "bar"}
DEFS = Definitions.build({"source": "TEST", "faults": {}, "measurements": [
    {"name": n, "addr": i, "signed": n.startswith("dzmz"), "factor": 0.01 if n.startswith(("dzmz", "anmV")) else 1,
     "offset": 0, "unit": UNITS.get(n, "-"), "de": n} for i, n in enumerate(health.CHANNELS, start=1)]},
    {("m", "anmVDF"): ("Feed", "Podávací tlak")})
IDLE = {"dzmNmit": 760, "mrmPWGfi": 0, "fgmFGAKT": 0, "anmWTF": 88, "anmKDF": 290, "zumPQsoll": 290, "anmVDF": 4.0,
        "ldmP_Llin": 1000, "ldmP_Lsoll": 1000, **{n: 0.5 for n in health.CYLINDERS}}
PULL = IDLE | {"dzmNmit": 3000, "mrmPWGfi": 100, "fgmFGAKT": 90, "anmKDF": 1340, "zumPQsoll": 1350,
               "ldmP_Llin": 2150, "ldmP_Lsoll": 2200}


def drive(*parts, step=0.3):
    """Rows of (seconds, values) parts, one after another."""
    rows, t = [], 0.0
    for seconds, values in parts:
        for _ in range(round(seconds / step)):
            rows.append((t, dict(values)))
            t += step
    return rows


def judge(rows, live=False):
    return {r["key"]: r for r in health.evaluate(rows, live)}


def test_a_healthy_engine():
    off, crank = IDLE | {"dzmNmit": 0, "anmKDF": 0}, IDLE | {"dzmNmit": 240, "anmKDF": 280}
    r = judge(drive((2, off), (1, crank), (10, IDLE), (8, PULL), (5, IDLE), (400, PULL)))
    assert {k: x["state"] for k, x in r.items()} == dict.fromkeys(r, "ok") and len(r) == 7
    assert (r["rail_start"]["value"], r["rail_idle"]["value"], r["rail_full"]["value"]) == (280, 290, 1340)
    assert (r["boost"]["value"], r["feed"]["value"], r["cylinders"]["cylinders"]) == (-50, 4.0, [0.5] * 6)


@pytest.mark.parametrize("key, base, change, value", [
    ("cylinders", IDLE, {"dzmzMk3": -2.6}, -2.6),
    ("feed", IDLE, {"anmVDF": 2.9}, 2.9),
    ("rail_idle", IDLE, {"anmKDF": 200}, 200),
    ("rail_full", PULL, {"anmKDF": 1100}, 1100),
    ("boost", PULL, {"ldmP_Llin": 1900}, -300),
])
def test_values_outside_the_limits(key, base, change, value):
    r = judge(drive((8, base | change)))[key]
    assert (r["state"], r["value"]) == ("bad", value)


@pytest.mark.parametrize("key, base, change, reason", [
    ("cylinders", IDLE, {"anmWTF": 40, "dzmzMk3": -5}, "condition"),  # cold
    ("cylinders", IDLE, dict.fromkeys(health.CYLINDERS), "missing"),  # the test was not started
    ("feed", IDLE, {"dzmNmit": 0, "anmVDF": 0}, "condition"),
    ("rail_idle", IDLE, {"mrmPWGfi": 20, "anmKDF": 100}, "condition"),
    ("rail_full", PULL, {"mrmPWGfi": 60, "anmKDF": 700}, "condition"),
    ("rail_full", PULL, {"zumPQsoll": 900, "anmKDF": 900}, "setpoint"),
    ("boost", PULL, {"dzmNmit": 1200, "ldmP_Llin": 1100}, "condition"),
    ("boost", PULL, {"ldmP_Lsoll": None}, "missing"),
])
def test_no_verdict_without_the_condition(key, base, change, reason):
    r = judge(drive((8, base | change)))[key]
    assert (r["state"], r["value"], r["reason"]) == ("unmeasured", None, reason)


def test_turbo_lag_is_not_a_fault():
    rising = [(0.3, PULL | {"ldmP_Lsoll": 1200 + 150 * i, "ldmP_Llin": 1000 + 100 * i}) for i in range(8)]
    assert judge(drive(*rising))["boost"]["state"] == "unmeasured"
    assert judge(drive(*rising, (6, PULL)))["boost"]["value"] == -50


@pytest.mark.parametrize("cranking, rail, state, reason", [
    (0.6, 120, "unmeasured", "short"),  # may have been read before the pressure came
    (0, 0, "unmeasured", "short"),  # a start between two readings
    (4, 120, "bad", ""),
    (0.6, 260, "ok", ""),
])
def test_rail_pressure_when_starting(cranking, rail, state, reason):
    off, crank = IDLE | {"dzmNmit": 0, "anmKDF": 0}, IDLE | {"dzmNmit": 240, "anmKDF": rail}
    r = judge(drive((2, off), (cranking, crank), (3, IDLE)))["rail_start"]
    assert (r["state"], r["reason"]) == (state, reason)
    # an engine that is already running, or is just being stopped, was not started
    assert judge(drive((3, IDLE), (0.6, crank), (2, off)))["rail_start"]["reason"] == "condition"


def test_a_start_that_fails_counts_too():
    off, crank = IDLE | {"dzmNmit": 0, "anmKDF": 0}, IDLE | {"dzmNmit": 240, "anmKDF": 90}
    r = judge(drive((2, off), (5, crank), (2, off)))["rail_start"]
    assert (r["state"], r["value"]) == ("bad", 90)


def warm_up(level, minutes, start=10, tau=240, speed=60, before=5):
    """A drive from a cold start: the temperature nears its level, with small swings."""
    rows = drive((before, IDLE | {"dzmNmit": 0, "anmWTF": start}))
    for i in range(int(minutes * 60)):
        temp = level - (level - start) * math.exp(-i / tau) + 0.8 * math.sin(i / 40)
        rows.append((before + i, PULL | {"anmWTF": temp, "fgmFGAKT": speed}))
    return rows


@pytest.mark.parametrize("level, state", [(89, "ok"), (72, "bad")])
def test_settled_temperature(level, state):
    r = judge(warm_up(level, 35))["coolant"]
    assert r["state"] == state and r["value"] == pytest.approx(level, abs=1)
    assert r["warmup"]["from"] == pytest.approx(10, abs=1) and 11 < r["warmup"]["minutes"] < 17


@pytest.mark.parametrize("rows, reason", [
    (warm_up(89, 6), "condition"),  # too short
    (warm_up(89, 30, tau=2400), "condition"),  # warms up slowly, never settles
    (warm_up(70, 35, speed=0), "condition"),  # only idling
    ([(t, PULL | {"anmWTF": 60 + t / 100}) for t in range(400)], "rising"),
])
def test_no_verdict_on_the_thermostat(rows, reason):
    r = judge(rows)["coolant"]
    assert (r["state"], r["reason"], r["warmup"]) == ("unmeasured", reason, None)


def test_warm_up_is_timed_only_from_a_cold_start():
    for rows in (warm_up(89, 35, start=60), warm_up(89, 35, before=0)):  # warm engine; already running
        r = judge(rows)["coolant"]
        assert (r["state"], r["warmup"]) == ("ok", None)


def test_curve_starts_with_the_engine():
    points = health.curve(warm_up(89, 10))
    assert points[0]["t"] == 0 and points[0]["v"]["anmWTF"] == pytest.approx(10, abs=1)
    assert all(p["v"]["dzmNmit"] > health.RUNNING for p in points)
    assert points[-1]["t"] == pytest.approx(599, abs=2) and len(points) <= 301
    assert health.curve(drive((5, IDLE | {"dzmNmit": 0}))) == []


def test_a_drive_is_not_judged_live():
    r = judge(drive((8, PULL)), live=True)
    assert r["rail_full"]["reason"] == r["boost"]["reason"] == r["coolant"]["reason"] == "recording"


def test_live_values_that_are_no_longer_read_are_dropped():
    rows = health.from_samples([{"t": 0, "v": {"a": 1, "b": 2}}, {"t": 3, "v": {"a": 5}}, {"t": 9, "v": {"a": 6}}])
    assert [v for _, v in rows] == [{"a": 1, "b": 2}, {"a": 5, "b": 2}, {"a": 6}]


@pytest.mark.parametrize("lang", ["cs", "en"])
def test_a_recording_gives_the_same_result(tmp_path, lang):
    rows = drive((2, IDLE | {"dzmNmit": 0}), (10, IDLE), (8, PULL))
    rec = Recorder(tmp_path, health.CHANNELS, DEFS, lang)
    for t, v in rows:
        rec.write(t, v)
    rec.close()
    with open(rec.path, "a", encoding="utf-8") as f:
        f.write("20,0;7")  # cut off by an empty battery
    assert health.evaluate(health.read_recording(rec.path, DEFS)) == health.evaluate(rows)


def test_the_simulated_drive_is_healthy():
    rows = [(i * 0.33, engine(i * 0.33)) for i in range(2400)]
    r = judge(rows)
    assert {k: x["state"] for k, x in r.items()} == dict.fromkeys(r, "ok"), r


def test_api(tmp_path):
    s = Session(DEFS, lambda: SimTransport(SimDde(defs=DEFS), delay=0.005), tmp_path, simulated=True)
    with TestClient(create_app(s)) as c:
        assert c.get("/api/definitions").json()["health"] == health.CHANNELS
        assert len(c.get("/api/health").json()["checks"]) == 7
        (tmp_path / "empty.csv").write_text("", encoding="utf-8")
        assert {x["reason"] for x in c.get("/api/health?recording=empty.csv").json()["checks"]} == {"missing"}
        assert c.get("/api/health?recording=../x.csv").status_code == 404

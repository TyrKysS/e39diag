"""Engine health: measured values against rough limits, each judged only under its own condition.

The limits come from the guide "M57 Fehlersuche" 3.09 by U. Sendrowski, not from BMW. The thresholds
that decide when a condition is met are our own choice. Nothing here talks to the car.
"""

from __future__ import annotations

import csv
from pathlib import Path
from statistics import median
from typing import Callable, Iterable

from .defs import Definitions

RPM, RAIL, RAIL_SET, FEED = "dzmNmit", "anmKDF", "zumPQsoll", "anmVDF"
BOOST, BOOST_SET, PEDAL, SPEED, COOLANT = "ldmP_Llin", "ldmP_Lsoll", "mrmPWGfi", "fgmFGAKT", "anmWTF"
CYLINDERS = [f"dzmzMk{i}" for i in range(1, 7)]
CHANNELS = [RPM, RAIL, RAIL_SET, BOOST, BOOST_SET, FEED, PEDAL, SPEED, COOLANT, *CYLINDERS]

RUNNING = 500  # rpm; the starter alone turns the engine at 200 to 300
IDLE = (600, 950)  # rpm
WARM = 70.0  # °C; low enough that a car with a weak thermostat can be judged too
FULL_PEDAL = 95.0  # %
FULL_RAIL = 1300.0  # bar; below this setpoint the DDE does not ask for full pressure
LOAD_PEDAL, LOAD_RPM = 40.0, 1700  # the turbo cannot follow the setpoint at low revs
STEADY = 100.0  # mbar; the boost setpoint may move this much within STEADY_TIME
STEADY_TIME = 1.5
MAX_GAP = 2.0  # seconds without a reading before a stretch ends
MAX_AGE = 5.0  # seconds a live value stays valid; the slow ones are not read on every cycle
LONG_START = 2.0  # seconds of cranking seen before a low pressure counts as a fault

Row = tuple[float, dict]  # time, every value known at that time


def _met(v: dict, names: Iterable[str], test: Callable[..., bool]) -> bool:
    values = [v.get(n) for n in names]
    return None not in values and test(*values)


def _stretches(rows: list[Row], ok: Callable[[dict], bool], settle: float, least: float = 1.0) -> list[list[Row]]:
    """Runs of rows that meet the condition, without the first seconds, each at least that long."""
    runs: list[list[Row]] = []
    last = None
    for t, v in rows:
        if not ok(v):
            last = None
            continue
        if last is None or t - last > MAX_GAP:
            runs.append([])
        runs[-1].append((t, v))
        last = t
    runs = [[r for r in run if r[0] - run[0][0] >= settle] for run in runs]
    return [run for run in runs if run and run[-1][0] - run[0][0] >= least]


def _result(key: str, unit: str, limits: tuple[float | None, float | None], values: list[float] = (),
            value: float | None = None, reason: str = "condition", **more) -> dict:
    """values: everything measured under the condition; value: the one that is judged."""
    if value is None and values:
        value = median(values)
    low, high = limits
    state = ("unmeasured" if value is None else
             "bad" if low is not None and value < low or high is not None and value > high else "ok")
    return {"key": key, "unit": unit, "limits": list(limits), "state": state,
            "value": None if value is None else round(value, 2),
            "range": [round(min(values), 2), round(max(values), 2)] if values else None,
            "reason": reason if value is None else "", **more}


def _idle(v: dict) -> bool:
    return _met(v, (RPM, PEDAL, SPEED), lambda rpm, pedal, speed: IDLE[0] <= rpm <= IDLE[1] and pedal < 1 and speed < 1)


def _cylinders(rows: list[Row]) -> dict:
    runs = _stretches(rows, lambda v: _idle(v) and _met(v, (COOLANT, *CYLINDERS), lambda warm, *_: warm >= WARM), 3)
    each = [round(median(v[n] for run in runs for _, v in run), 2) for n in CYLINDERS] if runs else []
    return _result("cylinders", "mm³", (-2, 2), each, max(each, key=abs, default=None), cylinders=each)


def _feed(rows: list[Row]) -> dict:
    runs = _stretches(rows, lambda v: _met(v, (RPM, FEED), lambda rpm, _: rpm > RUNNING), 3)
    return _result("feed", "bar", (3.5, 4.5), [v[FEED] for run in runs for _, v in run])


def _rail_start(rows: list[Row]) -> dict:
    """The highest pressure while the starter turns the engine; the worst start counts."""
    peaks, missed = [], False
    crank: list[tuple[float, float]] | None = None  # None: not after a standstill
    last = None

    def end(started: bool) -> None:
        nonlocal missed
        if crank:
            peak = max(p for _, p in crank)
            # A few readings of a quick start may simply come before the pressure builds up.
            if peak >= 250 or crank[-1][0] - crank[0][0] >= LONG_START:
                peaks.append(peak)
                return
        missed = missed or started or bool(crank)

    for t, v in rows:
        rpm, rail = v.get(RPM), v.get(RAIL)
        if rpm is None or rail is None or (last is not None and t - last > MAX_GAP):
            crank = None
        if rpm is None or rail is None:
            continue
        last = t
        if rpm == 0:
            if crank:
                end(False)
            crank = []
        elif crank is not None:
            if rpm < RUNNING:
                crank.append((t, rail))
            else:
                end(True)
                crank = None
    return _result("rail_start", "bar", (250, None), peaks, min(peaks, default=None),
                   "short" if missed else "condition")


def _rail_idle(rows: list[Row]) -> dict:
    runs = _stretches(rows, lambda v: _idle(v) and v.get(RAIL) is not None, 3)
    return _result("rail_idle", "bar", (250, None), [v[RAIL] for run in runs for _, v in run])


def _rail_full(rows: list[Row]) -> dict:
    # The guide says "about 1350 bar"; 100 bar either way is our reading of it.
    def pressed(v: dict) -> bool:
        return _met(v, (RAIL, PEDAL, SPEED), lambda _, pedal, speed: pedal >= FULL_PEDAL and speed > 10)

    runs = _stretches(rows, lambda v: pressed(v) and (v.get(RAIL_SET) or 0) >= FULL_RAIL, 1)
    return _result("rail_full", "bar", (1250, 1450), [v[RAIL] for run in runs for _, v in run],
                   reason="setpoint" if _stretches(rows, pressed, 1) else "condition")


def _boost(rows: list[Row]) -> dict:
    """Actual minus setpoint while the setpoint is steady; the stretch that is furthest off counts."""
    def load(v: dict) -> bool:
        return _met(v, (RPM, BOOST, BOOST_SET, PEDAL, SPEED), lambda rpm, _, __, pedal, speed:
                    rpm >= LOAD_RPM and pedal >= LOAD_PEDAL and speed > 10)

    middles = []
    for run in _stretches(rows, load, 0):
        steady, first = [], 0
        for i, (t, v) in enumerate(run):
            while t - run[first][0] > STEADY_TIME:
                first += 1
            recent = [w[BOOST_SET] for _, w in run[max(first - 1, 0):i + 1]]
            if t - run[0][0] >= STEADY_TIME and max(recent) - min(recent) <= STEADY:
                steady.append((t, v))
        middles += [median(v[BOOST] - v[BOOST_SET] for _, v in part)
                    for part in _stretches(steady, lambda v: True, 0)]
    return _result("boost", "mbar", (-100, 100), middles, max(middles, key=abs, default=None))


# check -> the values it needs, whether it takes a drive
CHECKS: list[tuple[Callable[[list[Row]], dict], list[str], bool]] = [
    (_cylinders, [RPM, PEDAL, SPEED, COOLANT, *CYLINDERS], False),
    (_feed, [RPM, FEED], False),
    (_rail_start, [RPM, RAIL], False),
    (_rail_idle, [RPM, PEDAL, SPEED, RAIL], False),
    (_rail_full, [PEDAL, SPEED, RAIL, RAIL_SET], True),
    (_boost, [RPM, PEDAL, SPEED, BOOST, BOOST_SET], True),
]


def evaluate(rows: list[Row], live: bool = False) -> list[dict]:
    """Every check with its state: ok, bad or unmeasured. A drive is judged only from a recording."""
    seen = {n for _, v in rows for n, x in v.items() if x is not None}
    out = []
    for check, names, drive in CHECKS:
        if live and drive:
            out.append(check([]) | {"reason": "recording", "missing": []})
            continue
        result = check(rows)
        missing = [n for n in names if n not in seen] if result["state"] == "unmeasured" else []
        if missing:
            result["reason"] = "missing"
        out.append(result | {"missing": missing})
    return out


def from_samples(samples: list[dict]) -> list[Row]:
    """Live samples hold only what was read in that cycle, so the last known values are added."""
    known: dict[str, tuple[float, float | None]] = {}
    rows = []
    for s in samples:
        t = s["t"]
        known.update({n: (t, x) for n, x in s["v"].items()})
        rows.append((t, {n: x for n, (at, x) in known.items() if t - at <= MAX_AGE}))
    return rows


def read_recording(path: Path, defs: Definitions) -> list[Row]:
    """Rows of a recording. The columns are found by their headings, which may be Czech or English."""
    names = {}
    for n in CHANNELS:
        if m := defs.measurements.get(n):
            for lang in ("en", "cs"):
                names[f"{m.label[lang]} [{m.unit[lang]}]" if m.unit[lang] else m.label[lang]] = n
    rows = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        lines = csv.reader(f, delimiter=";")
        head = next(lines, [])
        columns = [(i, names[h]) for i, h in enumerate(head) if h in names]
        for cells in lines:
            if len(cells) != len(head):
                continue  # the last line of a recording that was cut off
            try:
                rows.append((float(cells[0].replace(",", ".")),
                             {n: float(cells[i].replace(",", ".")) if cells[i] else None for i, n in columns}))
            except ValueError:
                continue
    return rows

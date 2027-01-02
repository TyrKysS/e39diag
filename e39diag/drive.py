"""What a recorded drive says about two faults: heating lost at higher revs and a low fuel feed pressure.

Nothing here talks to the car. All thresholds are our own choice. Where the data does not
fit together the result is "unclear" with a reason, never a guess.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from statistics import mean, median

from .chassis import CHANNELS as UNIT_CHANNELS
from .defs import Definitions
from .health import COOLANT, FEED, PEDAL, RPM, RUNNING, SPEED, WARM, Row, read_recording

SIDES = ("l", "r")
FLAPS = [n for n in UNIT_CHANNELS if n.startswith("heat.flap_")]
# without these an event cannot be judged
NEEDED = [RPM, COOLANT, "heat.coolant", "heat.pump",
          *(f"heat.{n}_{s}" for n in ("core", "core_set", "demand", "valve") for s in SIDES)]
CHANNELS = [RPM, COOLANT, SPEED, FEED, PEDAL, *(n for n in UNIT_CHANNELS if n.startswith("heat."))]

LIMIT = 2200  # rpm; stretches above this are compared with the calmer driving around them
GAP = 5.0  # seconds without a reading before a stretch ends
DIP = 2.0  # seconds the revs may fall below the limit, as when changing gear
LEAST = 10.0  # seconds above the limit; each heating value is read about every 2.5 s
BEFORE, AFTER = 20.0, 30.0  # seconds looked at on either side
SIDE_LEAST = 8.0  # seconds needed before the stretch
END = 5.0  # the last seconds of a stretch, when a core has had time to cool down
HOT = 40.0  # °C; below this the core was not heating in the first place
COOLED, STAYED = 8.0, 4.0  # °C a core has to lose, or may lose at most
SET_FELL = 5.0  # °C
DEMAND_FELL = 15.0  # points of the control output
SWITCHED = 0.6  # change in the share of time an output is on; a pulsed valve is seen only a few times
HELD = 0.9  # share of time under power at which a valve counts as held closed
FLAP_MOVED = 15.0  # %
BLOWER_MOVED, KNOB_MOVED = 1.0, 1.0  # V, °C: someone changed the settings
COOLANT_APART = 15.0  # °C between the engine's and the climate control's reading of the same water
ABOVE_COOLANT = 10.0  # °C; a core cannot be hotter than the water that heats it


# ---- Heating

def _values(rows: list[Row], name: str) -> list[float]:
    return [v[name] for _, v in rows if v.get(name) is not None]


def _mid(rows: list[Row], name: str) -> float | None:
    values = _values(rows, name)
    return median(values) if values else None


def _share(rows: list[Row], name: str) -> float | None:
    values = _values(rows, name)
    return mean(values) if values else None


def _high_stretches(rows: list[Row]) -> list[tuple[int, int]]:
    """Index ranges with the revs above the limit; a short dip does not end one."""
    out: list[tuple[int, int]] = []
    first = last = None
    for i, (t, v) in enumerate(rows):
        if first is not None and (t - rows[last][0] > DIP or t - rows[i - 1][0] > GAP):
            out.append((first, last))
            first = None
        if v[RPM] > LIMIT:
            first, last = i if first is None else first, i
    if first is not None:
        out.append((first, last))
    return [(a, b) for a, b in out if rows[b][0] - rows[a][0] >= LEAST]


def _joined(rows: list[Row]) -> list[Row]:
    """The rows up to the first gap; they may also run backwards in time."""
    for i in range(1, len(rows)):
        if abs(rows[i][0] - rows[i - 1][0]) > GAP:
            return rows[:i]
    return rows


def _event(rows: list[Row], a: int, b: int) -> dict:
    """One stretch above the limit: the state before, at its end and after, and what that points to."""
    start, stop = rows[a][0], rows[b][0]
    calm = lambda part: [r for r in part if RUNNING < r[1][RPM] <= LIMIT]  # noqa: E731
    before = calm(_joined([r for r in reversed(rows[:a]) if start - r[0] <= BEFORE])[::-1])
    during = rows[a:b + 1]
    end = [r for r in during if stop - r[0] <= END]
    after = calm(_joined([r for r in rows[b:] if r[0] - stop <= AFTER]))

    def change(name: str, of=_mid, last: list[Row] = end) -> list[float | None]:
        return [None if x is None else round(x, 2) for x in (of(before, name), of(last, name))]

    event = {"t": round(start - rows[0][0], 1), "seconds": round(stop - start, 1),
             "rpm": round(max(v[RPM] for _, v in during)), "coolant": change(COOLANT),
             "pump": change("heat.pump", _share, during), "sides": {}, "flaps": {}, "cooled": []}
    for s in SIDES:
        back = _values(after, f"heat.core_{s}")
        event["sides"][s] = {"core": change(f"heat.core_{s}"), "back": round(max(back), 2) if back else None,
                             "set": change(f"heat.core_set_{s}"), "demand": change(f"heat.demand_{s}"),
                             "valve": change(f"heat.valve_{s}", _share, during)}
    for n in FLAPS:
        old, new = change(n)
        if None not in (old, new) and abs(new - old) >= FLAP_MOVED:
            event["flaps"][n] = [old, new]
    event["result"], event["reason"] = _judge(event, before, during, end)
    return event


def _judge(e: dict, before: list[Row], during: list[Row], end: list[Row]) -> tuple[str, str]:
    """(flow, control, hot or unclear, why it is unclear)"""
    if not before or before[-1][0] - before[0][0] < SIDE_LEAST:
        return "unclear", "before"
    if any(_mid(part, n) is None for part in (before, end) for n in NEEDED):
        return "unclear", "missing"
    if e["coolant"][0] < WARM:
        return "unclear", "cold"
    if abs(_mid(before, "heat.coolant") - e["coolant"][0]) > COOLANT_APART:
        return "unclear", "implausible"
    sides = e["sides"]
    if any(x["core"][0] > e["coolant"][0] + ABOVE_COOLANT for x in sides.values()):
        return "unclear", "implausible"
    if max(x["core"][0] for x in sides.values()) < HOT:
        return "unclear", "unheated"
    for n, limit in (("heat.blower", BLOWER_MOVED), ("heat.set_l", KNOB_MOVED), ("heat.set_r", KNOB_MOVED)):
        old, new = _mid(before, n), _mid(end, n)
        if None not in (old, new) and abs(new - old) >= limit:
            return "unclear", "settings"

    lost = {s: x["core"][0] - x["core"][1] for s, x in sides.items() if x["core"][0] >= HOT}
    cooled = [s for s, x in lost.items() if x >= COOLED]
    if not cooled:
        return ("hot", "") if max(lost.values()) <= STAYED else ("unclear", "slight")
    # Without the heat coming back the cooling may have nothing to do with the revs.
    if any(sides[s]["back"] is None or sides[s]["back"] - sides[s]["core"][1] < lost[s] / 2 for s in cooled):
        return "unclear", "no_return"
    e["cooled"] = cooled
    if e["pump"][0] - e["pump"][1] >= SWITCHED:
        return "control", ""
    for s in cooled:
        x = sides[s]
        demand = x["demand"][1] - x["demand"][0]
        if x["set"][0] - x["set"][1] >= SET_FELL or demand <= -DEMAND_FELL:
            return "control", ""
        # Power closes a valve. One that loses power opens in reply to a cooling core and is not the cause.
        if x["valve"][1] >= HELD or x["valve"][1] - x["valve"][0] >= SWITCHED:
            return "control", ""
    return "flow", ""


def heating(rows: list[Row]) -> dict:
    """The verdict needs two stretches that agree; one alone may be a coincidence."""
    seen = {n for _, v in rows for n, x in v.items() if x is not None}
    missing = [n for n in NEEDED if n not in seen]
    result = {"result": "unclear", "reason": "", "cooled": [], "missing": missing, "events": []}
    if missing:
        return result | {"reason": "missing"}
    known = [r for r in rows if r[1].get(RPM) is not None]
    events = result["events"] = [_event(known, a, b) for a, b in _high_stretches(known)]
    if not events:
        return result | {"reason": "no_events"}
    lost = [e for e in events if e["result"] in ("flow", "control")]
    hot = [e for e in events if e["result"] == "hot"]
    if not lost and not hot:
        reason, _ = Counter(e["reason"] for e in events).most_common(1)[0]
        return result | {"reason": reason}
    picked = lost or hot  # the fault need not show every time, so the stretches where it did decide
    if len(picked) < 2:
        return result | {"reason": "few"}
    if len({e["result"] for e in picked}) > 1:
        return result | {"reason": "mixed"}
    # a side counts when it cooled down in most of the stretches
    sides = [s for s in SIDES if sum(s in e["cooled"] for e in picked) > len(picked) / 2]
    return result | {"result": picked[0]["result"], "cooled": sides}


# ---- Fuel feed pressure

FEED_LOW = 3.5  # bar, from the guide the engine health tab uses
STEP = 500  # rpm in one line of the table
FEW = 5  # readings needed for a median
LOW_REVS, HIGH_REVS = 1500, 2500
FELL = 0.4  # bar
OFF, FULL = 5, 95  # % of the pedal
WORSE = 0.2  # bar lost during the drive at the same revs


def _median(values: list[float]) -> float | None:
    return round(median(values), 2) if len(values) >= FEW else None


def feed(rows: list[Row]) -> dict:
    """Whether the feed pressure falls with the revs, with the load, or is low all the time."""
    seen = {n for _, v in rows for n, x in v.items() if x is not None}
    result = {"result": "unclear", "reason": "", "limit": FEED_LOW, "missing": [n for n in (RPM, FEED, PEDAL) if n not in seen],
              "table": [], "fell": None, "load": None, "trend": None}
    if result["missing"]:
        return result | {"reason": "missing"}
    used = [(t, v) for t, v in rows if None not in (v.get(RPM), v.get(FEED), v.get(PEDAL)) and v[RPM] > RUNNING]
    # after the engine starts the pressure needs a moment
    used = [r for r in used if r[0] - used[0][0] >= 10]
    lines: dict[int, list[Row]] = {}
    for r in used:
        lines.setdefault(int(r[1][RPM] // STEP) * STEP, []).append(r)
    for rpm, part in sorted(lines.items()):
        line = {"rpm": [rpm, rpm + STEP], "all": _median(_values(part, FEED)),
                "off": _median([v[FEED] for _, v in part if v[PEDAL] < OFF]),
                "full": _median([v[FEED] for _, v in part if v[PEDAL] >= FULL])}
        if line["all"] is not None:
            result["table"].append(line)
    table = result["table"]
    low = [x["all"] for x in table if x["rpm"][1] <= LOW_REVS]
    high = [x["all"] for x in table if x["rpm"][0] >= HIGH_REVS]
    if not low or not high:
        return result | {"reason": "revs"}
    fell = result["fell"] = round(low[0] - high[-1], 2)
    both = [x["off"] - x["full"] for x in table if None not in (x["off"], x["full"])]
    load = result["load"] = round(median(both), 2) if both else None
    # the same revs early and late in the drive
    middle = (used[0][0] + used[-1][0]) / 2
    halves = [(_median([v[FEED] for t, v in p if t < middle]), _median([v[FEED] for t, v in p if t >= middle]), len(p))
              for p in lines.values()]
    halves = [(b - a, n) for a, b, n in halves if None not in (a, b)]
    if halves and used[-1][0] - used[0][0] >= 600:
        result["trend"] = round(sum(d * n for d, n in halves) / sum(n for _, n in halves), 2)
    if min(x["all"] for x in table) >= FEED_LOW:
        return result | {"result": "ok"}
    if max(fell, load or 0) < FELL:
        return result | {"result": "low"}
    if load is None:
        return result | {"reason": "load"}
    return result | {"result": "load" if load >= fell / 2 else "revs"}


def analyse(rows: list[Row]) -> dict:
    return {"heating": heating(rows), "feed": feed(rows), "worse": WORSE}


def read(path: Path, defs: Definitions) -> list[Row]:
    return read_recording(path, defs, CHANNELS)

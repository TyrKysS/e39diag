"""What changed between two saved scans of the whole car."""

from __future__ import annotations


def compare(old: dict, new: dict) -> dict:
    """Both arguments are saved scans. Units that were missing both times are left out."""
    before = {m["addr"]: m for m in old["modules"]}
    after = {m["addr"]: m for m in new["modules"]}
    units = []
    for addr in dict.fromkeys([*after, *before]):
        a, b = before.get(addr), after.get(addr)
        states = {m["state"] if m else "silent" for m in (a, b)}
        if states == {"silent"}:
            continue
        unit = {"addr": addr, "name": (b or a)["name"], "readable": states == {"ok"},
                "new": [], "gone": [], "stayed": []}
        units.append(unit)
        if not unit["readable"]:  # a unit that was not read says nothing about its faults
            continue
        was, now = ({f["code"]: f for f in m["faults"]} for m in (a, b))
        unit["new"] = [f for code, f in now.items() if code not in was]
        unit["gone"] = [f for code, f in was.items() if code not in now]
        unit["stayed"] = [f | {"before": was[code]["count"]} for code, f in now.items() if code in was]
    return {"old": old["time"], "new": new["time"], "units": units}

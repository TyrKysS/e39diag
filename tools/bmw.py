"""BMW's side of the comparison: its files, its programs and what they say, in the app's format.

Nothing of this is part of the app. The files stay in data/private/, which is never committed.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from best2 import Program
from e39diag import kwp
from e39diag.dde import VARIANT as DDE_VARIANT
from e39diag.defs import Measurement
from e39diag.modules import MODULES

PRIVATE_DIR = Path(__file__).resolve().parent.parent / "data" / "private"
SGBD_DIR = PRIVATE_DIR / "sgbd"
NO_ODOMETER = 655350  # 0xFFFF * 10 km: the DDE did not store the mileage

# SGBD unit -> (English, Czech)
UNITS = {
    "-": ("", ""),
    "Grad C": ("°C", "°C"),
    "1/min": ("rpm", "ot/min"),
    "mg/Hub Luft": ("mg/stroke", "mg/zdvih"),
    "mm^3": ("mm³", "mm³"),
    "m/s^2": ("m/s²", "m/s²"),
    "Grad KW": ("° crank", "° kliky"),
    "uS": ("µs", "µs"),
    "ul": ("µl", "µl"),
    "Sek.": ("s", "s"),
    "(km/h)/(1/min)": ("km/h per rpm", "km/h na ot/min"),
}

# In the D40M57A1 file only. This car has a DDE40KW0, where these addresses hold something else.
NOT_IN_THIS_CAR = {"admKTF", "anmKTF"}

# Our names of the live requests and values -> the jobs and results in BMW's files
JOBS = {
    "dsc_analog": "STATUS_IO_LESEN_ANALOG", "dsc_speed": "STATUS_IO_LESEN_GESCHW",
    "dsc_digital": "STATUS_IO_LESEN_DIGITAL", "lws_online": "STATUS_SG_ONLINE",
    "heat_analog": "STATUS_ANALOGEINGAENGE", "heat_control": "STATUS_REGLERGROESSEN", "heat_io": "STATUS_IO",
    "heat_flaps": "STATUS_MOTOR_KLAPPENPOSITION",
}
RESULTS = {
    "dsc.angle": "STAT_LENKWINKEL_WERT", "dsc.yaw": "STAT_DREHRATE_WERT",
    "dsc.lateral": "STAT_QUERBESCHLEUNIGUNG_WERT", "dsc.pressure": "STAT_DRUCK_WERT",
    "dsc.ignition": "STAT_ZUENDUNG_WERT", "dsc.brake_light_u": "STAT_BREMSLICHTSCHALTER_SPANNUNG_WERT",
    "dsc.sensor_u": "STAT_DREHZAHLFUEHLER_SPANNUNG_WERT", "dsc.button_u": "STAT_PASSIVTASTER_WERT",
    "dsc.wheel_fl": "STAT_RAD_GESCHW_VL_WERT", "dsc.wheel_fr": "STAT_RAD_GESCHW_VR_WERT",
    "dsc.wheel_rl": "STAT_RAD_GESCHW_HL_WERT", "dsc.wheel_rr": "STAT_RAD_GESCHW_HR_WERT",
    "lws.angle": "STAT_INLRW_G_WERT", "lws.rate": "STAT_INLRWPKT_G_WERT", "lws.speed": "STAT_WVREF_G_WERT",
    "heat.inside": "STAT_TINNEN_WERT", "heat.outside": "STAT_TAUSSEN_WERT",
    "heat.coolant": "STAT_TKUEHLERWASSER_WERT", "heat.core_l": "STAT_WT_LI_WERT", "heat.core_r": "STAT_WT_RE_WERT",
    "heat.blower": "STAT_GEBLAESE_PWM_WERT", "heat.supply": "STAT_KLEMME30_WERT", "heat.auc": "STAT_AUC_WERT",
    "heat.set_l": "STAT_SOLL_LI_WERT", "heat.set_r": "STAT_SOLL_RE_WERT", "heat.core_set_l": "STAT_WTSOLL_LI_WERT",
    "heat.core_set_r": "STAT_WTSOLL_RE_WERT", "heat.demand_l": "STAT_Y_LI_WERT", "heat.demand_r": "STAT_Y_RE_WERT",
    "heat.flap_vent": "STAT_BELUEFTUNG_WERT", "heat.flap_ram": "STAT_STAUDRUCK_WERT",
    "heat.flap_foot": "STAT_FUSSRAUM_WERT", "heat.flap_defrost": "STAT_ENTFROSTUNG_WERT",
    "heat.flap_rear": "STAT_FONDRAUM_WERT", "heat.flap_fresh": "STAT_FRISCHLUFT_WERT",
    "dsc.brake_light": "STAT_BREMSLICHT_SCHALTER_EIN", "dsc.brake": "STAT_BREMSSCHALTER_EIN",
    "dsc.handbrake": "STAT_HANDBREMSSCHALTER_EIN", "dsc.button": "STAT_PASSIVTASTER_EIN",
    "dsc.pump": "STAT_PUMPENMOTOR_EIN", "dsc.relay": "STAT_VENTILRELAIS_EIN",
    "heat.valve_l": "STAT_WASSERVENTIL_LI_EIN", "heat.valve_r": "STAT_WASSERVENTIL_RE_EIN",
    "heat.pump": "STAT_ZUSATZWASSERPUMPE_EIN", "heat.rear": "STAT_RELAIS_HECKSCHEIBE_EIN",
    "heat.jets": "STAT_SPRITZDUESENHEIZUNG_EIN",
}
INVERTED = {"dsc.brake"}  # the unit reports 1 at rest


# -- files -------------------------------------------------------------------

def find_file(folder: Path, name: str, suffix: str) -> Path | None:
    wanted = (name + suffix).lower()
    return next((f for f in folder.iterdir() if f.name.lower() == wanted), None) if folder.is_dir() else None


def copy_files(source: Path, target: Path = SGBD_DIR) -> int:
    """Copy the files the comparison needs, so it also works on a computer without EDIABAS."""
    target.mkdir(parents=True, exist_ok=True)
    programs = {f.stem.upper(): f for f in source.iterdir() if f.suffix.lower() == ".prg"}
    wanted = [programs[DDE_VARIANT]] if DDE_VARIANT in programs else []
    for m in MODULES:
        group = find_file(source, f"D_{m.addr:04X}", ".grp")
        if group is None or m.addr == kwp.DDE:
            continue
        wanted.append(group)
        # the variants a group can choose appear in it as plain names
        names = {n.decode("ascii").upper() for n in re.findall(rb"[A-Za-z0-9_]{2,12}(?=\0)", Program(group).code)}
        wanted += [programs[n] for n in sorted(names & programs.keys())]
    for f in wanted:
        shutil.copyfile(f, target / f.name)
    return len(wanted)


# -- faults ------------------------------------------------------------------

PRESENT = {
    **dict.fromkeys(("Fehler momentan vorhanden", "Fehler aktuell vorhanden", "Fehler zur Zeit aktiv",
                     "Fehler aktiv"), True),
    **dict.fromkeys(("Fehler momentan nicht vorhanden", "Fehler nicht vorhanden", "Fehler zur Zeit nicht aktiv",
                     "Fehler nicht aktiv", "Fehler inaktiv"), False),
}
NOISE = {"", "--", "-", "nicht belegt", "Fehler nicht sporadisch", "Fehler ist nicht sporadisch"}
# The DSC lists the state of every function; only the ones that were switched on matter.
QUIET = re.compile(r"(-Regelung|ACB|HBA|ECD|HDC) passiv$|nicht passiv geschaltet$|^BLS nicht betaetigt$")


def german(text: str) -> dict[str, str]:
    text = " ".join(text.split())
    return {"en": text, "cs": text, "de": text}


def describe_fault(result: dict, dde: bool) -> dict:
    """One result set of FS_LESEN -> what the app shows, in BMW's words."""
    number = int(result["F_ORT_NR"]) & 0xFFFF
    code = f"{number:04X}" if dde else f"{number:02X}"
    present, notes = None, []
    count = int(result.get("F_ART_ANZ", 0) or 0)
    for i in range(1, min(count, 20) + 1):
        text = " ".join(str(result.get(f"F_ART{i}_TEXT", "")).split())
        if text in PRESENT:
            present = PRESENT[text]
        elif (code, text) == ("72", "Zuendkreis verkoppelt"):
            notes.append(german("SLV codiert aber nicht k-Bus"))  # two texts have the same number; the other one is meant
        elif text not in NOISE and not QUIET.search(text) and german(text) not in notes:
            notes.append(german(text))
    # Values stored with the fault. A unit can keep several sets: the first time, the last time...
    conditions: list[list[dict]] = []
    for i in range(1, 20):
        text, value = str(result.get(f"F_UW{i}_TEXT", "--")).strip(), result.get(f"F_UW{i}_WERT")
        unit = str(result.get(f"F_UW{i}_EINH", "")).strip()
        if text in NOISE or "nbekannt" in text or not isinstance(value, (int, float)):
            continue
        if text == "Fehler aufgetreten bei" and value >= NO_ODOMETER:
            continue
        if not conditions or any(c["label"]["de"] == text for c in conditions[-1]):
            conditions.append([])
        if "=" in unit:
            unit = "-"  # "1=ein / 0=aus"
        en, cs = UNITS.get(unit, ("", "") if unit.startswith("-") else (unit, unit))
        conditions[-1].append({"label": german(text), "value": round(value, 1), "unit": {"en": en, "cs": cs}})
    raw = result.get("F_HEX_CODE", b"")
    return {"code": code, "label": german(str(result.get("F_ORT_TEXT", ""))),
            "present": present, "count": int(result.get("F_HFK", 0) or 0), "notes": notes,
            "conditions": conditions, "raw": raw.hex(" ") if isinstance(raw, bytes) else ""}


# -- engine values -----------------------------------------------------------

def measurements(raw: dict) -> dict[str, Measurement]:
    """The table of engine values, as sgbd.extract wrote it."""
    values = {}
    for m in raw["measurements"]:
        if m["name"] not in NOT_IN_THIS_CAR:
            en, cs = UNITS.get(m["unit"], (m["unit"], m["unit"]))
            values[m["name"]] = Measurement(m["name"], m["addr"], m["signed"], m["factor"], m["offset"],
                                            {"en": en, "cs": cs}, german(m["de"]))
    return values

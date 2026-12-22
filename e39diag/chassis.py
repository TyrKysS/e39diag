"""Live values of the DSC and the steering angle sensor, read by BMW's own status jobs.

Only the read requests listed in modules.LIVE_READS reach the car. The units are
identified once per connection, and only the versions of the reference car are read.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import modules
from .best2 import Best2Error, Interpreter, NoAnswer, Program
from .modules import SGBD_DIR, CarLink, find_file
from .sgbd import SgbdError
from .transport import Transport

DSC, LWS = 0x56, 0x57
# The versions whose replies the jobs below were checked for.
VARIANTS = {DSC: "DSC57", LWS: "LWS5_1B"}


@dataclass(frozen=True)
class Job:
    key: str
    addr: int
    name: str  # the job in the SGBD file
    request: bytes  # what it sends after the ident
    data: int  # bytes after the status byte it decodes; a shorter reply would read as zeros


JOBS = {j.key: j for j in [
    Job("dsc_analog", DSC, "STATUS_IO_LESEN_ANALOG", b"\x0b\x01", 13),
    Job("dsc_speed", DSC, "STATUS_IO_LESEN_GESCHW", b"\x0b\x00", 10),
    Job("dsc_digital", DSC, "STATUS_IO_LESEN_DIGITAL", b"\x0b\x02", 8),
    Job("lws_online", LWS, "STATUS_SG_ONLINE", b"\x1b\x01", 8),
]}


@dataclass(frozen=True)
class Channel:
    name: str
    job: str
    result: str
    label: dict[str, str]
    unit: dict[str, str]
    switch: bool = False


def _value(name, job, result, en, cs, unit_en="", unit_cs=None):
    return Channel(name, job, result, {"en": en, "cs": cs}, {"en": unit_en, "cs": unit_cs or unit_en})


def _switch(name, result, en, cs):
    return Channel(name, "dsc_digital", result, {"en": en, "cs": cs}, {"en": "", "cs": ""}, switch=True)


CHANNELS = {c.name: c for c in [
    _value("dsc.angle", "dsc_analog", "STAT_LENKWINKEL_WERT", "Steering angle (DSC)", "Úhel natočení volantu (DSC)", "°"),
    _value("dsc.yaw", "dsc_analog", "STAT_DREHRATE_WERT", "Yaw rate", "Stáčivá rychlost", "°/s"),
    _value("dsc.lateral", "dsc_analog", "STAT_QUERBESCHLEUNIGUNG_WERT", "Lateral acceleration", "Příčné zrychlení",
           "m/s²"),
    _value("dsc.pressure", "dsc_analog", "STAT_DRUCK_WERT", "Brake pressure", "Tlak brzd", "bar"),
    _value("dsc.ignition", "dsc_analog", "STAT_ZUENDUNG_WERT", "Ignition voltage (DSC)", "Napětí zapalování (DSC)", "V"),
    _value("dsc.brake_light_u", "dsc_analog", "STAT_BREMSLICHTSCHALTER_SPANNUNG_WERT", "Brake light switch voltage",
           "Napětí spínače brzdových světel", "V"),
    _value("dsc.sensor_u", "dsc_analog", "STAT_DREHZAHLFUEHLER_SPANNUNG_WERT", "Wheel speed sensor supply",
           "Napájení snímačů otáček kol", "V"),
    _value("dsc.button_u", "dsc_analog", "STAT_PASSIVTASTER_WERT", "DSC button voltage", "Napětí tlačítka DSC", "V"),
    _value("dsc.wheel_fl", "dsc_speed", "STAT_RAD_GESCHW_VL_WERT", "Front left wheel", "Levé přední kolo", "km/h"),
    _value("dsc.wheel_fr", "dsc_speed", "STAT_RAD_GESCHW_VR_WERT", "Front right wheel", "Pravé přední kolo", "km/h"),
    _value("dsc.wheel_rl", "dsc_speed", "STAT_RAD_GESCHW_HL_WERT", "Rear left wheel", "Levé zadní kolo", "km/h"),
    _value("dsc.wheel_rr", "dsc_speed", "STAT_RAD_GESCHW_HR_WERT", "Rear right wheel", "Pravé zadní kolo", "km/h"),
    _switch("dsc.brake_light", "STAT_BREMSLICHT_SCHALTER_EIN", "Brake light switch", "Spínač brzdových světel"),
    _switch("dsc.brake", "STAT_BREMSSCHALTER_EIN", "Brake pedal switch", "Spínač brzdového pedálu"),
    _switch("dsc.handbrake", "STAT_HANDBREMSSCHALTER_EIN", "Handbrake switch", "Spínač ruční brzdy"),
    _switch("dsc.button", "STAT_PASSIVTASTER_EIN", "DSC button", "Tlačítko DSC"),
    _switch("dsc.pump", "STAT_PUMPENMOTOR_EIN", "Pump motor", "Motor čerpadla"),
    _switch("dsc.relay", "STAT_VENTILRELAIS_EIN", "Valve relay", "Relé ventilů"),
    _value("lws.angle", "lws_online", "STAT_INLRW_G_WERT", "Steering angle (sensor)", "Úhel natočení volantu (snímač)",
           "°"),
    _value("lws.rate", "lws_online", "STAT_INLRWPKT_G_WERT", "Steering speed", "Rychlost otáčení volantu", "°/s"),
    _value("lws.speed", "lws_online", "STAT_WVREF_G_WERT", "Reference speed (sensor)", "Referenční rychlost (snímač)",
           "km/h"),
]}


class UnitLink(CarLink):
    """Asks for the ident only once: every status job starts with it, and the unit does not change."""

    def __init__(self, t: Transport, addr: int):
        super().__init__(t, addr)
        self.ident: bytes | None = None

    def transmit(self, request: bytes) -> bytes:
        is_ident = request[2:] == b"\x00"
        if is_ident and self.ident:
            return self.ident
        reply = super().transmit(request)
        del self.log[:-20]  # read for hours, so only the latest is kept
        if is_ident:
            self.ident = reply
        else:
            job = next((j for j in JOBS.values() if j.addr == self.addr and j.request == request[2:]), None)
            if job and len(reply) - 4 < job.data:
                raise NoAnswer("reply is too short")
        return reply


class ChassisReader:
    """Reads the chassis units over the line the engine uses too."""

    def __init__(self, t: Transport, folder: Path = SGBD_DIR):
        self.t, self.folder = t, folder
        self.units: dict[int, Interpreter] = {}
        self.variants: dict[int, str] = {}
        self.errors: dict[int, str] = {}

    def _unit(self, addr: int) -> Interpreter | None:
        """The program of a unit, or None when the unit cannot be read."""
        if addr in self.units:
            return self.units[addr]
        if addr in self.errors:
            return None
        link = UnitLink(self.t, addr)
        try:
            modules.is_present(link)
            variant = modules.read_variant(link, self.folder)
            self.variants[addr] = variant
            if variant != VARIANTS[addr]:
                raise Best2Error("this version of the unit is not supported")
            path = find_file(self.folder, variant, ".prg")
            if path is None:
                raise SgbdError(f"{variant}.prg is missing, run 'e39diag extract'")
            self.units[addr] = Interpreter(Program(path), link)
        except (NoAnswer, Best2Error, SgbdError) as e:
            self.errors[addr] = str(e)
            return None
        return self.units[addr]

    def read(self, key: str) -> dict[str, float | None]:
        """Values of one job by channel name; empty when its unit cannot be read.

        Raises NoAnswer when a readable unit did not answer this time.
        """
        job = JOBS[key]
        unit = self._unit(job.addr)
        if unit is None:
            return {}
        try:
            sets = unit.run(job.name)
        except Best2Error as e:
            raise NoAnswer(str(e)) from e
        results = {k: v for s in sets for k, v in s.items()}
        if results.get("JOB_STATUS") != "OKAY":
            raise NoAnswer(f"the control unit refused: {results.get('JOB_STATUS', 'no result')}")
        values = {}
        for c in CHANNELS.values():
            if c.job == key:
                v = results.get(c.result)
                values[c.name] = None if v is None else round(float(v), 4)
        return values

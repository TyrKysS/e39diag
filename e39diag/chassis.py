"""Live values of the DSC, the steering angle sensor and the heating, read by BMW's own status jobs.

Only the read requests listed in modules.LIVE_READS reach the car. The version of a
unit is found once per connection, and only the versions of the reference car are read.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

from . import ds2, modules
from .best2 import Best2Error, Interpreter, NoAnswer, Program
from .modules import SGBD_DIR, CarLink, find_file
from .sgbd import SgbdError
from .transport import Transport

DSC, LWS, IHKA = 0x56, 0x57, 0x5B
# The versions whose replies the jobs below were checked for.
VARIANTS = {DSC: "DSC57", LWS: "LWS5_1B", IHKA: "IHKA39_5"}
# A status read needs an ident before it. On the car the steering angle sensor refused the read
# (B0) from about 6 s after its ident on, and the DSC was silent after a few minutes without
# requests. BMW's jobs send the ident every time. The DSC, asked several times a second, stays
# ready without it. Seconds since the last reply for which the ident is not sent again:
IDENT_VALID = {DSC: 1.5, LWS: 0.0, IHKA: 0.0}
# BMW's jobs for the climate control send no ident. It is sent here after a break of so many seconds.
IHKA_BREAK = 5.0
# The sensor misses a request that comes less than 5 ms after a reply of the engine; 30 ms was enough.
LINE_PAUSE = 0.03
SHOW_AFTER = 2  # failed reads of one job in a row before it is reported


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
    Job("heat_analog", IHKA, "STATUS_ANALOGEINGAENGE", b"\x0b\x01", 18),
    Job("heat_control", IHKA, "STATUS_REGLERGROESSEN", b"\x0b\x02", 28),
    Job("heat_io", IHKA, "STATUS_IO", b"\x0b\x04", 3),
    Job("heat_flaps", IHKA, "STATUS_MOTOR_KLAPPENPOSITION", b"\x0b\x06", 6),
]}


@dataclass(frozen=True)
class Channel:
    name: str
    job: str
    result: str
    label: dict[str, str]
    unit: dict[str, str]
    switch: bool = False
    inverted: bool = False  # the unit reports 1 at rest


def _value(name, job, result, en, cs, unit_en="", unit_cs=None):
    return Channel(name, job, result, {"en": en, "cs": cs}, {"en": unit_en, "cs": unit_cs or unit_en})


def _switch(name, result, en, cs, inverted=False, job="dsc_digital"):
    return Channel(name, job, result, {"en": en, "cs": cs}, {"en": "", "cs": ""}, True, inverted)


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
    _switch("dsc.brake", "STAT_BREMSSCHALTER_EIN", "Brake pedal switch", "Spínač brzdového pedálu",
            inverted=True),  # on the car: 1 with the pedal released, 0 with it pressed
    _switch("dsc.handbrake", "STAT_HANDBREMSSCHALTER_EIN", "Handbrake switch", "Spínač ruční brzdy"),
    _switch("dsc.button", "STAT_PASSIVTASTER_EIN", "DSC button", "Tlačítko DSC"),
    _switch("dsc.pump", "STAT_PUMPENMOTOR_EIN", "Pump motor", "Motor čerpadla"),
    _switch("dsc.relay", "STAT_VENTILRELAIS_EIN", "Valve relay", "Relé ventilů"),
    _value("lws.angle", "lws_online", "STAT_INLRW_G_WERT", "Steering angle (sensor)", "Úhel natočení volantu (snímač)",
           "°"),
    _value("lws.rate", "lws_online", "STAT_INLRWPKT_G_WERT", "Steering speed", "Rychlost otáčení volantu", "°/s"),
    _value("lws.speed", "lws_online", "STAT_WVREF_G_WERT", "Reference speed (sensor)", "Referenční rychlost (snímač)",
           "km/h"),
    _value("heat.inside", "heat_analog", "STAT_TINNEN_WERT", "Inside temperature", "Teplota v interiéru", "°C"),
    _value("heat.outside", "heat_analog", "STAT_TAUSSEN_WERT", "Outside temperature (climate control)",
           "Venkovní teplota (klimatizace)", "°C"),
    _value("heat.coolant", "heat_analog", "STAT_TKUEHLERWASSER_WERT", "Coolant temperature (climate control)",
           "Teplota chladicí kapaliny (klimatizace)", "°C"),
    _value("heat.core_l", "heat_analog", "STAT_WT_LI_WERT", "Heater core, left", "Výměník topení vlevo", "°C"),
    _value("heat.core_r", "heat_analog", "STAT_WT_RE_WERT", "Heater core, right", "Výměník topení vpravo", "°C"),
    _value("heat.blower", "heat_analog", "STAT_GEBLAESE_PWM_WERT", "Blower control voltage", "Řídicí napětí ventilátoru",
           "V"),
    _value("heat.supply", "heat_analog", "STAT_KLEMME30_WERT", "Supply voltage (climate control)",
           "Napájecí napětí (klimatizace)", "V"),
    _value("heat.auc", "heat_analog", "STAT_AUC_WERT", "Air quality sensor voltage", "Napětí snímače kvality vzduchu",
           "V"),
    _value("heat.set_l", "heat_control", "STAT_SOLL_LI_WERT", "Set temperature, left", "Nastavená teplota vlevo", "°C"),
    _value("heat.set_r", "heat_control", "STAT_SOLL_RE_WERT", "Set temperature, right", "Nastavená teplota vpravo", "°C"),
    _value("heat.core_set_l", "heat_control", "STAT_WTSOLL_LI_WERT", "Heater core setpoint, left",
           "Požadovaná teplota výměníku vlevo", "°C"),
    _value("heat.core_set_r", "heat_control", "STAT_WTSOLL_RE_WERT", "Heater core setpoint, right",
           "Požadovaná teplota výměníku vpravo", "°C"),
    _value("heat.demand_l", "heat_control", "STAT_Y_LI_WERT", "Control output, left", "Výstup regulace vlevo", "%"),
    _value("heat.demand_r", "heat_control", "STAT_Y_RE_WERT", "Control output, right", "Výstup regulace vpravo", "%"),
    # whether power opens or closes the valves is not known from the file, so only the output is named
    _switch("heat.valve_l", "STAT_WASSERVENTIL_LI_EIN", "Water valve left powered", "Vodní ventil vlevo pod napětím",
            job="heat_io"),
    _switch("heat.valve_r", "STAT_WASSERVENTIL_RE_EIN", "Water valve right powered", "Vodní ventil vpravo pod napětím",
            job="heat_io"),
    _switch("heat.pump", "STAT_ZUSATZWASSERPUMPE_EIN", "Auxiliary water pump", "Přídavné vodní čerpadlo", job="heat_io"),
    _switch("heat.rear", "STAT_RELAIS_HECKSCHEIBE_EIN", "Rear window heating", "Vyhřívání zadního skla", job="heat_io"),
    _switch("heat.jets", "STAT_SPRITZDUESENHEIZUNG_EIN", "Washer jet heating", "Vyhřívání trysek ostřikovačů",
            job="heat_io"),
    _value("heat.flap_vent", "heat_flaps", "STAT_BELUEFTUNG_WERT", "Face vents", "Střední výdechy", "%"),
    _value("heat.flap_ram", "heat_flaps", "STAT_STAUDRUCK_WERT", "Ram air", "Náporový vzduch", "%"),
    _value("heat.flap_foot", "heat_flaps", "STAT_FUSSRAUM_WERT", "Footwell", "Prostor nohou", "%"),
    _value("heat.flap_defrost", "heat_flaps", "STAT_ENTFROSTUNG_WERT", "Windscreen", "Čelní sklo", "%"),
    _value("heat.flap_rear", "heat_flaps", "STAT_FONDRAUM_WERT", "Rear passengers", "Zadní prostor", "%"),
    _value("heat.flap_fresh", "heat_flaps", "STAT_FRISCHLUFT_WERT", "Fresh air", "Čerstvý vzduch", "%"),
]}


class UnitLink(CarLink):
    """Every status job starts with the ident; it is left out while the unit is known to be ready."""

    def __init__(self, t: Transport, addr: int):
        super().__init__(t, addr)
        self.ident: bytes | None = None
        self.heard = 0.0  # when the unit last replied
        self.pause = LINE_PAUSE

    def set_parameters(self, values: list[int]) -> None:
        super().set_parameters(values)
        self.pause = max(self.pause, LINE_PAUSE)

    def line_used(self) -> None:
        """Another unit has just been talking, so the next request waits for the pause."""
        self._last = time.monotonic()

    def transmit(self, request: bytes) -> bytes:
        is_ident = request[2:] == b"\x00"
        if is_ident and self.ident and time.monotonic() - self.heard < IDENT_VALID[self.addr]:
            return self.ident
        ident, self.ident = self.ident, None  # after a failure the next job starts with a new one
        reply = super().transmit(request)
        del self.log[:-20]  # read for hours, so only the latest is kept
        job = next((j for j in JOBS.values() if j.addr == self.addr and j.request == request[2:]), None)
        if job and reply[2] != ds2.STATUS_OK:
            raise NoAnswer("the unit refused the request")
        if job and len(reply) - 4 < job.data:
            raise NoAnswer("reply is too short")
        self.ident = reply if is_ident else ident
        self.heard = time.monotonic()
        return reply


class ChassisReader:
    """Reads the chassis units and the climate control over the line the engine uses too."""

    def __init__(self, t: Transport, folder: Path = SGBD_DIR):
        self.t, self.folder = t, folder
        self.units: dict[int, Interpreter] = {}
        self.variants: dict[int, str] = {}
        self.errors: dict[int, str] = {}
        self._failed: dict[str, tuple[int, str]] = {}  # job -> failures in a row, the last reason

    @property
    def failing(self) -> dict[int, str]:
        """Units whose reads keep failing. A single missed reply is not worth reporting."""
        return {JOBS[k].addr: e for k, (n, e) in self._failed.items() if n >= SHOW_AFTER}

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

        A single failure also gives nothing, so the last values stay. When the failures go on,
        the values are None: old ones must not look like live ones.
        """
        try:
            values = self._read(key)
        except NoAnswer as e:  # a passing problem: the unit stays readable
            self.t.log.note(f"chassis {key}: {e}")
            count = self._failed.get(key, (0, ""))[0] + 1
            self._failed[key] = count, str(e)
            return {c.name: None for c in CHANNELS.values() if c.job == key} if count >= SHOW_AFTER else {}
        self._failed.pop(key, None)
        return values

    def _read(self, key: str) -> dict[str, float | None]:
        job = JOBS[key]
        unit = self._unit(job.addr)
        if unit is None:
            return {}
        unit.link.line_used()
        try:
            if job.addr == IHKA and time.monotonic() - unit.link.heard > IHKA_BREAK:
                unit.link.transmit(bytes([IHKA, 4, 0]))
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
                values[c.name] = None if v is None else 1.0 - bool(v) if c.inverted else round(float(v), 4)
        return values

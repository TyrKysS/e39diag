"""Background connection to the car, shared by the web app and the command line.

One worker thread owns the cable. It polls the selected values, reconnects when
the link drops, and runs other requests (faults) between two polls.
"""

from __future__ import annotations

import csv
import json
import platform
import queue
import threading
import time
from collections import deque
from concurrent.futures import Future
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import chassis, components, modules, report
from .best2 import Best2Error, NoAnswer
from .dde import MAX_PER_REQUEST, Dde, Fault
from .defs import Definitions
from .ds2 import Ds2Error
from .kwp import STAR_PAUSE, KwpError, KwpTimeout
from .log import CommLog
from .sgbd import SgbdError
from .transport import Transport, TransportError

# Read on every cycle: exactly one request. Everything else takes turns.
FAST = ["dzmNmit", "ldmP_Llin", "ldmP_Lsoll", "anmKDF", "zumPQsoll", "armM_List", "armM_Lsoll"]
SLOW = ["anmWTF", "anmLTF", "anmUBT", "mrmPWGfi", "mrmM_EAKT", "fgmFGAKT"]
CYLINDERS = [f"dzmzMk{i}" for i in range(1, 7)]
DEFAULT_CHANNELS = FAST + SLOW + CYLINDERS

HISTORY_SECONDS = 300
CHASSIS_RETRY = 10.0  # seconds before a chassis unit that could not be read is tried again
RETRY_SECONDS = 2.0
CLEAR_SETTLE = 1.5  # lets the units finish erasing before they are read again
START_WITHIN = 3.0  # seconds; a component test that had to wait longer is not started
ERRORS = (KwpError, Ds2Error, TransportError, OSError)  # SerialException is an OSError


class Recorder:
    """CSV that Czech Excel opens directly: semicolons and decimal commas."""

    def __init__(self, folder: Path, names: list[str], defs: Definitions, lang: str = "en"):
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / f"{datetime.now():%Y-%m-%d_%H-%M-%S}.csv"
        self.names = names
        self.rows = 0
        self._file = open(self.path, "w", encoding="utf-8-sig", newline="")
        self._csv = csv.writer(self._file, delimiter=";")
        head = []
        for n in names:
            m = defs.measurements.get(n) or chassis.CHANNELS[n]
            head.append(f"{m.label[lang]} [{m.unit[lang]}]" if m.unit[lang] else m.label[lang])
        self._csv.writerow(["t [s]", *head])
        self._t0: float | None = None

    def write(self, t: float, values: dict[str, float | None]) -> None:
        if self._t0 is None:
            self._t0 = t
        cells = [f"{t - self._t0:.2f}"]
        for n in self.names:
            v = values.get(n)
            cells.append("" if v is None else f"{v:g}" if abs(v) < 1e5 else f"{v:.0f}")
        self._csv.writerow([c.replace(".", ",") for c in cells])
        self.rows += 1
        if self.rows % 10 == 0:
            self._file.flush()  # a drive survives a crash or an empty laptop battery

    def close(self) -> None:
        self._file.close()


class Session:
    def __init__(self, defs: Definitions, open_transport: Callable[[], Transport],
                 recordings: Path, simulated: bool = False, log: CommLog | None = None):
        self.defs = defs
        self.simulated = simulated
        self.log = log or CommLog()
        self.supported = True
        self.recordings = recordings
        self.scans = recordings.parent / "scans" if not simulated else recordings / "scans"
        self.cleared = recordings.parent / "cleared" if not simulated else recordings / "cleared"
        self.comm = recordings.parent / "comm" if not simulated else recordings / "comm"
        self.tests = recordings.parent / "tests" if not simulated else recordings / "tests"
        self.reports = recordings.parent / "reports" if not simulated else recordings / "reports"
        self.test: dict | None = None  # the component test that runs or ran last
        self.results: dict[str, dict] = {}  # what the user saw, by component
        self._results_path: Path | None = None
        self._stop_test = threading.Event()
        self.scanning: dict | None = None
        self._open = open_transport
        self._lock = threading.Condition()
        self._jobs: queue.Queue[tuple[Callable[[Dde], object], Future]] = queue.Queue()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="car", daemon=True)
        self._recorder: Recorder | None = None
        self._selected = [n for n in DEFAULT_CHANNELS if n in defs.measurements]
        self._seq = 0
        self._samples: deque[tuple[int, float, dict]] = deque()
        self._latest: dict[str, float | None] = {}
        self.state = "connecting"
        self.error = ""
        self.hardware = ""
        self.rate = 0.0
        self.unsupported: list[str] = []
        self.cylinder_test = False
        self.missed = 0
        self.chassis: dict = {"variants": {}, "errors": {}}  # what the chassis reader found out

    # -- called from other threads ------------------------------------------

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=12)
        self.stop_recording()

    def select(self, names: list[str]) -> list[str]:
        """Choose what to poll; unknown names are ignored."""
        with self._lock:
            self._selected = [n for n in dict.fromkeys(names)
                              if n in self.defs.measurements or n in chassis.CHANNELS]
            return self._selected

    def call(self, fn: Callable[[Dde], object], timeout: float = 15.0):
        """Run fn on the car thread and return its result."""
        if self.state != "connected":
            raise TransportError("not connected to the car")
        if self.testing:
            raise TransportError("a component test is running")
        future: Future = Future()
        self._jobs.put((fn, future))
        try:
            return future.result(timeout)
        finally:
            future.cancel()

    def faults(self) -> list[Fault]:
        def run(dde: Dde) -> list[Fault]:
            with self._saved_log("engine"):
                return dde.read_faults()
        return self.call(run)

    def set_cylinder_test(self, on: bool) -> None:
        def run(dde: Dde) -> None:
            dde.set_cylinder_test(on)
            with self._lock:
                self.cylinder_test = on
                for n in CYLINDERS:
                    self._latest.pop(n, None)
                self._lock.notify_all()
        self.call(run)

    @contextmanager
    def _saved_log(self, what: str):
        """Keep what was said to the car meanwhile in logs/comm/, above all when it fails."""
        start, name, outcome = self.log.mark(), f"{datetime.now():%Y-%m-%d_%H-%M-%S}_{what}.log", "ok"
        try:
            yield
        except Exception as e:
            outcome = f"{type(e).__name__}: {e}"
            raise
        finally:
            try:
                self.comm.mkdir(parents=True, exist_ok=True)
                (self.comm / name).write_text("\n".join([*self._log_head(), f"{what}: {outcome}", "",
                                                         self.log.recent(start), ""]), encoding="utf-8")
            except OSError as e:  # a full disk must not spoil the reading itself
                self.log.note(f"the communication log was not saved: {e}")

    def _progress(self, phase: str):
        def progress(done: int, module: modules.Module) -> None:
            if self._stop.is_set():
                raise TransportError("the app is closing")
            with self._lock:
                self.scanning = {"phase": phase, "done": done, "total": len(modules.MODULES),
                                 "name": {"en": module.en, "cs": module.cs}}
                self._lock.notify_all()
        return progress

    def _read_units(self, dde: Dde, phase: str = "read", only: set[int] | None = None) -> dict:
        try:
            reports = modules.scan(dde.t, self.defs, modules.read_texts(),
                                   progress=self._progress(phase), only=only)
        finally:
            self.scanning = None
        return {"time": datetime.now().isoformat(timespec="seconds"),
                "modules": [r.as_dict() for r in reports]}

    @staticmethod
    def _save(folder: Path, result: dict, path: Path | None = None) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        path = path or folder / f"{datetime.now():%Y-%m-%d_%H-%M-%S}.json"
        path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        return path

    def scan(self) -> dict:
        """Read the faults of every control unit. Live values pause meanwhile."""
        def run(dde: Dde) -> dict:
            with self._saved_log("scan"):
                try:
                    return self._read_units(dde)
                finally:
                    dde.connect()

        result = self.call(run, timeout=240)
        self._save(self.scans, result)
        return result

    def clear_faults(self, addrs: list[int]) -> dict:
        """Clear the faults of exactly these units, then read the whole car again.

        The units are read and saved to logs/cleared/ first. A unit that could not be
        read, or has no faults, is left alone.
        """
        wanted = set(addrs)
        if not wanted:
            raise ValueError("no units chosen")
        if wanted - modules.CLEAR.keys():
            raise ValueError("this unit cannot be cleared")

        def clear(dde: Dde) -> dict:
            rpm = dde.read(["dzmNmit"]).get("dzmNmit")  # also refuses an engine that is not supported
            if rpm != 0 and not self.simulated:
                raise TransportError("the engine is running")
            try:
                backup = self._read_units(dde, "backup", wanted)
                path = self._save(self.cleared, backup)
                done, sent = [], set()
                for m in backup["modules"]:
                    if m["state"] == "ok" and not m["faults"]:
                        continue
                    addr = int(m["addr"], 16)
                    self._progress("clear")(len(done), modules.Module(addr, **m["name"]))
                    if m["state"] == "ok" and modules.CLEAR_VARIANTS[addr] == m["variant"]:
                        sent.add(m["addr"])
                    error = (modules.clear_module(dde.t, addr, m["variant"]) if m["state"] == "ok"
                             else "could not be read, so it was not cleared")
                    done.append({"addr": m["addr"], "name": m["name"], "before": len(m["faults"]), "error": error})
                    self._save(self.cleared, backup | {"cleared": done}, path)
                self._stop.wait(CLEAR_SETTLE)
                try:
                    after = self._read_units(dde, "verify")
                except ERRORS as e:
                    raise TransportError("the faults were cleared, but reading them again failed") from e
                # The DSC answers "busy" while it is erasing, so an empty fault memory counts, not the answer.
                empty = {m["addr"] for m in after["modules"] if m["state"] == "ok" and not m["faults"]}
                for c in done:
                    if c["error"] and c["addr"] in sent & empty:
                        c["error"] = ""
                self._save(self.cleared, backup | {"cleared": done}, path)
                return after | {"cleared": done}
            finally:
                self.scanning = None
                dde.connect()

        def run(dde: Dde) -> dict:
            with self._saved_log("clear"):
                return clear(dde)

        result = self.call(run, timeout=400)
        self._save(self.scans, result)
        return result

    def last_scan(self) -> dict | None:
        files = sorted(self.scans.glob("*.json"))
        return json.loads(files[-1].read_text(encoding="utf-8")) if files else None

    # -- component test

    @property
    def testing(self) -> bool:
        return bool(self.test and self.test["running"])

    def start_test(self, key: str) -> None:
        """Start one component and return at once; status() tells how it goes."""
        component = components.COMPONENTS[key]
        with self._lock:
            if self.state != "connected":
                raise TransportError("not connected to the car")
            if self.testing:
                raise TransportError("a component test is running")
            if self.scanning or not self._jobs.empty():
                # it must move now or not at all, never some time later
                raise TransportError("the car is being read")
            self._stop_test.clear()
            self.test = {"key": key, "running": True, "error": ""}

        asked = time.monotonic()

        def show(step: dict[str, str]) -> None:
            with self._lock:
                self.test = {"key": key, "running": True, "error": "", "step": step}
                self._lock.notify_all()

        def run(dde: Dde) -> None:
            with self._saved_log(f"test-{key}"):  # also when the test does not even begin
                if time.monotonic() - asked > START_WITHIN:
                    raise TransportError("the car is being read")
                rpm = dde.read(["dzmNmit"]).get("dzmNmit")
                if rpm != 0 and not self.simulated:
                    raise TransportError("stop the engine before the test")
                try:
                    components.check_unit(dde.t, component)
                    components.run(dde.t, component, components.Hold(self._stop_test, self._stop), show)
                except (NoAnswer, Best2Error, SgbdError) as e:
                    raise TransportError(str(e)) from e
                finally:
                    dde.connect()

        def finished(future: Future) -> None:
            e = None if future.cancelled() else future.exception()
            with self._lock:
                self.test = {"key": key, "running": False, "error": str(e) if e else ""}
                self._lock.notify_all()

        future: Future = Future()
        future.add_done_callback(finished)
        self._jobs.put((run, future))

    def stop_test(self) -> None:
        self._stop_test.set()

    def set_result(self, key: str, works: bool) -> None:
        """Keep what the user saw; the whole record is saved after every answer."""
        now = datetime.now()
        component = components.COMPONENTS[key]
        with self._lock:
            self.results[key] = {"label": component.label, "works": works, "time": now.isoformat(timespec="seconds")}
            self._results_path = self._save(self.tests, {"results": self.results}, self._results_path)

    def saved_scans(self) -> dict[str, dict]:
        """Every saved scan by file name, the newest first."""
        scans = {}
        for f in sorted(self.scans.glob("*.json"), reverse=True):
            try:
                scans[f.stem] = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue  # one damaged file must not hide the others
        return scans

    def _tests_of_day(self, day: str) -> dict | None:
        """The newest component test record with a result from that day (YYYY-MM-DD)."""
        for f in sorted(self.tests.glob("*.json"), reverse=True):
            try:
                record = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if any(r["time"].startswith(day) for r in record.get("results", {}).values()):
                return record
        return None

    def save_report(self, lang: str = "cs", against: str | None = None) -> str:
        """Report of the newest saved scan, saved to logs/reports/; returns the file name.

        The changes are shown against the scan named by against, or the one before
        the newest. Component test results are added when they are from the same day.
        """
        saved = self.saved_scans()
        if not saved:
            raise ValueError("no scan saved yet")
        names = list(saved)
        name = names[0]
        if against is not None and against not in saved:
            raise KeyError(against)
        before = against if against is not None else names[1] if len(names) > 1 else None
        scan = saved[name]
        page = report.build(scan, name, lang, saved[before] if before and before != name else None,
                            self._tests_of_day(scan["time"][:10]), self.simulated)
        self.reports.mkdir(parents=True, exist_ok=True)
        path = self.reports / f"{name}_{lang}.html"
        path.write_text(page, encoding="utf-8")
        return path.name

    def status(self) -> dict:
        with self._lock:
            rec = self._recorder
            return {
                "state": self.state, "error": self.error, "hardware": self.hardware,
                "scan": self.scanning, "simulated": self.simulated, "supported": self.supported, "rate": round(self.rate, 1),
                "selected": list(self._selected), "unsupported": list(self.unsupported),
                "cylinder_test": self.cylinder_test, "missed": self.missed,
                "test": self.test, "results": {k: r["works"] for k, r in self.results.items()},
                "recording": {"file": rec.path.name, "rows": rec.rows} if rec else None,
                "chassis": self.chassis,
            }

    def _log_head(self) -> list[str]:
        return [f"e39diag, {datetime.now():%Y-%m-%d %H:%M:%S}", platform.platform(),
                f"Python {platform.python_version()}", json.dumps(self.status(), ensure_ascii=False)]

    def comm_log(self) -> str:
        """What was said to the car, for finding out why something does not work."""
        return "\n".join([*self._log_head(), "", self.log.recent(), ""])

    def start_recording(self, lang: str = "en") -> None:
        with self._lock:
            if self._recorder is None:
                self._recorder = Recorder(self.recordings, list(self._selected), self.defs, lang)

    def stop_recording(self) -> str | None:
        with self._lock:
            rec, self._recorder = self._recorder, None
            if rec is None:
                return None
            rec.close()
            return rec.path.name

    def samples_since(self, seq: int) -> tuple[int, list[dict]]:
        with self._lock:
            return self._seq, [{"t": t, "v": v} for s, t, v in self._samples if s > seq]

    def wait(self, timeout: float) -> None:
        with self._lock:
            self._lock.wait(timeout)

    # -- car thread ---------------------------------------------------------

    def _set_state(self, state: str, error: str = "") -> None:
        with self._lock:
            self.state, self.error = state, error
            if state != "connected":
                self.rate = 0.0
                self._latest = {}
                self.cylinder_test = False
            self._lock.notify_all()

    def _run(self) -> None:
        while not self._stop.is_set():
            t = None
            try:
                t = self._open()
                dde = Dde(t, self.defs)
                self.hardware = dde.connect()
                self.supported = dde.supported
                self._set_state("connected")
                try:
                    self._poll(dde)
                finally:
                    if dde.cylinder_test:
                        dde.set_cylinder_test(False)
            except KwpTimeout as e:
                # without an echo the cable does not even reach the wire in the car
                self._set_state("connecting", str(e) if t.echo_seen else "no echo from the car")
            except (KwpError, Ds2Error, TransportError) as e:
                self._set_state("connecting", str(e))
            except OSError as e:
                self.log.note(f"cable error: {e}")
                self._set_state("connecting", "the cable was disconnected")
            except Exception as e:  # a bug must show up in the app, not kill the thread silently
                self._set_state("connecting", f"{type(e).__name__}: {e}")
            finally:
                self._fail_jobs()
                if t:
                    try:
                        t.close()
                    except OSError:
                        pass  # cable already unplugged
            self._stop.wait(RETRY_SECONDS)

    def _fail_jobs(self) -> None:
        while True:
            try:
                _, future = self._jobs.get_nowait()
            except queue.Empty:
                return
            if future.set_running_or_notify_cancel():
                future.set_exception(TransportError("connection to the car was lost"))

    def _run_jobs(self, dde: Dde) -> None:
        while True:
            try:
                fn, future = self._jobs.get_nowait()
            except queue.Empty:
                return
            if future.set_running_or_notify_cancel():
                try:
                    future.set_result(fn(dde))
                except Exception as e:  # handed to the caller
                    future.set_exception(e)

    def _read_chassis(self, reader: chassis.ChassisReader, names: list[str], turn: int) -> dict:
        """One status job of the chassis units per cycle; the jobs take turns."""
        keys = [k for k in dict.fromkeys(chassis.CHANNELS[n].job for n in names)
                if chassis.JOBS[k].addr not in reader.errors]
        values: dict[str, float | None] = {}
        if keys:
            # The steering angle is the value that changes fastest, so it is read twice as often.
            order = [k for k in keys for _ in range(2 if k == "dsc_analog" else 1)]
            values = reader.read(order[turn % len(order)])
        with self._lock:
            self.chassis = {"variants": {f"{a:02X}": v for a, v in reader.variants.items()},
                            "errors": {f"{a:02X}": e for a, e in (reader.failing | reader.errors).items()}}
        return values

    def _poll(self, dde: Dde) -> None:
        failures = 0
        turn = 0
        last = time.monotonic()
        reader = chassis.ChassisReader(dde.t)
        retried = time.monotonic()
        self.chassis = {"variants": {}, "errors": {}}
        while not self._stop.is_set():
            self._run_jobs(dde)
            if not dde.supported:  # no live values, but the other units can still be read
                self._stop.wait(0.5)
                dde.connect()
                continue
            with self._lock:
                names = list(self._selected)
                if self._recorder:  # columns of a running recording keep being read
                    names += [n for n in self._recorder.names if n not in names]
            wheel = [n for n in names if n in chassis.CHANNELS]
            names = [n for n in names if n not in dde.unsupported and n not in chassis.CHANNELS]
            if not dde.cylinder_test:  # without the test the DDE only reports zeros
                names = [n for n in names if n not in CYLINDERS]
            fast = [n for n in names if n in FAST]
            slow = [n for n in names if n not in FAST]
            chunks = [slow[i:i + MAX_PER_REQUEST] for i in range(0, len(slow), MAX_PER_REQUEST)]
            # Fast values every cycle; one group of the others on every second one.
            due = [fast] if fast else []
            if chunks and (turn % 2 == 0 or not fast):
                due.append(chunks[(turn // 2 if fast else turn) % len(chunks)])
            # A unit that did not answer gets another chance; another version of a unit does not.
            silent = [a for a in reader.errors if a not in reader.variants]
            if wheel and silent and time.monotonic() - retried > CHASSIS_RETRY:
                for a in silent:
                    del reader.errors[a]
                retried = time.monotonic()
            this_turn, turn = turn, turn + 1
            if not due and not wheel:
                self._stop.wait(0.2)
                dde.connect()  # still there?
                continue
            values: dict[str, float | None] = {}
            t = time.time()
            try:
                if due:
                    values = dde.read(due[0])
                    t = time.time()  # when the fast values were read
                    for group in due[1:]:
                        values.update(dde.read(group))
                failures = 0
            except KwpError:
                failures += 1
                if failures >= 3:
                    raise
                self._stop.wait(0.1)
                dde.t.flush_input()
                continue
            if wheel:
                values.update(self._read_chassis(reader, wheel, this_turn))
            now = time.monotonic()
            self._publish(t, values, 1 / max(now - last, 1e-3), dde)
            last = now
            if wheel:  # let the line rest; after the wheel speeds the engine still misses most requests, reason unknown
                self._stop.wait(STAR_PAUSE)

    def _publish(self, t: float, values: dict[str, float | None], rate: float, dde: Dde) -> None:
        with self._lock:
            self._seq += 1
            self._samples.append((self._seq, t, values))
            while self._samples and self._samples[0][1] < t - HISTORY_SECONDS:
                self._samples.popleft()
            self._latest.update(values)
            self.rate = rate if not self.rate else 0.9 * self.rate + 0.1 * rate
            self.unsupported = sorted(dde.unsupported)
            self.missed = dde.missed
            if self._recorder:
                self._recorder.write(t, self._latest)
            self._lock.notify_all()

"""Command line: e39diag app | live | faults | extract | ports | probe"""

from __future__ import annotations

import argparse
import platform
import sys
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path

from . import defs as defs_mod
from .log import CommLog
from .sgbd import SgbdError
from .probe import Attempt, describe_ident, run_probe

LOG_DIR = Path("logs")
RECORDINGS = LOG_DIR / "recordings"
DEFAULT_PRG = Path("C:/EDIABAS/Ecu/D40M57A1.prg")


def cmd_ports(args: argparse.Namespace) -> int:
    from .transport import list_ports

    ports = list_ports()
    if not ports:
        print("No serial ports found. Is the cable plugged in?")
        return 1
    for dev, desc, ftdi in ports:
        print(f"{'*' if ftdi else ' '} {dev:32} {desc}")
    print("\n* = looks like an FTDI cable (K+DCAN)")
    return 0


def _pick_port() -> str | None:
    from .transport import list_ports

    ftdi = [dev for dev, _, is_ftdi in list_ports() if is_ftdi]
    return ftdi[0] if len(ftdi) == 1 else None


def cmd_probe(args: argparse.Namespace) -> int:
    LOG_DIR.mkdir(exist_ok=True)
    log_path = LOG_DIR / f"probe-{datetime.now():%Y%m%d-%H%M%S-%f}.log"
    log = CommLog(log_path, echo_to=sys.stdout if args.verbose else None)
    log.note(f"e39diag probe on {platform.platform()} python {platform.python_version()}")

    if args.sim:
        from .sim import SimDde, SimTransport
        t = SimTransport(SimDde(args.sim), log=log)
        print(f"Using the simulator ({args.sim}); no car involved.")
    else:
        port = args.port or _pick_port()
        if not port:
            print("Could not pick the cable automatically. Run 'e39diag ports' and pass --port.")
            return 2
        from .transport import SerialTransport
        print(f"Port: {port}")
        try:
            t = SerialTransport(port, log=log)
        except Exception as e:  # serial.SerialException and OS errors
            print(f"Cannot open {port}: {e}")
            return 2

    def report(a: Attempt) -> None:
        mark = "OK  " if a.ok else "fail"
        echo = {True: "echo", False: "no echo", None: "-"}[a.echo]
        print(f"[{mark}] DTR={int(a.dtr)} RTS={int(a.rts)}  {a.strategy:42} ({echo}) {a.error}")

    print("Ignition must be ON (key position 2). Trying...\n")
    try:
        result = run_probe(t, stop_on_success=not args.all, report=report)
    finally:
        t.close()
        log.close()

    ok = result.success
    print()
    if ok:
        print(f"The DDE answered using: {ok.strategy}, DTR={int(ok.dtr)} RTS={int(ok.rts)}")
        print(describe_ident(ok.reply))
    else:
        print("No answer from the DDE. See README (Troubleshooting) and send me the log.")
    print(f"\nLog: {log_path.resolve()}")
    return 0 if ok else 1


def _make_session(args: argparse.Namespace):
    from .session import Session

    defs = defs_mod.load()
    log = CommLog()
    if args.log:
        LOG_DIR.mkdir(exist_ok=True)
        log = CommLog(LOG_DIR / f"comm-{datetime.now():%Y%m%d-%H%M%S}.log")

    def open_transport():
        if args.sim:
            from .sim import SimDde, SimTransport
            return SimTransport(SimDde(defs=defs), log=log, delay=0.18, modules=True)
        from .transport import SerialTransport, TransportError
        port = args.port or _pick_port()
        if not port:
            raise TransportError("cable not found")
        return SerialTransport(port, log=log)

    # invented data must never end up next to recordings of the real car
    folder = RECORDINGS / "simulator" if args.sim else RECORDINGS
    return Session(defs, open_transport, folder, simulated=args.sim, log=log)


def _wait_connected(session, seconds: float = 8) -> bool:
    end = time.monotonic() + seconds
    while session.state != "connected" and time.monotonic() < end:
        session.wait(0.2)
    if session.state != "connected":
        print(f"No connection to the DDE: {session.error}")
    return session.state == "connected"


def cmd_extract(args: argparse.Namespace) -> int:
    from . import modules
    from .sgbd import extract

    out = defs_mod.PRIVATE_DIR / "dde.json"
    try:
        d = extract(args.sgbd, out)
    except (OSError, SgbdError) as e:
        print(f"Cannot read {args.sgbd}: {e}")
        return 1
    print(f"{len(d['measurements'])} values and {len(d['faults'])} faults written to {out}")
    n = modules.copy_files(args.sgbd.parent)
    print(f"{n} files for the other control units copied to {modules.SGBD_DIR}")
    return 0


def cmd_live(args: argparse.Namespace) -> int:
    from .session import DEFAULT_CHANNELS

    session = _make_session(args)
    unknown = [n for n in args.names if n not in session.defs.measurements]
    if unknown:
        print(f"Unknown value: {', '.join(unknown)}")
        return 2
    names = session.select(args.names or DEFAULT_CHANNELS)
    session.start()
    try:
        if not _wait_connected(session):
            return 1
        if args.csv:
            session.start_recording(args.lang)
        print("\x1b[2J", end="")
        latest, seq = {}, 0
        while True:
            session.wait(1)
            seq, samples = session.samples_since(seq)
            for s in samples:
                latest.update(s["v"])
            head = session.error or f"{session.rate:.1f} readings/s"
            lines = [f"{session.state}  {head}  (Ctrl+C to stop)", ""]
            for n in names:
                m, v = session.defs.measurements[n], latest.get(n)
                shown = "-" if v is None else f"{v:.2f}"
                lines.append(f"{m.label[args.lang]:45} {shown:>10} {m.unit[args.lang]}")
            print("\x1b[H" + "\n".join(line + "\x1b[K" for line in lines), flush=True)
    except KeyboardInterrupt:
        return 0
    finally:
        file = session.stop_recording()
        session.stop()
        if file:
            print(f"Recorded: {session.recordings / file}")


def _print_scan(result: dict, lang: str) -> None:
    for m in result["modules"]:
        name = m["name"].get(lang, m["name"]["en"])
        if m["state"] == "silent":
            print(f"[ -- ] {name}: no reply, probably not fitted")
        elif m["state"] == "failed":
            print(f"[ ?? ] {name} {m['variant']}: {m['error']}")
        else:
            print(f"[{len(m['faults']):3} ] {name} {m['variant']}")
        for f in m["faults"]:
            now = {True: "present now", False: "stored, not present now", None: ""}[f["present"]]
            print(f"         {f['code']}  {f['label'][lang]}  {now}".rstrip())
            for n in f["notes"]:
                print(f"               {n[lang]}")


def cmd_faults(args: argparse.Namespace) -> int:
    session = _make_session(args)
    session.start()
    try:
        if not _wait_connected(session):
            return 1
        if args.all:
            _print_scan(session.scan(), args.lang)
            return 0
        found = session.faults()
        print(f"{len(found)} fault(s) stored in the DDE")
        for f in found:
            d = f.describe(session.defs)
            print(f"\n{d['code']}  {d['label'][args.lang]}")
            for c in d["causes"]:
                print(f"      {c[args.lang]}")
            if args.detail:
                try:
                    raw = session.call(lambda dde, code=f.code: dde.read_fault_detail(code))
                    print(f"      detail (raw): {raw.hex(' ')}")
                except Exception as e:  # unverified request; the fault list still stands
                    print(f"      detail: {e}")
        return 0
    finally:
        session.stop()


def cmd_app(args: argparse.Namespace) -> int:
    import uvicorn

    from .awake import keep_awake
    from .web import create_app

    url = f"http://127.0.0.1:{args.http_port}"
    app = create_app(_make_session(args))
    print(f"e39diag is running at {url}  (Ctrl+C to stop)")
    if not args.no_browser:
        threading.Timer(1.0, webbrowser.open, [url]).start()
    with keep_awake():
        uvicorn.run(app, host="127.0.0.1", port=args.http_port, log_level="warning",
                    timeout_graceful_shutdown=2)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="e39diag", description="BMW E39 530d diagnostics")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("ports", help="list serial ports")
    sp.set_defaults(func=cmd_ports)

    sp = sub.add_parser("probe", help="find out how to talk to the engine ECU")
    sp.add_argument("--port", help="serial device, e.g. /dev/cu.usbserial-A50285BI or COM3")
    sp.add_argument("--sim", nargs="?", const="kwp2000star", choices=["kwp2000star", "kwp2000"],
                    help="use the simulator instead of the car")
    sp.add_argument("--all", action="store_true", help="try every method, not just until one works")
    sp.add_argument("-v", "--verbose", action="store_true", help="print every byte")
    sp.set_defaults(func=cmd_probe)

    car = argparse.ArgumentParser(add_help=False)
    car.add_argument("--port", help="serial device; found automatically when left out")
    car.add_argument("--sim", action="store_true", help="use the simulator instead of the car")
    car.add_argument("--log", action="store_true", help="write every byte to logs/comm-*.log")
    lang = argparse.ArgumentParser(add_help=False)
    lang.add_argument("--lang", choices=defs_mod.LANGS, default="en")

    sp = sub.add_parser("app", parents=[car], help="open the web app")
    sp.add_argument("--http-port", type=int, default=8039)
    sp.add_argument("--no-browser", action="store_true")
    sp.set_defaults(func=cmd_app)

    sp = sub.add_parser("live", parents=[car, lang], help="live values in the terminal")
    sp.add_argument("names", nargs="*", help="SGBD names, e.g. dzmNmit anmWTF")
    sp.add_argument("--csv", action="store_true", help="also record to logs/recordings")
    sp.set_defaults(func=cmd_live)

    sp = sub.add_parser("faults", parents=[car, lang], help="read stored faults")
    sp.add_argument("--all", action="store_true", help="read every control unit, not just the engine")
    sp.add_argument("--detail", action="store_true", help="also show raw details of each fault")
    sp.set_defaults(func=cmd_faults)

    sp = sub.add_parser("extract", help="read values and fault texts from the BMW SGBD file")
    sp.add_argument("--sgbd", type=Path, default=DEFAULT_PRG)
    sp.set_defaults(func=cmd_extract)

    args = p.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        return args.func(args)
    except (defs_mod.DefsMissing, SgbdError) as e:
        print(e)
        return 2


if __name__ == "__main__":
    sys.exit(main())

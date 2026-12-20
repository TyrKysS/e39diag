"""Iteration 0: find out how to talk to the DDE through this cable on this computer.

Tries the plausible line settings and protocols one by one and reports the
first that gets an identification reply. Every byte is written to a log so a
failed run can still be analysed.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from . import ds2, kwp
from .transport import PARITY_EVEN, PARITY_NONE, Transport


@dataclass
class Strategy:
    name: str
    baud: int
    parity: str
    run: Callable[[Transport], bytes]
    note: str = ""


def _kwp_star(t: Transport) -> bytes:
    return kwp.KwpClient(t, star=True).read_ecu_identification()


def _kwp_fast(method: str) -> Callable[[Transport], bytes]:
    def run(t: Transport) -> bytes:
        t.fast_init(method)
        kwp.KwpClient(t).start_communication()
        return kwp.KwpClient(t).read_ecu_identification()
    return run


def _ds2(t: Transport) -> bytes:
    return ds2.Ds2Client(t, kwp.DDE).ident()


STRATEGIES = [
    Strategy("KWP2000* 9600 8E1, no init", 9600, PARITY_EVEN, _kwp_star,
             "start-up mode of SGBD D40M57A1 (DDE 4.0 M57 E39)"),
    Strategy("KWP2000 10400 8N1, fast init (break)", 10400, PARITY_NONE, _kwp_fast("break")),
    Strategy("KWP2000 10400 8N1, fast init (360 Bd)", 10400, PARITY_NONE, _kwp_fast("baud360")),
    Strategy("DS2 9600 8E1", 9600, PARITY_EVEN, _ds2),
]

LINE_STATES = [(False, False), (True, True)]


@dataclass
class Attempt:
    strategy: str
    dtr: bool
    rts: bool
    ok: bool
    reply: bytes = b""
    error: str = ""
    echo: bool | None = None


@dataclass
class ProbeResult:
    attempts: list[Attempt] = field(default_factory=list)

    @property
    def success(self) -> Attempt | None:
        return next((a for a in self.attempts if a.ok), None)


def run_probe(t: Transport, strategies: list[Strategy] = STRATEGIES,
              line_states: list[tuple[bool, bool]] = LINE_STATES,
              stop_on_success: bool = True, retries: int = 2,
              report: Callable[[Attempt], None] = lambda a: None) -> ProbeResult:
    result = ProbeResult()
    for dtr, rts in line_states:
        t.set_lines(dtr, rts)
        for s in strategies:
            t.configure(s.baud, s.parity)
            attempt = None
            for _ in range(retries):
                t.flush_input()
                try:
                    reply = s.run(t)
                    attempt = Attempt(s.name, dtr, rts, True, reply=reply, echo=t.echo_seen)
                    break
                except (kwp.KwpError, ds2.Ds2Error) as e:
                    attempt = Attempt(s.name, dtr, rts, False, error=str(e), echo=t.echo_seen)
                    _idle(t)
            result.attempts.append(attempt)
            report(attempt)
            if attempt.ok and stop_on_success:
                return result
            _idle(t)
    return result


def _idle(t: Transport) -> None:
    # Let the ECU drop any half-open session (KWP2000 P3max is 5 s, but most
    # ECUs recover sooner; a short pause keeps the probe quick).
    if t.__class__.__name__ != "SimTransport":
        time.sleep(0.3)


def describe_ident(reply: bytes) -> str:
    """Human-readable view of an identification reply (raw; decoding comes in iteration 1)."""
    text = "".join(chr(b) if 0x20 <= b < 0x7F else "." for b in reply)
    return f"hex:   {reply.hex(' ')}\nascii: {text}"

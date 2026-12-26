"""Runs the small programs ("jobs") inside BMW SGBD files.

Every module of the car stores and reports faults in its own format, and the only
description of that format is the program in its SGBD file. INPA runs it through
EDIABAS; this is a minimal interpreter for the same byte code, limited to the
instructions that identification and fault reading need. An instruction it does
not know stops the job with an error, it is never skipped.

Instruction: opcode, addressing modes (first operand in the high nibble), operands.
Registers:   32 bytes shared by B/A (8 bit), I (16 bit) and L (32 bit),
             16 byte-string registers S, 16 float registers F.
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Callable, Protocol

from .sgbd import HEADER, KEY, SgbdError, read_grid

BUFFER = 1024           # size of one string register
MAX_STEPS = 2_000_000   # a job that runs longer is stuck
ENCODING = "cp1252"

# The only jobs this program will ever run. None of them changes anything in the car.
READ_ONLY_JOBS = {"INITIALISIERUNG", "IDENTIFIKATION", "FS_LESEN",
                  # live values of the DSC and the steering angle sensor
                  "STATUS_IO_LESEN_ANALOG", "STATUS_IO_LESEN_GESCHW", "STATUS_IO_LESEN_DIGITAL", "STATUS_SG_ONLINE",
                  # live values of the climate control
                  "STATUS_ANALOGEINGAENGE", "STATUS_REGLERGROESSEN", "STATUS_IO", "STATUS_MOTOR_KLAPPENPOSITION"}

# EDIABAS error -> bit a job can mask to handle the error itself
NO_ANSWER, TABLE_ERROR, OTHER_ERROR = 19, 10, 0


class Best2Error(Exception):
    pass


class NoAnswer(Exception):
    """Raised by a Link when the module stays silent or the reply is damaged."""


class Link(Protocol):
    def set_parameters(self, values: list[int]) -> None: ...
    def transmit(self, request: bytes) -> bytes: ...


class Program:
    """One *.prg or *.grp file."""

    def __init__(self, path: Path):
        raw = path.read_bytes()
        if not raw.startswith(b"@EDIABAS OBJECT"):
            raise SgbdError(f"{path.name} is not an EDIABAS object file")
        self.name = path.stem.upper()
        self.code = raw[:HEADER] + bytes(b ^ KEY for b in raw[HEADER:])
        directory = struct.unpack_from("<I", raw, 0x88)[0]
        count = struct.unpack_from("<I", raw, directory)[0]
        self.jobs: dict[str, int] = {}
        for i in range(count):
            pos = directory + 4 + i * 0x44
            name = self.code[pos:pos + 0x40].split(b"\0")[0].decode("ascii", "replace")
            self.jobs[name] = struct.unpack_from("<I", self.code, pos + 0x40)[0]
        self.tables = read_grid(raw)


# -- operands ---------------------------------------------------------------

REG_S, REG_AB, REG_I, REG_L, IMM8, IMM16, IMM32, IMM_STR = range(1, 9)
IDX_IMM, IDX_REG, IDX_REG_IMM, IDX_IMM_LEN_IMM, IDX_IMM_LEN_REG, IDX_REG_LEN_IMM, IDX_REG_LEN_REG = range(9, 16)
VALUE_SIZE = {REG_AB: 1, REG_I: 2, REG_L: 4, IMM8: 1, IMM16: 2, IMM32: 4}


def _register(code: int) -> tuple[str, int]:
    """Register code -> (kind, position)."""
    for low, high, kind, first in (
            (0x00, 0x0F, "B", 0), (0x10, 0x17, "I", 0), (0x18, 0x1B, "L", 0), (0x1C, 0x23, "S", 0),
            (0x24, 0x2B, "F", 0), (0x2C, 0x33, "S", 8), (0x34, 0x3B, "F", 8),
            (0x80, 0x8F, "B", 16), (0x90, 0x97, "I", 8), (0x98, 0x9B, "L", 4)):
        if low <= code <= high:
            return kind, first + code - low
    raise Best2Error(f"unknown register 0x{code:02X}")


class Operand:
    __slots__ = ("mode", "a", "b", "c")

    def __init__(self, mode: int, a=None, b=None, c=None):
        self.mode, self.a, self.b, self.c = mode, a, b, c


def _signed(value: int, size: int) -> int:
    top = 1 << (size * 8 - 1)
    value &= (top << 1) - 1
    return value - (top << 1) if value & top else value


def _trunc_div(a: int, b: int) -> tuple[int, int]:
    q = abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)
    return q, a - q * b


def _cstring(data: bytes) -> str:
    return data.split(b"\0")[0].decode(ENCODING, "replace")


def parse_number(text: str) -> int:
    """Numbers as BMW tables write them: 0x1F, 0y101 or decimal; anything else is 0."""
    text = text.strip().lower()
    try:
        if text.startswith("0x"):
            return int(text[2:], 16)
        if text.startswith("0y"):
            return int(text[2:], 2)
        return int(text.replace(",", ".").split(".")[0])
    except ValueError:
        return 0


class Interpreter:
    def __init__(self, program: Program, link: Link):
        self.program, self.link = program, link
        self.initialised = False

    def run(self, job: str) -> list[dict[str, object]]:
        """Run a job and return its result sets."""
        if not self.initialised:
            self._execute("INITIALISIERUNG")
            self.initialised = True
        return self._execute(job)

    # -- machine ------------------------------------------------------------

    def _execute(self, job: str) -> list[dict[str, object]]:
        if job not in READ_ONLY_JOBS:
            raise Best2Error(f"job {job} is not allowed")
        if job not in self.program.jobs:
            raise Best2Error(f"{self.program.name} has no job {job}")
        self.code = self.program.code
        self.pc = self.program.jobs[job]
        self.regs = bytearray(32)
        self.strings = [bytearray(BUFFER) for _ in range(16)]
        self.lengths = [0] * 16
        self.floats = [0.0] * 16
        self.stack: list[int] = []
        self.carry = self.zero = self.sign = self.overflow = False
        self.trap_mask, self.trap_bit = 0, -1
        self.table: list[list[str]] | None = None
        self.row = -1
        self.sets: list[dict[str, object]] = []
        self.results: dict[str, object] = {}
        for _ in range(MAX_STEPS):
            start = self.pc
            op, modes = self.code[self.pc], self.code[self.pc + 1]
            self.pc += 2
            a, b = self._operand(modes >> 4), self._operand(modes & 15)
            if op == 0x1D:  # eoj
                if self.results:
                    self.sets.append(self.results)
                return self.sets
            handler = OPS.get(op)
            if handler is None:
                raise Best2Error(f"{self.program.name}.{job}: unknown instruction 0x{op:02X} at 0x{start:X}")
            handler(self, a, b)
        raise Best2Error(f"{self.program.name}.{job} does not finish")

    def _take(self, size: int) -> int:
        self.pc += size
        return int.from_bytes(self.code[self.pc - size:self.pc], "little")

    def _operand(self, mode: int) -> Operand:
        if mode == 0:
            return Operand(0)
        if mode <= REG_L:
            return Operand(mode, _register(self._take(1)))
        if mode in VALUE_SIZE:
            return Operand(mode, self._take(VALUE_SIZE[mode]))
        if mode == IMM_STR:
            size = self._take(2)
            self.pc += size
            return Operand(mode, bytes(self.code[self.pc - size:self.pc]))
        base = _register(self._take(1))
        if mode in (IDX_IMM, IDX_IMM_LEN_IMM, IDX_IMM_LEN_REG):
            index = self._take(2)
        else:
            index = _register(self._take(1))
        third = None
        if mode in (IDX_REG_IMM, IDX_IMM_LEN_IMM, IDX_REG_LEN_IMM):
            third = self._take(2)
        elif mode in (IDX_IMM_LEN_REG, IDX_REG_LEN_REG):
            third = _register(self._take(1))
        return Operand(mode, base, index, third)

    def error(self, bit: int, message: str) -> None:
        """Report an EDIABAS error: fatal unless the job masked it to handle it itself."""
        self.trap_bit = bit
        if not self.trap_mask >> bit & 1:
            raise NoAnswer(message) if bit == NO_ANSWER else Best2Error(message)

    # -- reading and writing operands ----------------------------------------

    def reg(self, r: tuple[str, int]) -> int:
        size = {"B": 1, "I": 2, "L": 4}[r[0]]
        return int.from_bytes(self.regs[r[1] * size:(r[1] + 1) * size], "little")

    def _index(self, o: Operand) -> int:
        index = o.b if isinstance(o.b, int) else self.reg(o.b)
        return index + o.c if o.mode == IDX_REG_IMM else index

    def data(self, o: Operand) -> bytes:
        """Operand as a byte string."""
        if o.mode == REG_S and o.a[0] == "S":
            n = o.a[1]
            return bytes(self.strings[n][:self.lengths[n]])
        if o.mode == IMM_STR:
            return o.a
        if o.mode >= IDX_IMM:
            # Reads go past the current length, into the rest of the buffer.
            whole, index = self.strings[o.a[1]], self._index(o)
            size = 1 if o.mode <= IDX_REG_IMM else o.c if isinstance(o.c, int) else self.reg(o.c)
            if index + size > BUFFER:  # a damaged reply; garbage must not turn into faults
                self.error(OTHER_ERROR, "reply is too short")
                return b""
            return bytes(whole[index:] if o.mode <= IDX_REG_IMM else whole[index:index + size])
        raise Best2Error("string operand expected")

    def text(self, o: Operand) -> str:
        return _cstring(self.data(o))

    def value(self, o: Operand, size: int = 4) -> int:
        """Operand as an unsigned number; size is used for byte-string operands."""
        if o.mode in (REG_AB, REG_I, REG_L):
            return self.reg(o.a)
        if o.mode in (IMM8, IMM16, IMM32):
            return o.a
        return int.from_bytes(self.data(o)[:size], "little")

    def size(self, o: Operand) -> int:
        """Width of the target operand: an indexed string is written byte by byte."""
        return VALUE_SIZE.get(o.mode, 1)

    def set_data(self, n: int, data: bytes) -> None:
        if len(data) > BUFFER:
            return self.error(OTHER_ERROR, "string too long")
        self.strings[n][:len(data)] = data
        self.lengths[n] = len(data)

    def store(self, o: Operand, v: int | bytes) -> None:
        if o.mode in (REG_AB, REG_I, REG_L):
            size, n = VALUE_SIZE[o.mode], o.a[1]
            self.regs[n * size:(n + 1) * size] = (v & (1 << 8 * size) - 1).to_bytes(size, "little")
        elif o.mode == REG_S and o.a[0] == "S" and isinstance(v, bytes):
            self.set_data(o.a[1], v)
        elif IDX_IMM <= o.mode <= IDX_REG_IMM:
            data = bytes([v & 0xFF]) if isinstance(v, int) else v
            n, index = o.a[1], self._index(o)
            old = bytes(self.strings[n][:self.lengths[n]]).ljust(index + len(data), b"\0")
            self.set_data(n, old[:index] + data + old[index + len(data):])
        else:
            raise Best2Error("operand cannot be written")

    def store_text(self, o: Operand, text: str) -> None:
        data = text.encode(ENCODING, "replace")
        self.store(o, data + b"\0" if data else b"")

    def flags(self, v: int, size: int) -> None:
        self.zero = v & (1 << 8 * size) - 1 == 0
        self.sign = bool(v >> (8 * size - 1) & 1)

    def result(self, name: Operand, v: object) -> None:
        self.results[self.text(name).upper()] = v


# -- instructions -------------------------------------------------------------

OPS: dict[int, Callable[[Interpreter, Operand, Operand], None]] = {}


def op(*codes: int):
    def register(fn):
        for c in codes:
            OPS[c] = fn
        return fn
    return register


@op(0x00)
def _move(m, a, b):
    m.carry = m.overflow = False
    if b.mode == REG_S or b.mode >= IMM_STR:
        if a.mode == REG_S and a.a[0] == "F":  # float registers share this addressing mode
            m.floats[a.a[1]] = m.floats[b.a[1]]
            m.zero = m.sign = False
            return
        if a.mode == REG_S:
            # A longer old value keeps its tail; jobs clear the register first.
            data, old = m.data(b), m.data(a)
            m.store(a, data + old[len(data):])
            m.zero = m.sign = False
            return
        if a.mode >= IDX_IMM:
            m.store(a, m.data(b))
            m.zero = m.sign = False
            return
    size = m.size(a)
    v = m.value(b, size)
    m.store(a, v)
    m.flags(v, size)


@op(0x01)
def _clear(m, a, b):
    if a.a[0] == "F":
        m.floats[a.a[1]] = 0.0
    elif a.mode == REG_S:
        m.strings[a.a[1]][:] = bytes(BUFFER)
        m.lengths[a.a[1]] = 0
    else:
        m.store(a, 0)
    m.carry = m.sign = m.overflow = False
    m.zero = True


def _add(m, a, b, subtract: bool, keep: bool, carry: int = 0):
    size = m.size(a)
    x, y = m.value(a, size), m.value(b, size) + carry
    r = x - y if subtract else x + y
    if keep:
        m.store(a, r)
    m.flags(r, size)
    top = 8 * size - 1
    other = -y if subtract else y
    m.overflow = (x >> top & 1) == (other >> top & 1) != (r >> top & 1)
    m.carry = bool(r >> 8 * size & 1)


op(0x02)(lambda m, a, b: _add(m, a, b, True, False))                       # comp
op(0x03)(lambda m, a, b: _add(m, a, b, True, True))                        # subb
op(0x04)(lambda m, a, b: _add(m, a, b, False, True))                       # adds
op(0x49)(lambda m, a, b: _add(m, a, b, False, True, int(m.carry)))         # addc
op(0x4A)(lambda m, a, b: _add(m, a, b, True, True, int(m.carry)))          # subc


@op(0x05)
def _mult(m, a, b):
    size = m.size(a)
    r = _signed(m.value(a, size), size) * _signed(m.value(b, size), size)
    m.store(a, r)
    m.overflow = False
    m.flags(r, size)
    if b.mode in (REG_AB, REG_I, REG_L):
        m.store(b, r >> 8 * size)


@op(0x06)
def _divs(m, a, b):
    size = m.size(a)
    x, y = _signed(m.value(a, size), 4), _signed(m.value(b, size), 4)
    if y == 0:
        return m.error(OTHER_ERROR, "division by zero")
    q, rest = _trunc_div(x, y)
    m.store(a, q)
    m.overflow = False
    m.flags(q, size)
    if b.mode in (REG_AB, REG_I, REG_L):
        m.store(b, rest)


def _logic(fn):
    def run(m, a, b):
        size = m.size(a)
        r = fn(m.value(a, size), m.value(b, size))
        m.store(a, r)
        m.overflow = False
        m.flags(r, size)
    return run


op(0x07)(_logic(lambda x, y: x & y))
op(0x08)(_logic(lambda x, y: x | y))
op(0x09)(_logic(lambda x, y: x ^ y))


def _shift(left: bool, arithmetic: bool):
    def run(m, a, b):
        size = m.size(a)
        bits = 8 * size
        v, n = m.value(a, size), m.value(b, size)
        wide = _signed(v, size) if arithmetic else v
        if n == 0:
            m.carry = False
        elif left:
            m.carry = n <= bits and bool(v >> (bits - n) & 1)
            v = v << n if n < bits else 0
        else:
            m.carry = bool(wide >> min(n - 1, 63) & 1)
            v = wide >> min(n, 63)
        m.store(a, v)
        m.overflow = False
        m.flags(v, size)
    return run


op(0x18)(_shift(False, True))    # asr
op(0x1A)(_shift(False, False))   # lsr
op(0x19, 0x1B)(_shift(True, False))  # lsl, asl


def _jump(condition):
    def run(m, a, b):
        if condition(m):
            m.pc += _signed(a.a, 4)
    return run


for _code, _condition in {
    0x0B: lambda m: True,
    0x0E: lambda m: m.carry, 0x0F: lambda m: not m.carry,
    0x10: lambda m: m.zero, 0x11: lambda m: not m.zero,
    0x12: lambda m: m.overflow, 0x13: lambda m: not m.overflow,
    0x14: lambda m: m.sign, 0x15: lambda m: not m.sign,
    0x5A: lambda m: not m.zero and m.sign == m.overflow,
    0x5B: lambda m: m.zero or m.sign == m.overflow,
    0x5C: lambda m: not m.zero and m.sign != m.overflow,
    0x5D: lambda m: m.zero or m.sign != m.overflow,
    0x5E: lambda m: not m.carry and not m.zero,
    0x5F: lambda m: m.carry or m.zero,
}.items():
    op(_code)(_jump(_condition))


@op(0x47)
def _jump_on_error(m, a, b):
    if b.mode == 0:
        hit = m.trap_bit >= 0
    else:
        bit = m.value(b, 1)
        hit = bit > 0 and (m.trap_bit == bit or (m.trap_bit == 0 and bit == 32))
    if hit:
        m.pc += _signed(a.a, 4)


# nop, xconnect, xhangup, xawlen, xstopf, xreset, xreps, wait, waitex: nothing to do here,
# the link takes care of lengths, pauses and repetition. etag marks an optional result;
# all results are always wanted.
@op(0x1C, 0x26, 0x27, 0x29, 0x2D, 0x31, 0x41, 0x42, 0x6B, 0xAE)
def _nothing(m, a, b):
    pass


@op(0x1E)
def _push(m, a, b):
    m.stack += m.value(a).to_bytes(m.size(a), "little")


def _from_stack(m, a, data):
    v = int.from_bytes(bytes(data), "little")
    m.store(a, v)
    m.flags(v, m.size(a))


@op(0x1F)
def _pop(m, a, b):
    size = m.size(a)
    if len(m.stack) < size:
        raise Best2Error("stack is empty")
    data = m.stack[-size:]
    del m.stack[-size:]
    _from_stack(m, a, data)
    m.overflow = False


@op(0x50)
def _atsp(m, a, b):
    size, pos = m.size(a), m.value(b)
    if not size <= pos <= len(m.stack):
        raise Best2Error("bad stack position")
    start = len(m.stack) - pos
    _from_stack(m, a, m.stack[start:start + size])


@op(0x20)
def _scmp(m, a, b):
    m.zero = m.data(a) == m.data(b)


@op(0x21)
def _scat(m, a, b):
    m.store(a, m.data(a) + m.data(b))


@op(0x22)
def _scut(m, a, b):
    data = m.data(a)
    m.store(a, data[:max(0, len(data) - m.value(b))])


@op(0x23)
def _slen(m, a, b):
    n = len(m.data(b))
    m.store(a, n)
    m.overflow = False
    m.flags(n, m.size(a))


@op(0x24)
def _spaste(m, a, b):
    n, index = a.a[1], m._index(a)
    data = bytes(m.strings[n][:m.lengths[n]])
    if index < len(data):
        m.set_data(n, data[:index] + m.data(b) + data[index:])


@op(0x25)
def _serase(m, a, b):
    n, index = a.a[1], m._index(a)
    data = bytes(m.strings[n][:m.lengths[n]])
    m.set_data(n, data[:index] + data[index + m.value(b):])


@op(0x53)
def _srevrs(m, a, b):
    m.store(a, m.data(a)[::-1])


@op(0x28)
def _xsetpar(m, a, b):
    data = m.data(a)
    width = {0x00: 2, 0x01: 4, 0xFF: 1}.get(data[1] if len(data) > 1 else 0xFF, 1)
    m.link.set_parameters([int.from_bytes(data[i:i + width], "little")
                           for i in range(0, len(data) - width + 1, width)])


@op(0x2A)
def _xsend(m, a, b):
    try:
        m.store(a, m.link.transmit(m.data(b)))
    except NoAnswer as e:
        m.error(NO_ANSWER, str(e))


@op(0x34, 0x35, 0x36, 0x81)  # ergb, ergw, ergd, ergc
def _unsigned_result(m, a, b):
    m.result(a, m.value(b))


@op(0x37)
def _ergi(m, a, b):
    m.result(a, _signed(m.value(b, 2), 2))


@op(0x82)
def _ergl(m, a, b):
    m.result(a, _signed(m.value(b, 4), 4))


@op(0x38)
def _ergr(m, a, b):
    m.result(a, m.floats[b.a[1]])


@op(0x39)
def _ergs(m, a, b):
    m.result(a, m.text(b))


@op(0x3F)
def _ergy(m, a, b):
    m.result(a, m.data(b))


@op(0x40)
def _enewset(m, a, b):
    if m.results:
        m.sets.append(m.results)
        m.results = {}


@op(0x43)
def _gettmr(m, a, b):
    m.store(a, m.trap_mask)
    m.flags(m.trap_mask, m.size(a))


@op(0x44)
def _settmr(m, a, b):
    m.trap_mask = m.value(a)


@op(0x46)
def _clrt(m, a, b):
    m.trap_bit = -1


@op(0x4D)
def _eerr(m, a, b):
    if m.trap_bit == NO_ANSWER:
        raise NoAnswer("no reply from module")
    if m.trap_bit >= 0:
        raise Best2Error(f"job reported error {m.trap_bit}")


@op(0x58)  # pars: jobs are always run without arguments
def _pars(m, a, b):
    m.store(a, b"")
    m.zero = True


@op(0x67)
def _a2fix(m, a, b):
    m.store(a, max(-0x80000000, min(0xFFFFFFFF, parse_number(m.text(b)))))
    m.zero = m.sign = m.overflow = False


@op(0x79)
def _fix2hex(m, a, b):
    size = m.size(b)
    m.store_text(a, f"0x{m.value(b, size):0{size * 2}X}")


@op(0x7A)
def _fix2dez(m, a, b):
    size = m.size(b)
    m.store_text(a, str(_signed(m.value(b, size), size)))


@op(0x68)
def _fix2flt(m, a, b):
    m.floats[a.a[1]] = float(_signed(m.value(b), m.size(b)))


def _float(fn):
    def run(m, a, b):
        try:
            m.floats[a.a[1]] = fn(m.floats[a.a[1]], m.floats[b.a[1]])
        except ZeroDivisionError:
            m.error(OTHER_ERROR, "division by zero")
    return run


op(0x3B)(_float(lambda x, y: x + y))
op(0x3C)(_float(lambda x, y: x - y))
op(0x3D)(_float(lambda x, y: x * y))
op(0x3E)(_float(lambda x, y: x / y))


@op(0x3A)
def _a2flt(m, a, b):
    try:
        m.floats[a.a[1]] = float(m.text(b).strip().replace(",", "."))
    except ValueError:
        m.floats[a.a[1]] = 0.0


@op(0x7B)
def _tabset(m, a, b):
    name = m.text(a).upper()
    table = m.program.tables.get(name)
    if table is None:
        return m.error(TABLE_ERROR, f"table {name} not found")
    if table is not m.table:
        m.table, m.row = table, -1


def _column(m, name: str) -> int:
    if m.table is not None:
        for i, head in enumerate(m.table[0]):
            if head.upper() == name.upper():
                return i
    m.error(TABLE_ERROR, f"table column {name} not found")
    return -1


def _seek(m, name: str, match) -> None:
    col = _column(m, name)
    if col < 0:
        return
    rows = m.table[1:]
    m.row = next((i for i, r in enumerate(rows) if match(r[col])), -1)
    m.zero = m.row < 0
    if m.row < 0:
        m.row = len(rows) - 1  # the last row is the "unknown" entry


@op(0x7C)
def _tabseek(m, a, b):
    wanted = m.text(b).upper()
    _seek(m, m.text(a), lambda cell: cell.upper() == wanted)


@op(0x9A)
def _tabseeku(m, a, b):
    wanted = m.value(b)
    _seek(m, m.text(a), lambda cell: parse_number(cell) == wanted)


@op(0x83)
def _tabline(m, a, b):
    rows, n = len(m.table) - 1, m.value(a)
    m.zero = n >= rows
    m.row = min(n, rows - 1)


@op(0x7D)
def _tabget(m, a, b):
    col = _column(m, m.text(b))
    if col >= 0:
        m.store_text(a, m.table[m.row + 1][col] if m.row >= 0 else "")


@op(0x7E)
def _strcat(m, a, b):
    m.store_text(a, m.text(a) + m.text(b))


@op(0x8F)
def _strcmp(m, a, b):
    m.zero = m.text(a) != m.text(b)  # zero means "different" here


@op(0x90)
def _strlen(m, a, b):
    n = len(m.text(b))
    m.store(a, n)
    m.overflow = False
    m.flags(n, m.size(a))


@op(0x91)
def _y2bcd(m, a, b):
    m.store_text(a, "".join(d if d < "A" else "*" for d in m.data(b).hex().upper()))


@op(0x92)
def _y2hex(m, a, b):
    m.store_text(a, m.data(b).hex().upper())


@op(0x8E)
def _hex2y(m, a, b):
    text = m.text(b)
    try:
        m.store(a, bytes.fromhex(text[:len(text) // 2 * 2]))
    except ValueError:
        m.store(a, b"")
    m.carry = False


@op(0x94)  # shmget: no shared memory, so every key is missing
def _shmget(m, a, b):
    m.store(a, b"")
    m.carry = True


@op(0x93)  # shmset
def _shmset(m, a, b):
    pass

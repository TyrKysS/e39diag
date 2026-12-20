import pytest

from e39diag import ds2, kwp


def test_kwp_build_ident_request():
    # 82 12 F1 1A 80 + checksum
    f = kwp.build_frame(kwp.DDE, kwp.TESTER, b"\x1a\x80")
    assert f.hex(" ") == "82 12 f1 1a 80 1f"


def test_kwp_roundtrip_short_and_long():
    for payload in (b"\x81", bytes(range(63)), bytes(range(200))):
        f = kwp.build_frame(0xF1, 0x12, payload)
        p = kwp.parse_frame(f)
        assert (p.target, p.source, p.data) == (0xF1, 0x12, payload)


def test_kwp_star_frame():
    f = kwp.build_star_frame(kwp.DDE, kwp.TESTER, b"\x1a\x80")
    assert f.hex(" ") == "b8 12 f1 02 1a 80 c3"
    # real reply from the car to the unsupported service 0x81
    p = kwp.parse_star_frame(bytes.fromhex("b8f112037f8111b7"))
    assert (p.target, p.source, p.data) == (0xF1, 0x12, b"\x7f\x81\x11")
    with pytest.raises(kwp.KwpFrameError):
        kwp.parse_star_frame(bytes.fromhex("b8f112037f8111b6"))


def test_kwp_bad_checksum():
    f = bytearray(kwp.build_frame(0x12, 0xF1, b"\x1a\x80"))
    f[-1] ^= 1
    with pytest.raises(kwp.KwpFrameError):
        kwp.parse_frame(bytes(f))


def test_ds2_frame():
    f = ds2.build_frame(0x12, b"\x00")
    assert f.hex(" ") == "12 04 00 16"
    assert ds2.parse_frame(f) == (0x12, b"\x00")

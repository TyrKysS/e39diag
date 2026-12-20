from e39diag import kwp
from e39diag.probe import run_probe
from e39diag.sim import FAKE_IDENT, SimDde, SimTransport


def test_probe_finds_kwp2000_star():
    r = run_probe(SimTransport(SimDde("kwp2000star")))
    assert r.success.strategy.startswith("KWP2000* 9600")
    assert r.success.reply == FAKE_IDENT


def test_probe_falls_back_to_fast_init():
    r = run_probe(SimTransport(SimDde("kwp2000")))
    assert "fast init" in r.success.strategy
    assert not r.attempts[0].ok


def test_probe_without_echo():
    r = run_probe(SimTransport(SimDde(), echo=False))
    assert r.success is not None
    assert r.success.echo is False


def test_response_pending_is_waited_for():
    t = SimTransport(SimDde(pending_once=True))
    assert kwp.KwpClient(t, star=True).read_ecu_identification() == FAKE_IDENT


def test_unsupported_service_is_negative_response():
    t = SimTransport(SimDde())
    try:
        kwp.KwpClient(t, star=True).request(b"\x21\x01")
    except kwp.KwpNegativeResponse as e:
        assert e.nrc == 0x11
    else:
        raise AssertionError("expected a negative response")

"""The development tool that compares the app's own decoding with BMW's programs."""

import copy
import sys
from pathlib import Path

import pytest

from e39diag import chassis

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import bmw  # noqa: E402
import compare_bmw as tool  # noqa: E402

BMW_FILES = pytest.mark.skipif(not bmw.SGBD_DIR.is_dir(), reason="BMW files are only on the owner's computers")

FAULT = {"code": "32", "label": {"en": "a", "cs": "b", "de": "Teil"}, "present": True, "count": 3, "raw": "32 01",
         "notes": [{"en": "c", "cs": "d", "de": "Art"}],
         "conditions": [[{"label": {"en": "e", "cs": "f", "de": "Weg"}, "value": 1.5, "unit": {"en": "km", "cs": "km"}}]]}


def changed(**values):
    return [copy.deepcopy(FAULT) | values]


def test_equal_faults_are_the_same():
    assert tool.compare_faults([FAULT], changed(), tool.TextMap()) == ""


@pytest.mark.parametrize("values, message", [
    ({"code": "33"}, "codes"), ({"present": None}, "present"), ({"count": 4}, "count"), ({"raw": "32 02"}, "raw"),
    ({"notes": []}, "notes"), ({"conditions": []}, "conditions"), ({"label": {"en": "a", "cs": " "}}, "no text"),
])
def test_every_kind_of_difference_is_found(values, message):
    assert message in tool.compare_faults([FAULT], changed(**values), tool.TextMap())


def test_a_missing_fault_is_found():
    assert "codes" in tool.compare_faults([FAULT], [], tool.TextMap())


def test_one_bmw_text_must_keep_one_own_text():
    texts = tool.TextMap()
    assert tool.compare_faults([FAULT], changed(), texts) == ""
    assert "once" in tool.compare_faults([FAULT], changed(notes=[{"en": "other", "cs": "d"}]), texts)


@BMW_FILES
def test_made_up_faults_are_read_by_bmws_programs():
    for unit in tool.UNITS:
        if unit.record:
            cases = [c for c in tool.fault_cases(unit) if " several:" in c.name][:5]
            assert len(cases) == 5
            for case in cases:
                found = [f["code"] for f in tool.bmw_faults(unit, case.answer)]
                left = iter(case.codes)
                assert found and all(code in left for code in found), case.name


@BMW_FILES
def test_wrong_own_decoding_is_reported(monkeypatch):
    monkeypatch.setattr(tool, "live_cases", lambda key: [bytes(6), bytes([10, 20, 30, 40, 50, 60])])
    assert tool.check_live("heat_flaps", tool.bmw_live).differences == 0
    off = tool.check_live("heat_flaps", lambda k, d: {n: v + 0.1 for n, v in tool.bmw_live(k, d).items()})
    assert off.differences == 2 and len(off.shown) == 2

    unit = tool.BY_VARIANT["KOMBI39C"]
    cases = [c for c in tool.fault_cases(unit) if " code:" in c.name][:8]
    monkeypatch.setattr(tool, "fault_cases", lambda u: cases)
    monkeypatch.setattr(tool, "car_cases", lambda: [])
    same = tool.check_faults("KOMBI39C", tool.bmw_faults)
    assert (same.differences, same.cases) == (0, 8) and same.faults > 0
    assert tool.check_faults("KOMBI39C", lambda u, a: []).differences > 0

    monkeypatch.setattr(tool, "ident_cases", lambda u: [bytes.fromhex(u.ident), bytes(14)])
    assert tool.check_variant("KOMBI39C", tool.bmw_variant).differences == 0
    assert tool.check_variant("KOMBI39C", lambda *a: "").differences == 1  # the unit of the car must be known


@BMW_FILES
def test_live_cases_cover_all_channels():
    names = {n for key in chassis.JOBS for n in tool.bmw_live(key, bytes(chassis.JOBS[key].data))}
    assert names == chassis.CHANNELS.keys()


@BMW_FILES
def test_own_decoding_agrees_on_a_sample(monkeypatch):
    """A few cases of every part; the tool itself goes through all of them."""
    faults, idents, live = tool.fault_cases, tool.ident_cases, tool.live_cases
    monkeypatch.setattr(tool, "fault_cases", lambda u: list(faults(u))[::40])
    monkeypatch.setattr(tool, "ident_cases", lambda u: list(idents(u))[::60])
    monkeypatch.setattr(tool, "live_cases", lambda key: list(live(key))[::60])
    results = [tool.check_values("", tool.own_values)]
    results += [tool.check_faults(u.variant, tool.own_faults) for u in tool.UNITS if u.record]
    results += [tool.check_variant(u.variant, tool.own_variant) for u in tool.UNITS if u.addr != 0x12]
    results += [tool.check_live(key, tool.decode.live) for key in chassis.JOBS]
    assert [r.shown for r in results if r.differences] == []

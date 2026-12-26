"""The app's own lists of values and faults."""

import pytest

from e39diag import decode, health
from e39diag.defs import load, read_values
from e39diag.session import DEFAULT_CHANNELS

VALUES = read_values()


def test_the_list_is_complete_and_unambiguous():
    assert len(VALUES) == 158
    assert len({m.addr for m in VALUES.values()}) == len(VALUES)
    for lang in ("en", "cs"):
        labels = [m.label[lang] for m in VALUES.values()]
        assert all(labels) and len(set(labels)) == len(labels)
    assert {*health.CHANNELS, *DEFAULT_CHANNELS} <= VALUES.keys()


@pytest.mark.parametrize("name, raw, value", [  # raw values the car has sent
    ("anmWTF", 0x0B16, 10.66), ("dzmzMk2", 0xFFFF, -0.01), ("dzmNmit", 0x7FFF, None), ("mrmKM_akt", 0xFFFF, None),
])
def test_values_seen_on_the_car(name, raw, value):
    assert VALUES[name].decode(raw) == (value if value is None else pytest.approx(value))


def test_every_fault_has_its_own_text_in_both_languages():
    defs = load()
    assert len(defs.faults) == 61 and sum(map(len, defs.unit_faults.values())) == 542
    for texts in ({f.code: f.label for f in defs.faults.values()}, *defs.unit_faults.values()):
        assert all(t["en"].strip() and t["cs"].strip() and t.keys() == {"en", "cs"} for t in texts.values())
    for f in defs.faults.values():
        assert len(f.causes) == 8 and len(f.conditions) in (0, 4) and set(f.conditions) <= decode.CONDITIONS.keys()
    assert defs.unit_faults.keys() | {"MFL2"} == decode.FAULTS.keys()


def test_recordings_made_before_the_rename_can_still_be_read(tmp_path):
    """The columns are found by their headings, so these must never change."""
    head = ("t [s];Otáčky motoru [ot/min];Tlak v railu [bar];Požadovaný tlak v railu [bar];Plnicí tlak [mbar];"
            "Požadovaný plnicí tlak [mbar];Podávací tlak paliva [bar];Plynový pedál [%];Rychlost vozu [km/h];"
            "Teplota chladicí kapaliny [°C];Venkovní teplota (z CAN) [°C];" +
            ";".join(f"Korekce vstřiku, válec {i} [mm³]" for i in range(1, 7)))
    path = tmp_path / "old.csv"
    path.write_text(head + "\n0,00" + ";1,5" * 16 + "\n", encoding="utf-8-sig")
    (_, values), = health.read_recording(path, load())
    assert values == dict.fromkeys(health.CHANNELS, 1.5)

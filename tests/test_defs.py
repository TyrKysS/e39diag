"""The app's own list of engine values. No BMW data needed."""

import pytest

from e39diag import health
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


def test_values_work_without_any_other_file(tmp_path):
    defs = load(tmp_path)
    assert defs.measurements == VALUES and defs.faults == {}


def test_recordings_made_before_the_rename_can_still_be_read(tmp_path):
    """The columns are found by their headings, so these must never change."""
    head = ("t [s];Otáčky motoru [ot/min];Tlak v railu [bar];Požadovaný tlak v railu [bar];Plnicí tlak [mbar];"
            "Požadovaný plnicí tlak [mbar];Podávací tlak paliva [bar];Plynový pedál [%];Rychlost vozu [km/h];"
            "Teplota chladicí kapaliny [°C];Venkovní teplota (z CAN) [°C];" +
            ";".join(f"Korekce vstřiku, válec {i} [mm³]" for i in range(1, 7)))
    path = tmp_path / "old.csv"
    path.write_text(head + "\n0,00" + ";1,5" * 16 + "\n", encoding="utf-8-sig")
    (_, values), = health.read_recording(path, load(tmp_path))
    assert values == dict.fromkeys(health.CHANNELS, 1.5)

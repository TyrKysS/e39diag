"""What the replies mean, on replies the car has sent and on made-up ones."""

import pytest

from e39diag import decode
from e39diag.defs import load

DEFS = load()


def answers(replies: dict[str, str]):
    return lambda data: bytes.fromhex(replies[data.hex(" ")])


def read(variant, replies):
    return decode.read_faults(variant, answers(replies), DEFS)


@pytest.mark.parametrize("addr, ident, extended, variant", [  # the units of the reference car
    (0x56, "06 75 89 71 55 10 16 3c 06 01 08 03 18", "02 65 95 00 02 02 84 22", "DSC57"),
    (0xA4, "86 91 97 89 03 12 09 00 36 02 24 37", "", "MRS4"),
    (0x80, "f6 91 49 14 19 07 36 12 37 02 10 18 05 42", "", "KOMBI39C"),
    (0xD0, "06 90 84 66 02 18 13 00 24 01 09 42", "", "LCM_III"),
    (0x44, "86 90 56 66 03 81 81 07 34 02 02 08", "", "EWS3"),
    (0x00, "86 92 21 52 21 05 22 e9 36 02 03 24", "", "ZKE3"),
    (0x5B, "86 91 66 41 60 03 50 10 36 02 21 63", "", "IHKA39_5"),
    (0x57, "06 76 02 32 04 01 30 60 33 02 02 04", "", "LWS5_1B"),
    (0x50, "00 00 00 00 01 00 03 78 00 00 02 10", "", "MFL2"),
    (0x56, "06 75 89 71 55 10 16 3c 06 01 08 03 18", "", ""),  # the DSC did not name its form
    (0x56, "06 75 89 71 55 10 16 3c 06 01 08 03 18", "02 65 95 00 02 99 99 99", ""),
    (0x80, "f6 91 49 14 19 07 11 12 37 02 10 18 05 42", "", ""),
    (0x60, "00 24 01 7f 2c 23 00 25 3f 03 2b 60 00", "", ""),
    (0x80, "f6 91", "", ""),
])
def test_versions(addr, ident, extended, variant):
    assert decode.variant(addr, bytes.fromhex(ident), bytes.fromhex(extended)) == variant


def test_the_glow_fault_of_the_car():
    (f,) = read("DDE40KW0", {
        "18 00 00 00": "58 01 35 05 80",
        "17 35 05": "57 02 35 05 28 04 7c 80 22 52 11 3c ff ff 80 22 4c 17 3c ff ff 80 22 52 19 3a ff ff"})
    assert (f["code"], f["present"], f["count"]) == ("3505", True, 4)
    assert [n["en"] for n in f["notes"]] == ["Comes and goes", "Glow plugs or their relay"]
    first = {c["label"]["en"]: (c["value"], c["unit"]["en"]) for c in f["conditions"][0]}
    assert first == {"Engine speed": (849.2, "rpm"), "Coolant": (15.0, "°C"), "Injected fuel": (8.7, "mm³"),
                     "Rail pressure": (361.4, "bar")}  # the mileage was not stored
    assert len(f["conditions"]) == 3


def test_the_causes_of_the_list_are_used_when_the_details_name_none():
    detail = "57 02 35 05 28 01 00" + " 00 22 52 11 3c 00 10" * 3
    (f,) = read("DDE40KW0", {"18 00 00 00": "58 01 35 05 80", "17 35 05": detail})
    assert [n["en"] for n in f["notes"]] == ["Glow plugs or their relay"]
    assert [c["value"] for c in f["conditions"][0]][-1] == 160 and len(f["conditions"]) == 1


def test_an_answer_for_another_fault_is_refused():
    with pytest.raises(ValueError, match="another fault"):
        read("DDE40KW0", {"18 00 00 00": "58 01 35 05 80", "17 35 05": "57 02 04 04" + " 00" * 24})


def test_a_code_that_is_not_known_is_shown_without_a_guess():
    (f,) = read("KOMBI39C", {"04 01": "01 02 40 03"})
    assert (f["code"], f["label"]["en"], f["present"], f["count"]) == ("02", "Unknown fault", True, 3)


def test_airbag_and_climate_faults_of_the_car():
    (seat,) = read("MRS4", {"00": "", "04 00": "01", "04 01": "01 70 a0 87 04 ad 20 08 4a f3"})
    assert (seat["code"], seat["label"]["en"], seat["count"], seat["present"]) == ("70", "Seat occupancy mat", 135, False)
    assert [n["en"] for n in seat["notes"]] == ["Seat mat, open circuit", "Comes and goes"]
    pages = {"04 01": "03 32 42 0d" + " 00" * 8 + " 10 03 7f" + " 00" * 8, "04 03": "03 1f 04 01" + " 00" * 8}
    assert [(f["code"], f["count"]) for f in read("IHKA39_5", pages)] == [("32", 13), ("10", 127), ("1F", 1)]


def test_light_faults_come_in_blocks_and_empty_places_are_left_out():
    empty = "00" + " 00" * 30
    faults = read("LCM_III", {"04 00": "01", "04 01": empty, "04 02": empty, "04 03": "02 79 21 7a 00", "04 04": "01 28 01"})
    assert [(f["code"], f["present"], f["count"]) for f in faults] == [("79", True, 1), ("28", False, 1)]


@pytest.mark.parametrize("variant, replies", [
    ("KOMBI39C", {"04 01": ""}), ("KOMBI39C", {"04 01": "02 ce 04 02"}), ("DSC57", {"00": "", "04 01": "01 21"}),
    ("DDE40KW0", {"18 00 00 00": "58 01 35 05 80", "17 35 05": "57 02 35 05"}),
])
def test_a_reply_that_ends_early_is_an_error(variant, replies):
    with pytest.raises(decode.TooShort):
        read(variant, replies)


def test_live_values_at_their_limits():
    left = decode.live("dsc_analog", bytes.fromhex("00 00 00 80") + bytes(9))
    assert left["dsc.angle"] == pytest.approx(-0.04375, abs=1e-4)
    assert decode.live("dsc_speed", bytes(2) + b"\x24\x00\x25\x00" + bytes(4))["dsc.wheel_rl"] == 0
    assert decode.live("dsc_speed", bytes(2) + b"\x24\x00\x25\x00" + bytes(4))["dsc.wheel_fr"] == 2.3125

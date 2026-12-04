import pytest

from voiceguard.normalize import (aadhaar_ok, luhn_ok, normalize, redact, sensitive_numbers,
                                  verhoeff_check_digit, verhoeff_ok)


@pytest.mark.parametrize("text,expected", [
    ("four one one one", "4111"),
    ("double four one", "441"),
    ("triple nine", "999"),
    ("four oh one", "401"),               # "oh" inside a run is zero
    ("oh no", "oh no"),                   # ...but not outside one
    ("no one called", "no one called"),   # single digit word stays prose
    ("one moment please", "one moment please"),
    ("4111-1111 1111,1111", "4111111111111111"),
    ("let me double check", "let me double check"),   # dangling repeat word
])
def test_normalize_spoken_digits(text, expected):
    assert normalize(text) == expected


def test_normalize_is_case_insensitive():
    assert normalize("FOUR ONE") == normalize("four one") == "41"


@pytest.mark.parametrize("num,ok", [
    ("4111111111111111", True), ("4532015112830366", True),
    ("4111111111111112", False), ("123", False), ("41111111111111111111", False),
])
def test_luhn(num, ok):
    assert luhn_ok(num) is ok


def test_verhoeff_known_vector_and_roundtrip():
    assert verhoeff_check_digit("236") == "3" and verhoeff_ok("2363")
    payload = "23456789012"
    full = payload + verhoeff_check_digit(payload)
    assert aadhaar_ok(full)
    bad = full[:-1] + str((int(full[-1]) + 1) % 10)
    assert not verhoeff_ok(bad)


def test_aadhaar_cannot_start_with_0_or_1():
    payload = "13456789012"
    assert not aadhaar_ok(payload + verhoeff_check_digit(payload))


def test_sensitive_numbers_spoken_card():
    spoken = "four five three two zero one five one one two eight three zero three double six"
    assert ("card", "4532015112830366") in sensitive_numbers(normalize(spoken))


def test_pan_detected():
    assert sensitive_numbers(normalize("pan is ABCPE1234F")) == [("pan", "abcpe1234f")]


def test_redact_masks_card_and_short_ids():
    r = redact("card 4532 0151 1283 0366 and otp 482913, PAN ABCPE1234F")
    assert "4532015112830366" not in r and "66" in r
    assert "482913" not in r and "abcpe1234f" not in r

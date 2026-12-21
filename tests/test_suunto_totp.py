"""x-totp generator: fixed reference values, format, 30 s windows and missing config.

Uses made-up constants: the real ones are config (`SUUNTO_TOTP_*`), not part of the repo.
"""

from __future__ import annotations

import pytest

from sources.suunto.totp import TOTP_PERIOD_MS, TotpConstants, generate_xtotp

EMAIL = "test@example.com"
CONSTANTS = TotpConstants(
    part1="AAECAwQFBgcICQoLDA0ODxAREhMUFRYX",
    part2="GBkaGxwdHh8gISIjJCUmJygpKissLS4v",
    xor_key="dummy-xor-key",
)

# Produced by the wrapper's TS `generateXtotp` (src/otp/index.ts, run with Node) after swapping in
# the made-up constants above; also matches an independent .NET PBKDF2 + HMAC-SHA1 computation.
REFERENCE = {1_700_000_000_000: "562411", 1_800_000_015_000: "108820"}


def test_matches_reference_values() -> None:
    for now_ms, expected in REFERENCE.items():
        assert generate_xtotp(EMAIL, CONSTANTS, now_ms) == expected


def test_is_six_digits_and_zero_padded() -> None:
    codes = [generate_xtotp(EMAIL, CONSTANTS, n * TOTP_PERIOD_MS) for n in range(200)]
    assert all(len(c) == 6 and c.isdigit() for c in codes)
    assert any(c.startswith("0") for c in codes)


def test_stable_within_a_30_second_window() -> None:
    start = 1_700_000_010_000 // TOTP_PERIOD_MS * TOTP_PERIOD_MS
    code = generate_xtotp(EMAIL, CONSTANTS, start)
    assert code == generate_xtotp(EMAIL, CONSTANTS, start + TOTP_PERIOD_MS - 1)
    assert code != generate_xtotp(EMAIL, CONSTANTS, start + TOTP_PERIOD_MS)


def test_depends_on_email() -> None:
    now = 1_700_000_000_000
    assert generate_xtotp("a@example.com", CONSTANTS, now) != generate_xtotp(EMAIL, CONSTANTS, now)


def test_missing_constants_raise_without_leaking_values() -> None:
    with pytest.raises(ValueError, match="not configured"):
        generate_xtotp(EMAIL, TotpConstants("", "", ""), 0)


def test_constants_are_not_in_repr() -> None:
    assert CONSTANTS.xor_key not in repr(CONSTANTS)

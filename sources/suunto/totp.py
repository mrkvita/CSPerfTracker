"""The `x-totp` header Suunto's app backend wants on every request (ported from the TS wrapper).

Port of `generateXtotp` from https://github.com/Marius-Ar/suunto-api-wrapper (`src/otp/index.ts`).
That file's constants (PART1, PART2, XOR_KEY) come from config (`SUUNTO_TOTP_*` in `.env`), not
from this repo. The per-user part is the email, used as the PBKDF2 salt.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import struct
import time
from dataclasses import dataclass, field

_PBKDF2_ITERATIONS = 100
_PBKDF2_KEY_LENGTH = 32
TOTP_PERIOD_MS = 30_000
_TOTP_DIGITS = 6


@dataclass(frozen=True)
class TotpConstants:
    """The wrapper's three constants; excluded from `repr` so they can't leak into logs."""

    part1: str = field(repr=False)
    part2: str = field(repr=False)
    xor_key: str = field(repr=False)

    def shared_secret(self) -> bytes:
        """base64(part1 + part2) XOR-ed with the repeating key."""
        if not (self.part1 and self.part2 and self.xor_key):
            raise ValueError("Suunto TOTP constants are not configured (SUUNTO_TOTP_* in .env)")
        raw = base64.b64decode(self.part1 + self.part2)
        key = self.xor_key.encode()
        return bytes(b ^ key[i % len(key)] for i, b in enumerate(raw))


def generate_xtotp(email: str, constants: TotpConstants, now_ms: int | None = None) -> str:
    """Six-digit code for `email` at `now_ms` (unix milliseconds; default: now)."""
    if now_ms is None:
        now_ms = time.time_ns() // 1_000_000
    key = hashlib.pbkdf2_hmac(
        "sha1", constants.shared_secret(), email.encode(), _PBKDF2_ITERATIONS, _PBKDF2_KEY_LENGTH
    )
    counter = struct.pack(">Q", now_ms // TOTP_PERIOD_MS)
    mac = hmac.new(key, counter, hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    binary = struct.unpack(">I", mac[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(binary % 10**_TOTP_DIGITS).zfill(_TOTP_DIGITS)

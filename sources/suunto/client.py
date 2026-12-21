"""The adaptee: a thin client for Suunto's private app backend (Sports Tracker).

Unofficial and for my own account only (see CLAUDE.md, "Suunto"): it can break at any time.
It only does HTTP: login, the `x-totp` header, a cached session key, timeout, outbound rate
limit, error handling. It returns Suunto's own JSON and knows nothing about our record shapes.

The password is only sent in the login request body. Neither it, the session key nor the TOTP
constants ever appear in an error message. The session key is cached in a local file (under the
gitignored `data/`) so a normal day needs one login at most; raw wellness responses can be dumped
next to it so development doesn't hit Suunto again.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from types import TracebackType
from typing import Any

import requests

from sources.suunto.totp import TotpConstants, generate_xtotp

LOGIN_URL = "https://api.sports-tracker.com/apiserver/v1/login2"
WELLNESS_URL = "https://247.sports-tracker.com"
API_URL = "https://api.sports-tracker.com/apiserver"
WORKOUTS_PAGE_SIZE = 100
MAX_WORKOUT_PAGES = 200  # a runaway loop guard: 20 000 workouts is far beyond any real account
USER_AGENT = "CSPerfTracker/0.1"  # generic on purpose: no personal details in outbound headers
REQUEST_TIMEOUT_S = 30
MIN_REQUEST_INTERVAL_S = 1.0  # outbound rate limit


_LOGIN_REJECTED = "Suunto rejected the login. Check SUUNTO_EMAIL and SUUNTO_PASSWORD."
# Deliberately vague: it can't tell a bad session from changed Suunto internals, and the message
# must not point at internals (the TOTP constants) either.
_REQUEST_REJECTED = (
    "Suunto rejected the request even after a fresh login. Try again later; if it keeps "
    "happening, Suunto may have changed its private interface."
)


class SuuntoError(RuntimeError):
    """A Suunto request failed. The message is safe to show in the UI (no secrets)."""


class SuuntoClient:
    def __init__(
        self,
        email: str,
        password: str,
        constants: TotpConstants,
        session: requests.Session | None = None,
        session_file: Path | None = None,
        raw_cache_dir: Path | None = None,
        sleep: Callable[[float], None] = time.sleep,
        now_ms: Callable[[], int] = lambda: time.time_ns() // 1_000_000,
    ) -> None:
        if not email or not password:
            raise SuuntoError("Set SUUNTO_EMAIL and SUUNTO_PASSWORD in .env first.")
        if not (constants.part1 and constants.part2 and constants.xor_key):
            raise SuuntoError("Set the SUUNTO_TOTP_* constants in .env first.")
        self._email = email
        self._password = password
        self._constants = constants
        self._owns_session = session is None  # an injected session stays the caller's to close
        self._session = session or requests.Session()
        self._session_file = session_file
        self._raw_cache_dir = raw_cache_dir
        self._sleep = sleep
        self._now_ms = now_ms
        self._last_request = 0.0
        self._session_key: str | None = self._load_session_key()

    def close(self) -> None:
        """Close the connections this client opened (a session passed in is left alone)."""
        if self._owns_session:
            self._session.close()

    def __enter__(self) -> SuuntoClient:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def get_sleep_export(self, since_ms: int = 0) -> list[Mapping[str, Any]]:
        """`/v1/sleep/export` entries since `since_ms` (0 = everything), oldest first as sent."""
        return self.get_wellness("sleep", since_ms)

    def get_activity_export(self, since_ms: int = 0) -> list[Mapping[str, Any]]:
        """`/v1/activity/export` entries (one per 10 minutes, with `stepCount`) since `since_ms`."""
        return self.get_wellness("activity", since_ms)

    def get_wellness(self, name: str, since_ms: int = 0) -> list[Mapping[str, Any]]:
        """`/v1/<name>/export` as a list of `{"timestamp": ..., "entryData": {...}}` lines."""
        text = self._get(f"{WELLNESS_URL}/v1/{name}/export", {"since": since_ms})
        self._dump_raw(name, text)
        return parse_ndjson(text)

    def get_workouts(self, since_ms: int = 0) -> list[Mapping[str, Any]]:
        """`/apiserver/v1/workouts` since `since_ms` (0 = everything), read page by page."""
        found: list[Mapping[str, Any]] = []
        for page in range(MAX_WORKOUT_PAGES):
            text = self._get(
                f"{API_URL}/v1/workouts",
                {
                    "limit": WORKOUTS_PAGE_SIZE,
                    "offset": page * WORKOUTS_PAGE_SIZE,
                    "since": since_ms,
                },
            )
            if page == 0:
                self._dump_raw("workouts", text, extension="json")
            batch = parse_workouts_page(text)
            found.extend(batch)
            if len(batch) < WORKOUTS_PAGE_SIZE:
                break
        return found

    # -- session -------------------------------------------------------------------------

    def _get(self, url: str, params: Mapping[str, int]) -> str:
        for attempt in range(2):
            key = self._session_key or self._login()
            response = self._send(
                "GET",
                url,
                headers={
                    "accept": "*/*",
                    "sttauthorization": key,
                    "x-totp": generate_xtotp(self._email, self._constants, self._now_ms()),
                },
                params=params,
            )
            if response.status_code in (401, 403):
                self._forget_session_key()  # expired or revoked: log in again, once
                if attempt == 0:
                    continue
                raise SuuntoError(_REQUEST_REJECTED)
            self._check(response)
            return response.text
        raise AssertionError("unreachable")  # pragma: no cover

    def _login(self) -> str:
        response = self._send(
            "POST",
            LOGIN_URL,
            headers={
                "x-totp": generate_xtotp(self._email, self._constants, self._now_ms()),
            },
            data={"l": self._email, "p": self._password, "version": "2"},
        )
        if response.status_code in (401, 403):
            raise SuuntoError(_LOGIN_REJECTED)
        self._check(response)
        try:
            body = response.json()
        except ValueError:
            raise SuuntoError("Suunto returned a login response that is not JSON.") from None
        key = body.get("sessionkey") if isinstance(body, Mapping) else None
        if not isinstance(key, str) or not key:
            raise SuuntoError("Suunto's login response has no session key.")
        self._session_key = key
        self._save_session_key(key)
        return key

    def _send(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        params: Mapping[str, int] | None = None,
        data: Mapping[str, str] | None = None,
    ) -> requests.Response:
        wait = MIN_REQUEST_INTERVAL_S - (time.monotonic() - self._last_request)
        if wait > 0:
            self._sleep(wait)
        self._last_request = time.monotonic()
        try:
            return self._session.request(
                method,
                url,
                headers={"user-agent": USER_AGENT, **headers},
                params=params,
                data=data,
                timeout=REQUEST_TIMEOUT_S,
            )
        except requests.RequestException:
            raise SuuntoError(
                "Could not reach Suunto. Check the connection and try again."
            ) from None

    @staticmethod
    def _check(response: requests.Response) -> None:
        if response.status_code == 429:
            raise SuuntoError("Suunto rate limit reached. Try again later.")
        if not response.ok:
            raise SuuntoError(f"Suunto returned HTTP {response.status_code}.")

    # -- local files ---------------------------------------------------------------------

    def _load_session_key(self) -> str | None:
        if self._session_file is None or not self._session_file.is_file():
            return None
        try:
            data = json.loads(self._session_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, Mapping) or data.get("email") != self._email:
            return None  # another account's key
        key = data.get("sessionkey")
        return key if isinstance(key, str) and key else None

    def _save_session_key(self, key: str) -> None:
        if self._session_file is None:
            return
        self._session_file.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"email": self._email, "sessionkey": key})
        # Created owner-only (best effort on Windows): it grants access to the account.
        fd = os.open(self._session_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)

    def _forget_session_key(self) -> None:
        self._session_key = None
        if self._session_file is not None:
            self._session_file.unlink(missing_ok=True)

    def _dump_raw(self, name: str, text: str, extension: str = "ndjson") -> None:
        if self._raw_cache_dir is None:
            return
        self._raw_cache_dir.mkdir(parents=True, exist_ok=True)
        (self._raw_cache_dir / f"{name}.{extension}").write_text(text, encoding="utf-8")


def parse_ndjson(text: str) -> list[Mapping[str, Any]]:
    """One JSON object per non-empty line; anything else is an error (responses are untrusted)."""
    entries: list[Mapping[str, Any]] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            raise SuuntoError("Suunto returned a line that is not JSON.") from None
        if not isinstance(entry, Mapping):
            raise SuuntoError("Suunto returned an unexpected line.")
        entries.append(entry)
    return entries


def parse_workouts_page(text: str) -> list[Mapping[str, Any]]:
    """The workouts of one page of `/v1/workouts`: JSON with the list under `payload`."""
    try:
        body = json.loads(text)
    except ValueError:
        raise SuuntoError("Suunto returned workouts that are not JSON.") from None
    payload = body.get("payload") if isinstance(body, Mapping) else None
    if not isinstance(payload, list):
        raise SuuntoError("Suunto returned workouts in an unexpected shape.")
    return [item for item in payload if isinstance(item, Mapping)]

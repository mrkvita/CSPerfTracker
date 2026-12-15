"""The adaptee: a thin client for the FACEIT Data API v4 (https://docs.faceit.com/api/data).

It only does HTTP: auth, timeout, outbound rate limit, error handling. It returns FACEIT's own
JSON and knows nothing about our record shapes (that's `mapper.py` and `source.py`).

The API key is only sent in the `Authorization` header and never appears in an error message.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from types import TracebackType
from typing import Any

import requests

BASE_URL = "https://open.faceit.com/data/v4"
GAME = "cs2"
MAX_OFFSET = 200  # FACEIT answers HTTP 400 for a larger offset
REQUEST_TIMEOUT_S = 15
MIN_REQUEST_INTERVAL_S = 0.25  # outbound rate limit


class FaceitError(RuntimeError):
    """A FACEIT request failed. The message is safe to show in the UI (no secrets)."""


class FaceitClient:
    def __init__(
        self,
        api_key: str,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not api_key:
            raise FaceitError("Set FACEIT_API_KEY in .env first.")
        self._owns_session = session is None  # an injected session stays the caller's to close
        self._session = session or requests.Session()
        self._session.headers.update({"Authorization": f"Bearer {api_key}"})
        self._sleep = sleep
        self._last_request = 0.0

    def close(self) -> None:
        """Close the connections this client opened (a session passed in is left alone)."""
        if self._owns_session:
            self._session.close()

    def __enter__(self) -> FaceitClient:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def get_player(self, nickname: str) -> Mapping[str, Any]:
        """Player profile: `player_id`, `games.cs2.faceit_elo`, ..."""
        return self._get_json(
            "/players",
            {"nickname": nickname, "game": GAME},
            not_found="FACEIT player not found. Check FACEIT_NICKNAME in .env.",
        )

    def get_match_stats(
        self, player_id: str, offset: int, limit: int, before_ms: int | None = None
    ) -> Mapping[str, Any]:
        """One page of the player's per-match stats, newest first (`items[].stats`).

        `before_ms` (Unix milliseconds) only returns matches that finished strictly before it.
        FACEIT rejects an `offset` above `MAX_OFFSET`, so older history is reached with this.
        """
        params: dict[str, str | int] = {"offset": offset, "limit": limit}
        if before_ms is not None:
            params["to"] = before_ms
        return self._get_json(
            f"/players/{player_id}/games/{GAME}/stats",
            params,
            not_found="FACEIT has no CS2 match stats for this player.",
        )

    def _get_json(
        self, path: str, params: Mapping[str, str | int], not_found: str
    ) -> Mapping[str, Any]:
        wait = MIN_REQUEST_INTERVAL_S - (time.monotonic() - self._last_request)
        if wait > 0:
            self._sleep(wait)
        self._last_request = time.monotonic()
        try:
            response = self._session.get(
                BASE_URL + path, params=dict(params), timeout=REQUEST_TIMEOUT_S
            )
        except requests.RequestException:
            raise FaceitError(
                "Could not reach FACEIT. Check the connection and try again."
            ) from None
        if response.status_code in (401, 403):
            raise FaceitError("FACEIT rejected the API key. Check FACEIT_API_KEY in .env.")
        if response.status_code == 404:
            raise FaceitError(not_found)
        if response.status_code == 429:
            raise FaceitError("FACEIT rate limit reached. Try again in a minute.")
        if not response.ok:
            raise FaceitError(f"FACEIT returned HTTP {response.status_code}{_reason(response)}.")
        try:
            data = response.json()
        except ValueError:
            raise FaceitError("FACEIT returned a response that is not JSON.") from None
        if not isinstance(data, Mapping):
            raise FaceitError("FACEIT returned an unexpected response.")
        return data


def _reason(response: requests.Response) -> str:
    """FACEIT's own explanation (`errors[0].message`) for an error response, e.g. ": Offset ...".

    It's a public API message that contains no secrets; shortened so it stays one readable line.
    """
    try:
        message = response.json()["errors"][0]["message"]
    except (ValueError, KeyError, IndexError, TypeError):
        return ""
    return f": {message[:200]}" if isinstance(message, str) and message else ""

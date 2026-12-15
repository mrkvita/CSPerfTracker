"""The adaptee: a thin client for the FACEIT Data API v4 (https://docs.faceit.com/api/data).

It only does HTTP: auth, timeout, outbound rate limit, error handling. It returns FACEIT's own
JSON and knows nothing about our record shapes (that's `mapper.py` and `source.py`).

The API key is only sent in the `Authorization` header and never appears in an error message.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from typing import Any

import requests

BASE_URL = "https://open.faceit.com/data/v4"
GAME = "cs2"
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
        self._session = session or requests.Session()
        self._session.headers.update({"Authorization": f"Bearer {api_key}"})
        self._sleep = sleep
        self._last_request = 0.0

    def get_player(self, nickname: str) -> Mapping[str, Any]:
        """Player profile: `player_id`, `games.cs2.faceit_elo`, ..."""
        return self._get_json("/players", {"nickname": nickname, "game": GAME})

    def get_match_stats(self, player_id: str, offset: int, limit: int) -> Mapping[str, Any]:
        """One page of the player's per-match stats, newest first (`items[].stats`)."""
        return self._get_json(
            f"/players/{player_id}/games/{GAME}/stats", {"offset": offset, "limit": limit}
        )

    def _get_json(self, path: str, params: Mapping[str, str | int]) -> Mapping[str, Any]:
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
            raise FaceitError("FACEIT player not found. Check FACEIT_NICKNAME in .env.")
        if response.status_code == 429:
            raise FaceitError("FACEIT rate limit reached. Try again in a minute.")
        if not response.ok:
            raise FaceitError(f"FACEIT returned HTTP {response.status_code}.")
        try:
            data = response.json()
        except ValueError:
            raise FaceitError("FACEIT returned a response that is not JSON.") from None
        if not isinstance(data, Mapping):
            raise FaceitError("FACEIT returned an unexpected response.")
        return data

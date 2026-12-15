"""The adapter: FACEIT behind our `MatchSource` interface.

`FaceitSource` drives the client (the adaptee), pages through the history and hands every item to
the mapper, so the rest of the app only ever sees `MatchRecord`s.
"""

from __future__ import annotations

import logging
from datetime import datetime

from core.models import MatchRecord
from sources.faceit.client import FaceitClient, FaceitError
from sources.faceit.mapper import PlayerProfile, parse_match, parse_player

PAGE_SIZE = 100  # the API's maximum
MAX_PAGES = 50  # cap on one refresh (5000 matches), so a bad response can't loop forever

_log = logging.getLogger(__name__)


class FaceitSource:
    """Implements `MatchSource` for one FACEIT player (plus `fetch_elo`)."""

    def __init__(self, client: FaceitClient, nickname: str) -> None:
        if not nickname:
            raise FaceitError("Set FACEIT_NICKNAME in .env first.")
        self._client = client
        self._nickname = nickname
        self._player: PlayerProfile | None = None

    def fetch_matches(self, since: datetime | None) -> list[MatchRecord]:
        """Matches finished at or after `since` (None = everything), oldest first.

        Includes the match finished exactly at `since`, so storing the result again is harmless
        (the repository upserts on match id).
        """
        player_id = self._profile().player_id
        matches: list[MatchRecord] = []
        skipped = 0
        for page in range(MAX_PAGES):
            data = self._client.get_match_stats(player_id, page * PAGE_SIZE, PAGE_SIZE)
            items = data.get("items")
            if not isinstance(items, list):
                raise FaceitError("FACEIT returned an unexpected response.")
            reached_known = False
            for item in items:
                match = parse_match(item) if isinstance(item, dict) else None
                if match is None:
                    skipped += 1
                elif since is not None and match.played_at < since:
                    reached_known = True  # newest first: everything after this is older
                    break
                else:
                    matches.append(match)
            if reached_known or len(items) < PAGE_SIZE:
                break
        if skipped:
            _log.warning("Skipped %d FACEIT matches with missing or invalid stats", skipped)
        matches.sort(key=lambda m: m.played_at)
        return matches

    def fetch_elo(self) -> int | None:
        """Current CS2 Elo, or None if the profile has no CS2 data."""
        return self._profile().elo

    def _profile(self) -> PlayerProfile:
        if self._player is None:
            profile = parse_player(self._client.get_player(self._nickname))
            if profile is None:
                raise FaceitError("FACEIT returned an unexpected player profile.")
            self._player = profile
        return self._player

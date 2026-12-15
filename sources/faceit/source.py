"""The adapter: FACEIT behind our `MatchSource` interface.

`FaceitSource` drives the client (the adaptee), pages through the history and hands every item to
the mapper, so the rest of the app only ever sees `MatchRecord`s.
"""

from __future__ import annotations

import logging
from datetime import datetime

from core.models import MatchRecord
from sources.faceit.client import MAX_OFFSET, FaceitClient, FaceitError
from sources.faceit.mapper import PlayerProfile, parse_match, parse_player

PAGE_SIZE = 100  # the API's maximum
MAX_REQUESTS = 50  # cap on one refresh (about 5000 matches), so a bad response can't loop forever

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

        FACEIT limits `offset` to `MAX_OFFSET`, so history is read in windows of a few pages;
        the next window starts before the oldest match of the previous one.

        Raises FaceitError if paging stops before the end of the history, never returns a partial
        list: the caller only asks for newer matches next time, so a gap would never be filled.
        """
        player_id = self._profile().player_id
        matches: dict[str, MatchRecord] = {}  # by match id: offset paging can repeat an item
        skipped = 0
        before_ms: int | None = None
        requests_made = 0
        done = False
        while not done and requests_made < MAX_REQUESTS:
            oldest_ms: int | None = None
            for offset in range(0, MAX_OFFSET + 1, PAGE_SIZE):
                data = self._client.get_match_stats(player_id, offset, PAGE_SIZE, before_ms)
                requests_made += 1
                items = data.get("items")
                if not isinstance(items, list):
                    raise FaceitError("FACEIT returned an unexpected response.")
                for item in items:
                    match = parse_match(item) if isinstance(item, dict) else None
                    if match is None:
                        skipped += 1
                    elif since is not None and match.played_at < since:
                        done = True  # newest first: everything after this is older
                        break
                    else:
                        matches[match.match_id] = match
                        oldest_ms = round(match.played_at.timestamp() * 1000)
                if done or len(items) < PAGE_SIZE:
                    done = True
                    break
            else:  # a full window: continue before its oldest match
                if oldest_ms is None:
                    raise FaceitError("FACEIT returned a full page of matches that can't be read.")
                if before_ms is not None and oldest_ms >= before_ms:
                    raise FaceitError("FACEIT paging made no progress. Try again later.")
                before_ms = oldest_ms
        if not done:
            # Returning what we have would make later refreshes (which only ask for matches newer
            # than the newest stored one) skip the older matches for good.
            raise FaceitError(
                f"FACEIT history is longer than {MAX_REQUESTS} requests allow. Nothing was saved."
            )
        if skipped:
            _log.warning("Skipped %d FACEIT matches with missing or invalid stats", skipped)
        return sorted(matches.values(), key=lambda m: m.played_at)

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

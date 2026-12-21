"""Translation of FACEIT API payloads into our record shapes (pure functions, no I/O).

FACEIT sends every stat as a string ("Kills": "20", "Match Finished At": "1767000000000").
All of it is untrusted: anything that doesn't validate gives None, never a half-filled record.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from core.config import LOCAL_TIMEZONE
from core.models import MatchRecord
from sources.faceit.client import GAME

_LOCAL_TZ = ZoneInfo(LOCAL_TIMEZONE)
_MAX_FUTURE = timedelta(days=1)
_PLAYER_ID = re.compile(r"[0-9a-fA-F-]{8,64}")


@dataclass(frozen=True)
class PlayerProfile:
    player_id: str
    elo: int | None  # current CS2 Elo; None if the profile has no CS2 data


def _to_int(value: object) -> int | None:
    try:
        number = float(str(value))
    except ValueError:
        return None
    return int(number) if math.isfinite(number) and number == int(number) else None


def _to_float(value: object) -> float | None:
    try:
        number = float(str(value))
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _to_local_time(epoch_ms: int) -> datetime | None:
    """Epoch milliseconds -> local time, or None if it isn't a plausible match time.

    A match can't finish more than a day in the future (clock skew), and an absurdly large
    number would make `fromtimestamp` raise instead of returning a date.
    """
    if not 0 < epoch_ms <= (datetime.now(UTC) + _MAX_FUTURE).timestamp() * 1000:
        return None
    try:
        return datetime.fromtimestamp(epoch_ms / 1000, UTC).astimezone(_LOCAL_TZ)
    except (ValueError, OverflowError, OSError):
        return None


def parse_player(data: Mapping[str, Any]) -> PlayerProfile | None:
    """A `/players` response -> id and Elo, or None if the id is missing or not a plain id."""
    player_id = data.get("player_id")
    if not isinstance(player_id, str) or not _PLAYER_ID.fullmatch(player_id):
        return None  # also keeps odd characters out of the URL path it is used in
    games = data.get("games")
    cs2 = games.get(GAME) if isinstance(games, Mapping) else None
    elo = _to_int(cs2.get("faceit_elo")) if isinstance(cs2, Mapping) else None
    return PlayerProfile(player_id, elo if elo is not None and elo >= 0 else None)


def parse_match(item: Mapping[str, Any]) -> MatchRecord | None:
    """One `items[]` entry of the stats endpoint -> MatchRecord, or None if invalid."""
    stats = item.get("stats")
    if not isinstance(stats, Mapping):
        return None
    match_id = stats.get("Match Id")
    map_name = stats.get("Map")
    finished_ms = _to_int(stats.get("Match Finished At"))
    played_at = None if finished_ms is None else _to_local_time(finished_ms)
    rounds = _to_int(stats.get("Rounds"))
    kills = _to_int(stats.get("Kills"))
    deaths = _to_int(stats.get("Deaths"))
    assists = _to_int(stats.get("Assists"))
    result = str(stats.get("Result"))
    if (
        not isinstance(match_id, str)
        or not match_id.strip()
        or not isinstance(map_name, str)
        or not map_name.strip()
        or played_at is None
        or rounds is None
        or rounds <= 0
        or kills is None
        or deaths is None
        or assists is None
        or min(kills, deaths, assists) < 0
        or result not in ("0", "1")
    ):
        return None
    adr = _to_float(stats.get("ADR"))
    hs_pct = _to_float(stats.get("Headshots %"))
    rounds_won = _to_int(stats.get("Final Score"))  # my team's rounds, overtime included
    return MatchRecord(
        match_id=match_id.strip(),
        played_at=played_at,
        map=map_name.strip(),
        rounds=rounds,
        kills=kills,
        deaths=deaths,
        assists=assists,
        adr=adr if adr is not None and adr >= 0 else None,
        hs_pct=hs_pct if hs_pct is not None and 0 <= hs_pct <= 100 else None,
        won=result == "1",
        rating=None,  # FACEIT has no rating
        kast=None,  # demos only
        source="faceit",
        rounds_won=rounds_won if rounds_won is not None and 0 <= rounds_won <= rounds else None,
    )

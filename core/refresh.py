"""Refresh use case: pull new matches from any `MatchSource` into the database."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from core.db import Database
from sources.base import EloSource, MatchSource


@dataclass(frozen=True)
class RefreshResult:
    new_matches: int  # matches that weren't stored before
    elo: int | None  # Elo recorded by this refresh; None if the source has none


def refresh_matches(
    db: Database, source: MatchSource, source_name: str, user_id: str, now: datetime
) -> RefreshResult:
    """Fetch matches newer than the last stored one and store them.

    If the source can also report Elo (`EloSource`), a snapshot is stored too. `source_name` keys
    the "last synced" time in `sync_state`. Nothing is written if a fetch or a write fails, so a
    failed refresh can simply be repeated.
    """
    stored = db.matches.list_all(user_id)
    known = {m.match_id for m in stored}
    # Matches stored before the score was kept (schema v4) have none: read the whole history once
    # more, which fills it in (storing a match again just updates its row).
    complete = all(m.rounds_won is not None for m in stored if m.source == "faceit")
    matches = source.fetch_matches(db.matches.latest_played_at(user_id) if complete else None)
    elo = source.fetch_elo() if isinstance(source, EloSource) else None
    with db.transaction():  # all three writes or none, so a failed refresh can be repeated
        db.matches.upsert_many(user_id, matches)
        if elo is not None:
            db.elo.add(user_id, now, elo)
        db.sync_state.set_last_sync(user_id, source_name, now)
    return RefreshResult(new_matches=len({m.match_id for m in matches} - known), elo=elo)

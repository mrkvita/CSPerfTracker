"""Facade for matches: the operations the app needs, on top of the generic repository."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from datetime import date, datetime

from core.db.repository import Repository, TableSpec
from core.db.timestamps import from_db, local_day_bounds, to_db
from core.models import MatchRecord


def _to_row(m: MatchRecord) -> tuple[object, ...]:
    return (
        m.match_id,
        to_db(m.played_at),
        m.map,
        m.rounds,
        m.kills,
        m.deaths,
        m.assists,
        m.adr,
        m.hs_pct,
        int(m.won),
        m.rating,
        m.kast,
        m.source,
        m.rounds_won,
    )


def _from_row(row: sqlite3.Row) -> MatchRecord:
    return MatchRecord(
        match_id=row["match_id"],
        played_at=from_db(row["played_at"]),
        map=row["map"],
        rounds=row["rounds"],
        kills=row["kills"],
        deaths=row["deaths"],
        assists=row["assists"],
        adr=row["adr"],
        hs_pct=row["hs_pct"],
        won=bool(row["won"]),
        rating=row["rating"],
        kast=row["kast"],
        source=row["source"],
        rounds_won=row["rounds_won"],
    )


MATCH_SPEC = TableSpec[MatchRecord](
    table="matches",
    columns=(
        "match_id",
        "played_at",
        "map",
        "rounds",
        "kills",
        "deaths",
        "assists",
        "adr",
        "hs_pct",
        "won",
        "rating",
        "kast",
        "source",
        "rounds_won",
    ),
    key=("match_id",),
    order_by=("played_at",),
    range_column="played_at",
    to_row=_to_row,
    from_row=_from_row,
)


class MatchFacade:
    def __init__(self, repository: Repository[MatchRecord]) -> None:
        self._repo = repository

    def upsert_many(self, user_id: str, matches: Iterable[MatchRecord]) -> None:
        self._repo.upsert_many(user_id, matches)

    def list_all(self, user_id: str) -> list[MatchRecord]:
        """All stored matches, oldest first."""
        return self._repo.select(user_id)

    def list_range(self, user_id: str, first: date, last: date) -> list[MatchRecord]:
        """Matches played on the local (Europe/Prague) days `first` to `last` inclusive."""
        return self._repo.select(user_id, value_range=local_day_bounds(first, last))

    def earliest_played_at(self, user_id: str) -> datetime | None:
        """Finish time of the oldest stored match (reads one row, not all of them)."""
        oldest = self._repo.select(user_id, limit=1)
        return oldest[0].played_at if oldest else None

    def latest_played_at(self, user_id: str) -> datetime | None:
        """Finish time of the newest stored match (for incremental refresh)."""
        newest = self._repo.select(user_id, descending=True, limit=1)
        return newest[0].played_at if newest else None

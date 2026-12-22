"""Refresh use case: pull new matches from any `MatchSource` into the database."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from core.config import LOCAL_TIMEZONE
from core.db import Database
from core.models import DayRecord
from sources.base import DaySource, EloSource, MatchSource


@dataclass(frozen=True)
class RefreshResult:
    new_matches: int  # matches that weren't stored before
    elo: int | None  # Elo recorded by this refresh; None if the source has none


def refresh_matches(
    db: Database, source: MatchSource, source_name: str, user_id: str, now: datetime
) -> RefreshResult:
    """Fetch matches newer than the last stored one and store them.

    A source that was never synced (no `sync_state` row) is read in full, whatever is stored: a
    migration that adds a field to stored matches clears that row to get them re-read once.
    If the source can also report Elo (`EloSource`), a snapshot is stored too. `source_name` keys
    the "last synced" time in `sync_state`. Nothing is written if a fetch or a write fails, so a
    failed refresh can simply be repeated.
    """
    known = {m.match_id for m in db.matches.list_all(user_id)}
    synced = db.sync_state.get_last_sync(user_id, source_name) is not None
    matches = source.fetch_matches(db.matches.latest_played_at(user_id) if synced else None)
    elo = source.fetch_elo() if isinstance(source, EloSource) else None
    with db.transaction():  # all three writes or none, so a failed refresh can be repeated
        db.matches.upsert_many(user_id, matches)
        if elo is not None:
            db.elo.add(user_id, now, elo)
        db.sync_state.set_last_sync(user_id, source_name, now)
    return RefreshResult(new_matches=len({m.match_id for m in matches} - known), elo=elo)


# Suunto is pulled at most this often (CLAUDE.md: "at most once a day"); a sleep still being
# written comes back with a later end, and a night can reach Suunto days late (the watch syncs to
# the phone later), so each sync also re-reads a week before the last one.
MIN_DAY_SYNC_INTERVAL = timedelta(days=1)
DAY_SYNC_OVERLAP = timedelta(days=7)


@dataclass(frozen=True)
class DaySyncResult:
    skipped_until: datetime | None  # set when it was too soon: nothing was fetched
    days: int  # days the source returned (0 if skipped)
    workouts: int = 0  # workouts the source returned (0 if skipped)


def sync_days(
    db: Database,
    source: DaySource,
    source_name: str,
    user_id: str,
    now: datetime,
    full: bool = False,
) -> DaySyncResult:
    """Fetch daily records and workouts and merge them in: the source's values win over manual ones.

    Does nothing (and asks the source nothing) if the last sync was less than a day ago. A source
    that was never synced is read in full, and so is any source when `full` is set (an explicit
    "sync everything" by the user, which also ignores the one-a-day limit). Nothing is written if a
    fetch or a write fails, so a failed sync can simply be repeated.
    """
    last = db.sync_state.get_last_sync(user_id, source_name)
    if not full and last is not None and now - last < MIN_DAY_SYNC_INTERVAL:
        return DaySyncResult(skipped_until=last + MIN_DAY_SYNC_INTERVAL, days=0)
    since = None if full or last is None else _sync_start(db, user_id, last)
    days, workouts = source.fetch_days(since)
    with db.transaction():
        db.days.merge_synced(user_id, days)
        for day in sorted({w.day for w in workouts}):
            db.workouts.merge_synced(user_id, day, [w for w in workouts if w.day == day])
        # coffee, mood and warm-up can't come from the source: its days get their defaults stored
        db.days.fill_defaults(user_id, sorted({d.day for d in days} | {w.day for w in workouts}))
        db.sync_state.set_last_sync(user_id, source_name, now)
    return DaySyncResult(skipped_until=None, days=len(days), workouts=len(workouts))


def _has_sleep_data(day: DayRecord) -> bool:
    """Whether Suunto has given this day a sleep (it always sends a heart rate and sleep stages)."""
    return any(
        value is not None
        for value in (
            day.deep_sleep_min,
            day.rem_sleep_min,
            day.sleep_hr_avg,
            day.hrv_avg,
            day.sleep_quality,
        )
    )


def _sync_start(db: Database, user_id: str, last: datetime) -> datetime:
    """Where a sync reads from: a little before the last one, or earlier if a day Suunto gave a
    sleep lacks fall asleep or wake-up (e.g. the user cleared it by hand), so it is refilled.

    Days without any synced sleep never count: most of them are days the watch wasn't worn at
    night, and re-reading from there on every sync would mean reading the whole history each time.
    """
    start = last - DAY_SYNC_OVERLAP
    stored = db.days.list_range(user_id, date(2000, 1, 1), date(2100, 1, 1))
    gaps = [
        d.day for d in stored if _has_sleep_data(d) and (d.bedtime is None or d.wake_time is None)
    ]
    if not gaps:
        return start
    return min(start, datetime.combine(min(gaps), time.min, tzinfo=ZoneInfo(LOCAL_TIMEZONE)))

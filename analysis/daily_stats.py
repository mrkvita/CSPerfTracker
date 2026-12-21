"""Per-day performance stats: what the Stats page's "stat" dropdown offers.

A day is a gaming day (see `analysis.correlate.gaming_day`). Match stats are averaged over the
day's matches, weighted by rounds played; the win rate is the plain share of matches won.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime

from analysis.correlate import gaming_day
from core.db.facades.elo_facade import EloSnapshot
from core.models import MatchRecord

ELO_CHANGE = "Elo change"


@dataclass(frozen=True)
class MatchStat:
    """One per-match number that can be averaged into a daily stat."""

    label: str
    value: Callable[[MatchRecord], float | None]
    weighted: bool = True  # by rounds played; False = every match counts the same


def _kd(m: MatchRecord) -> float | None:
    return m.kills / m.deaths if m.deaths else None


MATCH_STATS: tuple[MatchStat, ...] = (
    MatchStat("ADR", lambda m: m.adr),
    MatchStat("K/D", _kd),
    MatchStat("K/R", lambda m: m.kills / m.rounds if m.rounds else None),
    MatchStat("HS %", lambda m: m.hs_pct),
    MatchStat("Win rate %", lambda m: 100.0 * m.won, weighted=False),
    MatchStat("Leetify rating", lambda m: m.rating),  # empty (so not offered) until F10
)


def daily_match_stat(matches: list[MatchRecord], stat: MatchStat) -> dict[date, float]:
    """`stat` averaged per gaming day. Matches without a value (or, when weighted, without
    rounds) are left out; a day with none left is not in the result.
    """
    total: dict[date, float] = {}
    weight: dict[date, float] = {}
    for m in matches:
        value = stat.value(m)
        w = float(m.rounds) if stat.weighted else 1.0
        if value is None or w <= 0:
            continue
        day = gaming_day(m.played_at)
        total[day] = total.get(day, 0.0) + value * w
        weight[day] = weight.get(day, 0.0) + w
    return {day: total[day] / weight[day] for day in total}


def daily_elo_change(matches: list[MatchRecord], snapshots: list[EloSnapshot]) -> dict[date, float]:
    """Elo gained (or lost) on each gaming day, from the Elo snapshots taken on refresh.

    A day's change is the first snapshot after its last match minus the last one before its first
    match. It is only given when no match of another day falls between the two snapshots (e.g.
    one refresh after several days of play): then the change can't be pinned on that day.
    `snapshots` are oldest first.
    """
    played: dict[date, list[datetime]] = {}
    for m in matches:
        played.setdefault(gaming_day(m.played_at), []).append(m.played_at)
    all_matches = [(t, day) for day, times in played.items() for t in times]
    result: dict[date, float] = {}
    for day, times in played.items():
        before = [s for s in snapshots if s.taken_at < min(times)]
        after = [s for s in snapshots if s.taken_at > max(times)]
        if not before or not after:
            continue
        start, end = before[-1], after[0]
        mixed = any(start.taken_at < t < end.taken_at and other != day for t, other in all_matches)
        if not mixed:
            result[day] = float(end.elo - start.elo)
    return result


def daily_stats(
    matches: list[MatchRecord], snapshots: list[EloSnapshot]
) -> dict[str, dict[date, float]]:
    """Every stat that has at least one day of data: label -> {gaming day: value}."""
    stats = {s.label: daily_match_stat(matches, s) for s in MATCH_STATS}
    stats[ELO_CHANGE] = daily_elo_change(matches, snapshots)
    return {label: by_day for label, by_day in stats.items() if by_day}

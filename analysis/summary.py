"""Overall stats over a list of matches (the FACEIT-style numbers of the Matches page)."""

from __future__ import annotations

from dataclasses import dataclass

from analysis.levels import Level, level
from core.models import MatchRecord


@dataclass(frozen=True)
class MatchSummary:
    matches: int
    win_rate: float  # 0..100
    kd: float | None  # total kills / total deaths; None if never died
    kr: float | None  # total kills / total rounds; None if no rounds were played
    avg_kills: float  # per match
    avg_deaths: float
    avg_assists: float
    adr: float | None  # weighted by rounds, over matches that have ADR
    hs_pct: float | None  # weighted by kills, over matches that have HS%


def summarize(matches: list[MatchRecord]) -> MatchSummary | None:
    """Totals-based stats (a long match counts more than a short one); None if no matches."""
    if not matches:
        return None
    kills = sum(m.kills for m in matches)
    deaths = sum(m.deaths for m in matches)
    assists = sum(m.assists for m in matches)
    rounds = sum(m.rounds for m in matches)
    with_adr = [m for m in matches if m.adr is not None]
    with_hs = [m for m in matches if m.hs_pct is not None and m.kills > 0]
    adr_rounds = sum(m.rounds for m in with_adr)
    hs_kills = sum(m.kills for m in with_hs)
    return MatchSummary(
        matches=len(matches),
        win_rate=100 * sum(m.won for m in matches) / len(matches),
        kd=kills / deaths if deaths else None,
        kr=kills / rounds if rounds else None,
        avg_kills=kills / len(matches),
        avg_deaths=deaths / len(matches),
        avg_assists=assists / len(matches),
        adr=sum((m.adr or 0) * m.rounds for m in with_adr) / adr_rounds if adr_rounds else None,
        hs_pct=sum((m.hs_pct or 0) * m.kills for m in with_hs) / hs_kills if hs_kills else None,
    )


@dataclass(frozen=True)
class SummaryCard:
    """One stat card: `name` picks its color class, `level` recolors it by the value."""

    name: str
    label: str
    value: str
    level: Level | None


def number(value: float | None, spec: str) -> str:
    """`value` in the format `spec`, "-" when there is none."""
    return "-" if value is None else format(value, spec)


def summary_cards(summary: MatchSummary, elo: int | None) -> list[SummaryCard]:
    """The stat cards shared by the Stats and Matches pages."""
    kda = f"{summary.avg_kills:.0f} / {summary.avg_deaths:.0f} / {summary.avg_assists:.0f}"
    return [
        SummaryCard("matches", "Matches", str(summary.matches), None),
        SummaryCard(
            "winrate",
            "Win rate",
            f"{summary.win_rate:.0f}%",
            level("win_rate_pct", summary.win_rate),
        ),
        SummaryCard("kd", "K/D", number(summary.kd, ".2f"), level("kd", summary.kd)),
        SummaryCard("kda", "K / D / A per match", kda, None),
        SummaryCard("kr", "K/R", number(summary.kr, ".2f"), level("kr", summary.kr)),
        SummaryCard("adr", "ADR", number(summary.adr, ".1f"), level("adr", summary.adr)),
        SummaryCard("hs", "HS %", number(summary.hs_pct, ".0f"), level("hs_pct", summary.hs_pct)),
        SummaryCard("elo", "Elo", "-" if elo is None else str(elo), None),
    ]

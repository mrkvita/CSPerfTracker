from datetime import date, datetime, timedelta, timezone

from analysis.day_detail import day_from_points, health_cards, matches_on
from core.models import DayRecord, MatchRecord

PRAGUE = timezone(timedelta(hours=1))


def match(day: int, hour: int) -> MatchRecord:
    return MatchRecord(
        match_id=f"{day}-{hour}",
        played_at=datetime(2026, 12, day, hour, 0, tzinfo=PRAGUE),
        map="de_mirage",
        rounds=20,
        kills=10,
        deaths=10,
        assists=0,
        adr=80.0,
        hs_pct=None,
        won=True,
        rating=None,
        kast=None,
        source="faceit",
    )


def test_matches_on_uses_gaming_day_and_sorts() -> None:
    late, early, next_morning, after_midnight = match(1, 22), match(1, 9), match(2, 9), match(2, 0)
    result = matches_on([late, next_morning, after_midnight, early], date(2026, 12, 1))
    # the 00:00 match of Dec 2 still belongs to Dec 1
    assert [m.match_id for m in result] == ["1-9", "1-22", "2-0"]


def test_matches_on_empty() -> None:
    assert matches_on([match(1, 9)], date(2026, 12, 5)) == []


def test_health_cards_full_day() -> None:
    record = DayRecord(
        day=date(2026, 12, 1),
        bedtime=datetime(2026, 11, 30, 23, 30, tzinfo=PRAGUE),
        wake_time=datetime(2026, 12, 1, 7, 0, tzinfo=PRAGUE),
        sleep_hours=7.5,
        coffee=True,
        mood=4,
        warmup_min=15,
        endurance_min=0,
        strength_min=45,
    )
    assert dict(health_cards(record)) == {
        "Sleep": "7.5 h",
        "Fall asleep": "23:30",
        "Wake-up": "07:00",
        "Coffee": "Yes",
        "Mood": "4 / 5",
        "Warm-up": "15 min",
        "Endurance": "0 min",
        "Strength": "45 min",
    }


def test_health_cards_nothing_logged() -> None:
    assert {value for _, value in health_cards(None)} == {"-"}
    assert dict(health_cards(DayRecord(day=date(2026, 12, 1), coffee=False)))["Coffee"] == "No"


def test_day_from_points() -> None:
    points = [{"customdata": ["2026-12-03", "7.5"]}]
    assert day_from_points(points) == date(2026, 12, 3)


def test_day_from_points_ignores_junk() -> None:
    assert day_from_points([]) is None
    assert day_from_points([{"x": 1}, {"customdata": []}, {"customdata": [5]}]) is None
    assert day_from_points([{"customdata": ["nonsense"]}, {"customdata": ["2026-12-04"]}]) == date(
        2026, 12, 4
    )

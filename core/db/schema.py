"""Table definitions. Every user-owned table carries `user_id`.

SQLite has no native date/time types: dates and datetimes are stored as ISO-8601 text, which
keeps the UTC offset, sorts chronologically and round-trips through `datetime.fromisoformat`.
"""

from __future__ import annotations

from core.db.connection import Connector

SCHEMA_VERSION = 1

_SCHEMA = """
CREATE TABLE IF NOT EXISTS matches (
    user_id   TEXT    NOT NULL,
    match_id  TEXT    NOT NULL,
    played_at TEXT    NOT NULL,
    map       TEXT    NOT NULL,
    rounds    INTEGER NOT NULL CHECK (rounds >= 0),
    kills     INTEGER NOT NULL CHECK (kills >= 0),
    deaths    INTEGER NOT NULL CHECK (deaths >= 0),
    assists   INTEGER NOT NULL CHECK (assists >= 0),
    adr       REAL,
    hs_pct    REAL,
    won       INTEGER NOT NULL CHECK (won IN (0, 1)),
    rating    REAL,
    kast      REAL,
    source    TEXT    NOT NULL,
    PRIMARY KEY (user_id, match_id)
);
CREATE INDEX IF NOT EXISTS idx_matches_user_played ON matches (user_id, played_at);

CREATE TABLE IF NOT EXISTS days (
    user_id        TEXT NOT NULL,
    day            TEXT NOT NULL,
    bedtime        TEXT,
    wake_time      TEXT,
    coffee         INTEGER CHECK (coffee IN (0, 1)),
    mood           INTEGER CHECK (mood BETWEEN 1 AND 5),
    warmup_min     INTEGER CHECK (warmup_min >= 0),
    endurance_min  INTEGER CHECK (endurance_min >= 0),
    strength_min   INTEGER CHECK (strength_min >= 0),
    sleep_hours    REAL CHECK (sleep_hours >= 0),
    deep_sleep_min REAL,
    rem_sleep_min  REAL,
    sleep_hr_avg   REAL,
    hrv_avg        REAL,
    recovery       REAL CHECK (recovery BETWEEN 0 AND 1),
    steps          INTEGER CHECK (steps >= 0),
    source         TEXT NOT NULL,
    manual_fields  TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (user_id, day)
);

CREATE TABLE IF NOT EXISTS workouts (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT    NOT NULL,
    day     TEXT    NOT NULL,
    type    TEXT    NOT NULL,
    minutes INTEGER NOT NULL CHECK (minutes > 0),
    source  TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workouts_user_day ON workouts (user_id, day);

CREATE TABLE IF NOT EXISTS sync_state (
    user_id        TEXT NOT NULL,
    source         TEXT NOT NULL,
    last_synced_at TEXT NOT NULL,
    PRIMARY KEY (user_id, source)
);
"""


def init_schema(connector: Connector) -> None:
    """Create the tables if missing (idempotent)."""
    with connector.transaction() as conn:
        conn.executescript(_SCHEMA)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")  # noqa: S608 (int constant)

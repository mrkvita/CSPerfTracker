"""Table definitions. Every user-owned table carries `user_id`.

SQLite has no native date/time types, everything is text:
- dates (`day`) are plain ISO dates, which sort chronologically;
- instants (`played_at`, `bedtime`, `wake_time`, `last_synced_at`, `taken_at`) are UTC text in
  one fixed layout, so text order is time order. A text that kept each source's own offset would
  NOT sort by time (02:30+02:00 is earlier than 02:15+01:00). See core/db/timestamps.py.
"""

from __future__ import annotations

import sqlite3

from core.db.connection import Connector

# The version is kept in SQLite's `PRAGMA user_version` (0 = a database nobody has set up yet).
# To change the schema: bump SCHEMA_VERSION, update `_SCHEMA` for new databases, and add the
# migration for old ones to `_MIGRATIONS`.
SCHEMA_VERSION = 8

# `_MIGRATIONS[n]` is the SQL that upgrades a version-n database to version n + 1.
_ELO_SNAPSHOTS = """
CREATE TABLE IF NOT EXISTS elo_snapshots (
    user_id  TEXT    NOT NULL,
    taken_at TEXT    NOT NULL,
    elo      INTEGER NOT NULL CHECK (elo >= 0),
    PRIMARY KEY (user_id, taken_at)
);
"""

# `minutes >= 0`: a 0-minute manual workout is how "I did no endurance" survives a sync.
_WORKOUTS = """
CREATE TABLE IF NOT EXISTS workouts (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT    NOT NULL,
    day     TEXT    NOT NULL,
    type    TEXT    NOT NULL,
    minutes INTEGER NOT NULL CHECK (minutes >= 0),
    source  TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workouts_user_day ON workouts (user_id, day);
"""

# v3: SQLite can't change a CHECK in place, so the table is rebuilt (ids are kept).
_WORKOUTS_ALLOW_ZERO = "\n".join(
    (
        "DROP INDEX idx_workouts_user_day;",
        "ALTER TABLE workouts RENAME TO workouts_old;",
        _WORKOUTS,
        "INSERT INTO workouts (id, user_id, day, type, minutes, source)",
        "    SELECT id, user_id, day, type, minutes, source FROM workouts_old;",
        "DROP TABLE workouts_old;",
    )
)

# v4: the match score for the day detail graph. Stored matches have none, so the migration also
# forgets when FACEIT was last synced: a source that was never synced is read in full
# (core/refresh.py), which fills the score in once; afterwards refreshes are incremental again.
_MATCH_SCORE = """
ALTER TABLE matches ADD COLUMN rounds_won INTEGER CHECK (rounds_won >= 0);
DELETE FROM sync_state WHERE source = 'faceit';
"""

_SLEEP_QUALITY = """
ALTER TABLE days ADD COLUMN sleep_quality REAL CHECK (sleep_quality BETWEEN 0 AND 1);
"""

# v6 (F9): F8 stored Suunto's sleep heart rate as it came, in beats per second and rounded to one
# decimal (1.0), and HRV 0.0 which means "not measured". Both are cleared (Suunto is their only
# source), and Suunto's sync time is forgotten: the next sync reads the whole history, which
# refills them and also brings the workouts and steps that F9 added.
_SUUNTO_UNITS = """
UPDATE days SET sleep_hr_avg = NULL;
UPDATE days SET hrv_avg = NULL WHERE hrv_avg <= 0;
DELETE FROM sync_state WHERE source = 'suunto';
"""

# v7 (F9): every synced workout is stored with Suunto's own activity name (RUNNING, OTHER_1, ...),
# so which activities count as endurance or strength can change without reading Suunto again.
# Older synced workouts have none; the Suunto sync time is forgotten again so the next sync reads
# the whole history and stores all of them, including those that were left out before.
_WORKOUT_ACTIVITY = """
ALTER TABLE workouts ADD COLUMN activity TEXT;
"""
_WORKOUT_ACTIVITY_REREAD = """
ALTER TABLE workouts ADD COLUMN activity TEXT;
DELETE FROM sync_state WHERE source = 'suunto';
"""

# v8: per-user settings (name -> value), e.g. the last color theme picked.
_USER_SETTINGS = """
CREATE TABLE IF NOT EXISTS user_settings (
    user_id TEXT NOT NULL,
    name    TEXT NOT NULL,
    value   TEXT NOT NULL,
    PRIMARY KEY (user_id, name)
);
"""

_MIGRATIONS: dict[int, str] = {
    1: _ELO_SNAPSHOTS,  # v2: Elo history for F2
    2: _WORKOUTS_ALLOW_ZERO,  # v3: 0-minute manual workouts for F3
    3: _MATCH_SCORE,  # v4: match score for F6
    4: _SLEEP_QUALITY,  # v5: Suunto sleep quality for F8
    5: _SUUNTO_UNITS,  # v6: bpm and HRV fixes, full Suunto re-read for F9
    6: _WORKOUT_ACTIVITY_REREAD,  # v7: the Suunto activity of each workout, another full re-read
    7: _USER_SETTINGS,  # v8: per-user settings
}

_SCHEMA = (
    """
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
    rounds_won INTEGER CHECK (rounds_won >= 0),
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
    sleep_hours    REAL CHECK (sleep_hours >= 0),
    deep_sleep_min REAL,
    rem_sleep_min  REAL,
    sleep_hr_avg   REAL,
    hrv_avg        REAL,
    sleep_quality  REAL CHECK (sleep_quality BETWEEN 0 AND 1),
    recovery       REAL CHECK (recovery BETWEEN 0 AND 1),
    steps          INTEGER CHECK (steps >= 0),
    source         TEXT NOT NULL,
    manual_fields  TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (user_id, day)
);

CREATE TABLE IF NOT EXISTS sync_state (
    user_id        TEXT NOT NULL,
    source         TEXT NOT NULL,
    last_synced_at TEXT NOT NULL,
    PRIMARY KEY (user_id, source)
);
"""
    + _ELO_SNAPSHOTS
    + _WORKOUTS
    + _WORKOUT_ACTIVITY
    + _USER_SETTINGS
)


class SchemaVersionError(RuntimeError):
    """The database file can't be used by this version of the app."""


def _apply(conn: sqlite3.Connection, sql: str, version: int) -> None:
    """Run `sql` and set the version as one atomic step (a failure changes nothing)."""
    # S608: `version` is an int from this module, never user input.
    script = f"BEGIN;\n{sql}\nPRAGMA user_version = {int(version)};\nCOMMIT;"  # noqa: S608
    try:
        conn.executescript(script)
    except sqlite3.Error:
        conn.rollback()
        raise


def init_schema(connector: Connector) -> None:
    """Create the tables in a new database, or migrate an older one; refuse a newer one."""
    with connector.transaction() as conn:
        current: int = conn.execute("PRAGMA user_version").fetchone()[0]
        if current > SCHEMA_VERSION:
            raise SchemaVersionError(
                f"Database schema version {current} is newer than this app supports "
                f"({SCHEMA_VERSION}). Update the app or point DB_PATH at another file."
            )
        if current == 0:
            _apply(conn, _SCHEMA, SCHEMA_VERSION)
            return
        for version in range(current, SCHEMA_VERSION):
            if version not in _MIGRATIONS:
                raise SchemaVersionError(f"No migration from schema version {version}")
            _apply(conn, _MIGRATIONS[version], version + 1)

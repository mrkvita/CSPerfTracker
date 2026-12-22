# Database diagram

SQLite schema (version 8) as defined in [`core/db/schema.py`](../core/db/schema.py). Renders on
GitHub and in VS Code with a Mermaid preview. Columns are listed in their real order.

```mermaid
erDiagram
    matches {
        text user_id PK "part of primary key"
        text match_id PK "FACEIT match id"
        text played_at "ISO-8601, local tz"
        text map
        integer rounds
        integer kills
        integer deaths
        integer assists
        real adr "nullable"
        real hs_pct "nullable"
        integer won "0 or 1"
        real rating "nullable, Leetify / demos"
        real kast "nullable, demos only"
        text source "faceit | leetify | demos"
        integer rounds_won "nullable, rounds my team won (schema v4)"
    }

    days {
        text user_id PK "part of primary key"
        text day PK "ISO date"
        text bedtime "nullable, manual or Suunto"
        text wake_time "nullable, manual or Suunto"
        integer coffee "nullable, 0 or 1, manual only; default No stored with a saved or synced day"
        integer mood "nullable, 1..5, manual only; default 3 stored with a saved or synced day"
        integer warmup_min "nullable, manual only; default 0 stored with a saved or synced day"
        real sleep_hours "nullable, derived from bedtime and wake_time on every write"
        real deep_sleep_min "nullable, Suunto"
        real rem_sleep_min "nullable, Suunto"
        real sleep_hr_avg "nullable, bpm, Suunto"
        real hrv_avg "nullable, ms, Suunto"
        real sleep_quality "nullable, 0..1, Suunto (schema v5)"
        real recovery "nullable, 0..1, Suunto (its export is empty for my account, so unused)"
        integer steps "nullable, sum of the day, Suunto"
        text source "manual | suunto | merged, derived from content"
        text manual_fields "comma-separated names of fields entered by hand"
    }

    workouts {
        integer id PK "autoincrement"
        text user_id
        text day "ISO date"
        text type "endurance | strength | other (other is stored, never counted)"
        integer minutes "0 or more, so a manual 0 is possible"
        text source "manual | suunto"
        text activity "nullable, Suunto's own activity name e.g. RUNNING; none for manual (schema v7)"
    }

    sync_state {
        text user_id PK "part of primary key"
        text source PK "e.g. suunto"
        text last_synced_at "ISO-8601"
    }

    user_settings {
        text user_id PK "part of primary key"
        text name PK "e.g. theme"
        text value "text, e.g. the last color theme picked (schema v8)"
    }

    elo_snapshots {
        text user_id PK "part of primary key"
        text taken_at PK "ISO-8601, one per refresh"
        integer elo "FACEIT CS2 Elo at that time"
    }

    days |o..o{ workouts : "same user_id + day"
    days ||..o{ matches : "played_at date = day"
```

## Notes

- **No foreign keys.** The dotted lines are logical links only, not enforced by the database:
  - `workouts` belong to the day with the same `user_id` and `day`; the day may have no `days`
    row. The day's `endurance_min` / `strength_min` are not stored: `DayFacade` sums the
    endurance and strength workouts whenever it reads the day (None if the day has none). `other`
    workouts stay in the table but are not totalled and don't make a day appear.
  - `matches` are grouped by the date of `played_at` to build the per-day stat. A day can have no
    matches, and a match can exist for a day without a `days` row.
- **Merge rule.** `days.manual_fields` lists the fields the user entered by hand. A Suunto sync
  replaces the fields it has a value for (also manual ones, which then stop being manual) and leaves
  the rest alone; coffee, mood and warm-up entered by hand are never replaced. Saving a row and a
  sync both also store the defaults of those three (No, 3, 0) where they are empty, as manual values
  (`DayFacade.fill_defaults`), so a synced day has `source` "merged". For `workouts` the
  same rule applies per type: a sync with endurance workouts for a day replaces that day's manual
  endurance ones (the same for strength), and manual workouts of a type Suunto has none of stay. A
  sync also replaces the day's earlier synced workouts. Saving manual workouts replaces the whole day.
- **Every synced workout is stored** with its Suunto `activity`, whatever the activity or length.
  Which activities count (`type` endurance / strength / other) is decided in
  `sources/suunto/activities.py` and re-applied to the stored rows on every app run
  (`WorkoutFacade.reclassify`), so changing it needs no new sync.
- **`user_id`** is on every table and in every query, so the app is ready for several users.
  There is no `users` table yet; it comes with login if the app goes public.
- **Dates and times** are text (SQLite has no date type). `day` is a plain ISO date. Instants
  (`played_at`, `bedtime`, `wake_time`, `last_synced_at`) are stored as UTC in one fixed layout, so
  text order is time order. They are converted to Europe/Prague on read, and naive datetimes are
  rejected.
- **Schema version** is stored in `PRAGMA user_version`. A new database gets the current
  version, an older one is migrated step by step (v6 and v7 also forget the Suunto sync time, so the
  next sync re-reads the whole history) (`_MIGRATIONS` in `core/db/schema.py`, atomic),
  and a newer one is refused.
- **Constraints** in the schema: `won` and `coffee` are 0/1, `mood` is 1..5, `recovery` is 0..1,
  counts and minutes are not negative (including `workouts.minutes`, schema v3), `sleep_quality`
  is 0..1.
- **`sync_state`** has no relation to other tables. It holds one "last synced" time per user and
  source (written by every refresh since F2).
- **`user_settings`** (schema version 8) holds small per-user name/value settings. Today there is
  one, `theme`: the last color theme picked, read when a session starts (`db.settings`).
- **`elo_snapshots`** gets one row per FACEIT refresh (schema version 2), so Elo can be tracked over
  time and "Elo change" computed later. The API only gives the current Elo.

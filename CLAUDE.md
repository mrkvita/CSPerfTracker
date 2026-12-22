# Handoff: CS2 performance tracker (FACEIT × lifestyle)

Tool that pulls my FACEIT CS2 match stats, collects daily lifestyle data
(sleep times, coffee, mood, warm-up, workouts; Suunto watch data fills sleep and workouts automatically) and graphs
how each factor relates to my performance, plus one combined "lifestyle score".

Planning doc (more detail, sources): https://claude.ai/artifact/T6k7GjAhHFdqZh8rcM78Zj

> **Scope notice: personal use now, possibly public later.**
> This is built for me alone first. If it proves useful, I may release it to other people.
> So even while it's single-user, don't take shortcuts that would be painful or unsafe to undo
> later. See "Security & future deployment" below. Don't over-build for it either: no
> multi-user features until I decide to go public.

---

## Decisions already made

- **Python + Streamlit**, run locally: `streamlit run app.py`. No hosting for now.
  Maybe Streamlit Community Cloud later (would need a hosted DB instead of SQLite).
- **SQLite** file next to the app for everything stored (matches, daily log, sync state).
- **Secrets in `.env`** (python-dotenv), never committed. Provide `.env.example`.
- **Charts: Plotly** (`plotly.express.scatter(..., trendline="ols")` needs `statsmodels`).
  `st.metric` for number cards, Streamlit widgets for pickers.
- **Adapter pattern for every data source**: each source converts its own response into
  *our* record shapes (below). The rest of the app only ever sees our shapes.
  - Match stats: FACEIT (base) → Leetify (switchable) → FACEIT demos (later).
  - Daily data: manual form (always available) + Suunto (my own use; optional).
- **Manual daily inputs** (the form):
  - fall asleep time, wake-up time
  - coffee: **yes/no**
  - mood: **1..5, one rating per day**
  - warm-up: **number, minutes** of deathmatch before playing
  - workouts: **minutes + type**, where type is **endurance** or **strength** for now (more types later)
  - **Coffee, mood and warm-up are manual-only**: Suunto has nothing for them.
  - **Fall asleep time, wake-up time and workouts can all be fetched from Suunto.** The form
    pre-fills them from Suunto when available and lets me fill them in by hand where Suunto has
    nothing (Suunto overrides manual; see the merge rule below).
  - Food and drinks are **dropped** (no longer inputs).
- Stats refresh on a **button press** (or on page open). Suunto pulled **at most once a day**
  (the sidebar's "Sync everything" re-reads the whole history on purpose and ignores that limit).
- The manual daily form stays forever as the fallback / for other users if this is ever published.
- I don't want to download demos by hand. Uploading missing demos to Leetify is my job, not the app's.

---

## Our data shapes

```python
@dataclass
class MatchRecord:            # one row per match I played
    match_id: str             # FACEIT match id (also the key for Leetify lookups)
    played_at: datetime       # match finish time, local tz (Europe/Prague)
    map: str
    rounds: int
    kills: int
    deaths: int
    assists: int
    adr: float | None
    hs_pct: float | None
    won: bool
    rating: float | None      # Leetify rating, or my own from demos later; None from FACEIT
    kast: float | None        # demos only (later)
    source: str               # "faceit" | "leetify" | "demos"
    rounds_won: int | None = None  # last field (it has a default); rounds my team won (FACEIT "Final Score"), the other team's = rounds - rounds_won

@dataclass
class DayRecord:              # one row per calendar day
    day: date
    # --- manual inputs ---
    bedtime: datetime | None          # fall asleep time, night BEFORE this day; manual or Suunto
    wake_time: datetime | None        # manual or Suunto
    coffee: bool | None               # manual only, yes/no
    mood: int | None                  # manual only, 1..5, one per day
    warmup_min: int | None            # manual only, minutes of deathmatch before playing
    endurance_min: int | None         # total workout minutes of type endurance; manual or Suunto
    strength_min: int | None          # total workout minutes of type strength; manual or Suunto
    # --- derived / Suunto-only extras ---
    sleep_hours: float | None         # derived from bedtime -> wake_time
    deep_sleep_min: float | None      # Suunto only
    rem_sleep_min: float | None       # Suunto only
    sleep_hr_avg: float | None        # Suunto only
    hrv_avg: float | None             # Suunto only
    sleep_quality: float | None       # Suunto only, 0..1 (Suunto's own score, formula not published)
    recovery: float | None            # Suunto, 0..1
    steps: int | None                 # Suunto
    source: str                       # "manual" | "suunto" | "merged"

@dataclass
class WorkoutRecord:          # one row per workout (a day can have several)
    day: date
    type: str                 # "endurance" | "strength" count; "other" is stored but not counted (extend later)
    minutes: int
    source: str               # "manual" | "suunto"
    activity: str | None = None  # Suunto's own activity name ("RUNNING", "OTHER_1"); None for manual
```

`DayRecord.endurance_min` / `strength_min` are sums over that day's `WorkoutRecord`s of that type
(`other` ones are stored but left out).

Merge rule (decided on PR #8, reverses the first plan): per field, a value from Suunto wins over a
manual one, and manual values stay wherever Suunto has none. A sync that brings a value for a field
entered by hand replaces it and the field is no longer manual. Coffee, mood and warm-up are
manual-only (Suunto has nothing for them), so a sync never overwrites them; it only stores their defaults where they are empty. Workouts follow the same rule
per type (decided in F9): a sync with endurance workouts for a day replaces that day's manual endurance
workouts (the same for strength); a type Suunto has none of keeps its manual workouts.
Storage enforces this: `days.manual_fields` records which fields were entered by hand;
`DayFacade.save_manual` / `merge_synced` and `WorkoutFacade.save_manual` / `merge_synced` are the
only write paths (no plain "upsert a whole day"). A manual field saved as empty goes back to the sync.
Instants (`played_at`, `bedtime`, `wake_time`, ...) are stored as fixed-layout UTC text (so ordering
is by time, also across DST/sources) and returned in Europe/Prague; naive datetimes are rejected.
`sleep_hours` is recomputed from the stored bedtime/wake_time on every write, never taken from a source;
it is real elapsed time (computed in UTC, so DST nights are not an hour off).
`DayRecord.source` is derived on every write from what the row holds: manual fields only -> "manual",
synced values only -> "suunto", both -> "merged" (an empty row keeps the writer's label).
`endurance_min` / `strength_min` are not stored in `days`: `DayFacade` sums them from `workouts` on read
(so they always match; the form edits workouts, not these totals).

---

## Sources

### FACEIT Data API v4 (base, build first)
- Docs: https://docs.faceit.com/api/data · base `https://open.faceit.com/data/v4`
- Auth header: `Authorization: Bearer <FACEIT_API_KEY>` (free key from the FACEIT developer portal).
- Flow: player by nickname → player_id → match history (game `cs2`) → per-match stats.
  Verify exact paths and field names against a real response before mapping
  (expected in match stats: kills, deaths, assists, ADR, headshots %, K/D, K/R, result, map, rounds).
- Not available: FACEIT Rating, RWS, KAST. Elo: store a snapshot of current Elo
  (player profile) on each refresh to track it over time.
- Cache everything in SQLite; only fetch matches newer than the last stored one. A source with no
  `sync_state` row is read in full: a migration that adds a field to stored matches (schema v4,
  `rounds_won`) clears that row, so the next refresh re-reads the history once.
  The match score is `Final Score` (my team's rounds, overtime included); the other team's = `Rounds` - it.

### Leetify Public API (phase 3)
- Docs: https://api-public-docs.cs-prod.leetify.com/ · key from https://leetify.com/app/developer
  (works without a key at lower rate limits). Guidelines: https://leetify.com/blog/leetify-api-developer-guidelines
- Lookups by Steam64 ID. Only has matches Leetify already analysed; a FACEIT match it
  doesn't have → fall back to the FACEIT record (rating = None).
- UI: a switch "FACEIT / Leetify" for which source fills the match table.

### FACEIT demos (phase 4, needs approval)
- Downloads API gives signed URLs for demo files: https://docs.faceit.com/getting-started/Guides/download-api
- Requires an application (3-section form, ~30 days response): https://fce.gg/downloads-api-application
- Parse with `demoparser2` → per-round data → KAST + my own HLTV-style rating approximation.
  (HLTV 2.0+ exact formula isn't public; community approximations need KAST.)

### Suunto (unofficial; my own account only)
- Based on https://github.com/Marius-Ar/suunto-api-wrapper (TypeScript, v1.6.0). Port the few
  calls we need to Python with `requests`; don't add Node to this project.
- It's the private backend the Suunto app uses (Sports Tracker). Unofficial: can break anytime,
  may be against Suunto's ToS. Own account only, ≤ 1 sync per day, cache the session key.
- **Login**: `POST https://api.sports-tracker.com/apiserver/v1/login2`, form body
  `l=<email>&p=<password>&version=2`, headers `user-agent` + `x-totp` → JSON with `sessionkey`.
- **Every request** needs headers `sttauthorization: <sessionkey>` and `x-totp: <code>`.
- **`x-totp`**: port `generateXtotp` from the repo's `src/otp/index.ts` exactly
  (copy the constants PART1, PART2 and XOR_KEY from that file):
  `SHARED = base64decode(PART1 + PART2)` XOR-ed with `XOR_KEY` (repeating) →
  `key = PBKDF2-HMAC-SHA1(SHARED, salt=email, iterations=100, dklen=32)` →
  standard TOTP: `counter = unix_ms // 30000` as 8-byte big-endian, HMAC-SHA1, dynamic
  truncation, 6 digits, zero-padded. Python: `hashlib.pbkdf2_hmac` + `hmac`.
  Write a unit test that compares against a value produced by the TS function.
- **Wellness data** (host `https://247.sports-tracker.com`, also send `accept: */*`),
  query `since=<epoch ms>` (0 = everything). Responses are NDJSON: one
  `{"timestamp": ISO, "entryData": {...}}` per line.
  - `/v1/sleep/export` → `bedtimeStart`, `bedtimeEnd`, `duration`, `deepSleepDuration`,
    `lightSleepDuration`, `remSleepDuration` (seconds), `hrAvg`, `hrMin`, `isNap`,
    optional `quality`, `avgHrv`, `maxSpo2`. Skip naps; a sleep ending on day D belongs to day D.
    Checked against a real export (`sources/suunto/mapper.py`): each sleep is repeated many times and can
    return with the same `bedtimeStart` and a later `bedtimeEnd` (latest end wins); `isNap` can be missing
    (a night); a day can have a second, shorter unflagged sleep (the longest one per day wins); `quality`
    is 0..1 with no published formula; `feeling` is always 5 (a default, ignored).
  - `/v1/sleepstages/export` → `{stage: AWAKE|REM|LIGHT|DEEP, duration}`
  - `/v1/recovery/export` → `{balance: 0..1, stressState: int}` as documented, but **empty for my
    account** (checked F9, even with `since=0`), so recovery is not read and `DayRecord.recovery` stays empty.
  - `/v1/activity/export` → `{hr, stepCount, energyConsumption (J)}`, one entry per 10 minutes; a day's
    steps are the sum of its local-day entries (today is left out, it isn't over).
  - Heart rates (`hrAvg`, `hr`) are beats per **second** (1.05 = 63 bpm): multiplied by 60. `avgHrv` 0.0 means
    "not measured" (sample count 1) and is dropped. (F8 stored them raw; schema v6 clears them and the
    next sync re-reads the whole history.)
- **Workouts**: `GET https://api.sports-tracker.com/apiserver/v1/workouts` (`limit`, `offset`, `since`),
  JSON `{"payload": [...], "metadata": {...}}`, paged 100 at a time. Checked against a real response:
  `activityId` (int), `startTime` (ms epoch), `totalTime` (seconds of moving time, pauses excluded),
  `workoutKey`. A workout belongs to the local day it started (not the 05:00 gaming day) and its
  minutes are `totalTime` rounded. `sources/suunto/activities.py` holds Suunto's activity ids and the
  one place that decides which count: walking, running, cycling, hiking, swimming, trekking, rowing,
  skiing, ... → `endurance`; gym, outdoor gym, Indoor (Suunto's generic indoor mode, my strength
  sessions), CrossFit, kettlebell, calisthenics → `strength`.
  **Nothing is dropped on the way in** (decided in F9): every workout is stored, whatever its activity
  or length, with Suunto's activity name in `workouts.activity` (schema v7). Activities not listed are
  stored as type `other`: not counted, not shown, never guessed; the sync message says how many of which
  (Other 1-6, ball games, yoga, ...). A recording left running still counts: fixing it is my job.
  What counts is decided at read time: `DayFacade` totals only `endurance` / `strength`, and
  `WorkoutFacade.reclassify` re-derives every synced workout's type from its activity on each app run,
  so editing the list in `activities.py` needs no new sync.
- Fall asleep / wake-up time come from `bedtimeStart` / `bedtimeEnd` of `/v1/sleep/export` (above).

---

## Security & future deployment

Treat this as a codebase that may go public, even though today it's one user on localhost.

- **Secrets**: only from env / `.env`, never hard-coded, never logged, never shown in the UI or
  error messages. Keep `.env.example` current. Isolate config in one module so it can later
  swap to a secrets manager / host env vars.
- **Per-user data ready**: put a `user_id` column on user-owned tables (matches, daily log,
  sync state) from the start, even if it's always the same single user for now. Retrofitting later is painful.
- **DB access behind the `core/db/` package only** (one generic repository, a facade per entity): values always parameterized, SQL names only from validated table specs, so
  SQLite → hosted Postgres is a swap of one module. SQLite doesn't work on Streamlit Community Cloud
  (ephemeral disk), so a hosted DB is required for any deployment.
- **Credentials of other users**: don't store third-party passwords. This matters most for Suunto:
  - The Suunto integration is **unofficial and own-account-only**. It must not ship as a feature for
    other users (ToS risk, and it would mean handling their Suunto passwords).
  - Public version = manual form + FACEIT (+ Leetify), with Suunto kept as a private opt-in
    (off by default, behind a config flag).
  - FACEIT/Leetify: for other users, look up by public nickname / Steam ID; if per-user auth is ever
    needed, use their official OAuth rather than collecting keys or passwords.
- **Auth**: Streamlit has no built-in auth for a public app. Before any public deployment, add login
  (e.g. `st.login` / OIDC) and make every query scoped to the logged-in `user_id`.
- **Input handling**: validate all manual-form input (ranges, dates), treat API responses as untrusted
  and validate before storing; cap request sizes / rate-limit outbound calls to FACEIT, Leetify, Suunto.
- **Privacy**: sleep, mood and health data is personal. If public: say what's stored, offer delete/export,
  HTTPS only, no secrets or health data in logs.
- **Repo hygiene**: assume the repo may become public. No secrets, personal data, session keys, or
  cached Suunto responses in git (cache files go in `.gitignore`). Pin dependency versions in
  `requirements.txt` and keep them updated.
- **Deployment-ready habits**: configuration via env vars only, no absolute/local paths in code,
  a `Dockerfile` can come later but keep the app runnable from a clean checkout with `pip install -r requirements.txt`.

---

## Analysis

- **Daily stat** = that day's matches averaged, weighted by rounds played. A "day" is a gaming day:
  it starts at 05:00 local time, so a match finishing at 00:30 belongs to the previous day (it
  follows that day's sleep, not the sleep after it). See `GAMING_DAY_START` in `analysis/correlate.py`.
  Days without matches stay in the log but are left out of the graphs.
- **Stat dropdown**: ADR, K/D, K/R, HS%, win rate, Elo change, Leetify rating (when that source is on).
  Per-match K/D, K/R, HS% and rating are averaged like ADR (by rounds); win rate is the plain share of
  matches won. Elo change of a day = the snapshot after its last match minus the one before its first;
  left out when another day's matches fall between the two snapshots. A stat with no data isn't offered.
- **Per factor**: line chart over time (health metric and daily stat) by default, with a switch to a
  scatter (factor on x, daily stat on y) + OLS trendline + the link in plain words next to it (strength, direction, number of days and a trust score = 1 minus
  the p-value of r; below the usual 95% bar the wording is weaker, "early sign only, not proven yet";
  the exact Pearson r only in a tooltip).
- **Factors** (a day with no value for one is left out of its graph, except coffee, mood, warm-up and workouts: not logged counts as the default, No / Normal / 0 min, the same as in the Health table and the score): sleep duration and fall asleep / wake-up time, coffee (yes/no), mood (1..5),
  warm-up minutes, workout minutes (endurance, strength). Suunto extras are factors too (sleep quality
  F8; deep sleep, REM sleep, sleep heart rate, HRV in sleep and steps F9). They are kept out of the Health table
  (a separate Suunto view is planned) and out of the lifestyle score. Recovery has no data (see "Suunto").
- **Lifestyle score** (decided; the full rules and a worked formula are in `README.md`): each factor is
  scaled to 0–1 and combined into one number per day with a fixed weighted average. It is built from the
  inputs only (no performance data), so it is the same for every stat and on every page. It is plotted
  against the selected stat as one more entry in the health-metric dropdown, and the Health table shows it
  as a read-only "Day score" column.
  - Sleep (h): 1.0 for 7–9 h, falling linearly to 0 at 4 h, and gently to 0.5 at 12 h (AASM/SRS: 7 h or
    more, no upper limit; the 4 h and 12 h ends are my picks).
  - Mood: (mood − 1) / 4. Coffee: yes = 1, no = 0 (fixed as "good", not taken from the data).
  - Warm-up: min-max over my history, more is better; empty counts as 0 minutes.
  - Workouts: min-max per type (endurance, strength) over the days with more than 0 minutes of it; a day
    with 0 minutes of a type leaves that type out of the average (rest days are not punished).
  - Fall asleep / wake-up time: scored as regularity, 1 minus the distance from my usual time (median of the
    previous 14 days, needing at least 7 logged days in that window) divided by 2 h, at least 0. Days
    without a baseline get no score.
  - Weights add up to 1: sleep, fall asleep regularity, wake-up regularity, mood, warm-up 0.17 each;
    coffee 0.07; endurance 0.04; strength 0.04. They live in one constants table. On a day when a workout
    type is left out, the remaining weights are rescaled to add up to 1 again.
  - A day needs sleep, fall asleep time, wake-up time, coffee, mood and warm-up, otherwise it has no
    score. Coffee, mood and warm-up stay required but have defaults that count as entered (decided in
    F12): coffee no, mood normal (3), warm-up 0 minutes. Workouts default to 0 (a rest day).
  - A min-max factor with only one distinct value so far scores 0.5.
  - Suunto extras (sleep quality, deep/REM, HRV, steps, ...) are not part of the score.

## Suggested layout

```
app.py                   # entry point / router ONLY: st.navigation + shared setup
                         # (load .env, init DB, refresh button). No page content.
views/                   # one file per page (not "pages/": that name triggers Streamlit's auto-discovery)
  home.py                # landing page (default): latest form cards + a tile to each page
  stats.py               # "Analysis" page: FACEIT-style stat cards + correlation graphs + day detail
  health.py              # tabs: Daily log (editable table, the input page) + Body stats (Suunto cards)
  matches.py             # stat cards + the match history in three layouts (Feed / Table / Maps)
core/models.py           # MatchRecord, DayRecord, WorkoutRecord
core/config.py           # all env / .env access, Settings dataclass
core/db/                 # storage: generic Repository[T] + TableSpec (repository.py), one facade per
                         # entity in facades/ (match_/day_/workout_/elo_/sync_state_facade.py),
                         # database.py (wiring), connection.py (the one connection), schema.py
core/refresh.py          # refresh use cases, source-agnostic: refresh_matches (MatchSource + optional EloSource -> DB),
                         # sync_days (DaySource -> DB via merge_synced, at most once a day)
core/daily_log.py        # Health-table use case: load_rows / save_rows (validates, saves only changed fields)
core/runtime.py          # cached Settings + Database for the Streamlit process (app.py and views use it)
                         # (the picked color theme is saved per user in `user_settings`, schema v8, via `db.settings`;
                         # load order: ?theme= address, saved pick, default)
assets/themes.toml       # the color themes, one table each (11 colors + optional text, on_brand, good/ok/bad, mode = dark|light);
                         # six now (Hot pink, Midnight, Ember, Gruvbox, Pastel dark, Pastel light). Add a block + run design/make_favicons.py
core/theme.py            # loads and validates them (load_themes); the themes (picked in the sidebar, kept in ?theme=) as CSS variables +
                         # assets/style.css (static; called from app.py); card_key, cell_style. Streamlit's own
                         # canvas widgets (tables, switches) take the palette through its `theme.*` config options,
                         # set at runtime in the picker callback (unofficial, fine for personal use, may break on
                         # a Streamlit upgrade; check tables after one)
core/choice.py           # single_choice: a segmented control that can't be un-picked (pressing the selected one again)
assets/favicon-<theme>.png # the app icon per color theme (browser tab, sidebar logo, Home), drawn by design/make_favicons.py
core/pager.py            # first / prev / page number / next / last controls shared by Health and Matches
sources/base.py          # MatchSource / DaySource protocols
sources/faceit/          # adapter package: client.py (HTTP only), mapper.py (payload -> records),
                         # source.py (FaceitSource, implements MatchSource + EloSource)
sources/manual/          # package: row.py (DayRow), mapper.py (row -> DayRecord/WorkoutRecord),
                         # parsing.py (typed clock times), validation.py
sources/suunto/          # adapter package: client.py (HTTP, login, cached session key), totp.py, mapper.py
                         # (sleep / activity exports -> DayRecords, workouts -> WorkoutRecords), activities.py (activity
                         # ids -> endurance / strength), source.py (SuuntoSource, implements DaySource)
sources/leetify.py       # becomes a package like faceit/ and manual/ when built
                         # (every source gets its own folder)
analysis/correlate.py    # gaming_day, Factor list (FACTORS), factor_vs_stat, Pearson + plain-words sentence
analysis/daily_stats.py  # per-day stats for the stat dropdown (MATCH_STATS, Elo change)
analysis/lifestyle.py     # lifestyle score: scaling rules, WEIGHTS, lifestyle_scores() (F7)
analysis/day_detail.py   # day detail helpers: matches_on (gaming day), health_cards, day_from_points (chart click)
analysis/summary.py      # overall numbers + the stat cards shared by the Stats and Matches pages
analysis/body_stats.py   # Health "Body stats" cards: averages and changes of the Suunto numbers
analysis/levels.py       # good / ok / bad thresholds per metric: one table that colors cards and cells
analysis/maps.py         # map icons and names for the Matches page
analysis/format.py       # text formats shared by pages (duration_text: "45 min", "1.5 h")
assets/style.css         # minimal look on top of the theme: flat panels, muted accent colors on cards, fading messages (F12)
data/                    # SQLite file + local caches (gitignored)
design/                  # wireframes, database diagram
tests/
.env.example  requirements.txt  pyproject.toml (tool config)  .gitignore
.streamlit/config.toml   # app-wide dark theme (colors, fonts, radii); needs an app restart to change
```

### Pages (from `design/wireframe.pdf`)
- **Home** (landing page, default; F12): the logo, a one-line pitch, "Right now" cards (last match, win rate
  and ADR over the last 10 matches, whether today is logged) and a tile with a link to each page.
- **Analysis** (`views/stats.py`, was "Stats"; F12): a title row with the page's one date picker on the right
  (it applies to the cards and the graph); a "Your stats" card with the FACEIT-style stat cards (K/D, K/D/A,
  HS%, ...); below it one "Correlation graphs" card: its title, first the link summary (days compared, link,
  trust, the plain-words sentence; Link and Trust are colored: no link red, weak amber, moderate or stronger green;
  trust green from 95%, amber from 80%),
  then health-metric dropdown, performance-metric dropdown, then the chart
  (line over time by default, switch to scatter + trendline; the switch sits just above the chart). Clicking a day in the chart (either mode) opens a day
  detail section below it (that day's performance + health metric cards and a small per-match ADR bar graph,
  green won / rose lost, left to right in play order, score and map under each bar); the page scrolls
  to it on a click and it stays open until another day is clicked.
- **Health**: two tabs (F12), "Daily log" and "Body stats". Body stats: a period switch (7 / 30 / 90 days / All)
  and a card per Suunto number (sleep, sleep quality, deep sleep, REM, sleep heart rate, HRV, steps): the
  average, its change against the period before and a small area chart of the daily values (colored by the card's
  level, a dotted line at the average, hover shows the day and the value with two decimals), a colored icon before the
  label (red heart for heart rate) (`analysis/body_stats.py`). The period switch can't be un-picked (`core/choice.py`).
  Daily log: summary cards over the days on the page shown (so they follow "Days per page", the page and "Hide
  empty days") in two rows of three (days logged, avg sleep, avg mood,
  coffee days, workout time as minutes under an hour and hours with a decimal after, avg day score; sleep and mood are colored by their value), then a "Daily log" card: "Days per page" dropdown
  and "Hide empty days" checkbox (top right of the card), the editable table (one row per day, newest
  first, paged; page controls under it), the Save button and fading messages under that.
  Columns are the manual inputs (fall asleep, wake-up, sleep duration, coffee, workouts, mood, warm-up
  min). Suunto pre-fills what it can. Date stays first; all read-only columns (Sleep (h), "Sleep quality (%)" (Suunto only,
  empty for days without it) and "Day score") sit at the far right.
  - Times are typed as 24-hour text (`8:30`, `830`, `23:15`, `8h30`; see `sources/manual/parsing.py`).
    The date follows from the row's day: wake-up on it, fall asleep the latest earlier moment
    (03:00 + 11:00 on the 15th = 03:00-11:00 that day). Sleep (h) is read-only and fills in after Save.
  - Workouts are two columns (endurance min, strength min) that become one manual workout each. A 0 typed
    by hand is kept as a 0-minute manual workout (when no total is above 0), so it survives syncs that have
    no workout of that type (`workouts.minutes >= 0`, schema v3); a sync with one replaces it (Suunto wins).
    Only empty cells hand the day back to the sync. (A day with no workout shows 0 as the default, so
    typing 0 there changes nothing and a later sync fills it; changing a value to 0 keeps the manual 0.)
  - Coffee (Yes / No) and mood (Very bad .. Very good = 1..5) are dropdowns. What is not logged shows
    as its default (decided in F12): coffee No, mood Normal, warm-up and workouts 0; the day score uses
    the same defaults. A default is stored together with its row (decided after F12): Save also stores coffee,
    mood and warm-up as manual values (their defaults where empty) for every row it writes, and a Suunto sync
    does the same for every day it brings in (`DayFacade.fill_defaults`, `core/models.py` `MANUAL_DEFAULTS`);
    a row nothing happens to stays unsaved. A day with those stored reads as `merged`. Save still compares with the
    defaults shown, so an untouched row is not written.
    Clearing a cell that holds a value still hands it back to the sync. The required columns (Fall
    asleep, Wake up, Coffee, Mood, Warm-up) are marked with `*` in the header; the read-only Day column
    is dimmed. Do not set `required=True` on a SelectboxColumn: in Streamlit 1.68 it stops the mouse
    from picking an option.
  - The table is inside a form: Save writes only the fields that changed (those become manual; a
    later sync replaces the ones Suunto has a value for). Invalid input (mood 1..5, warm-up 0..240, a negative workout total, sleep > 16 h,
    a clock time skipped by the spring DST change) saves nothing and lists the problems. Only the workout
    totals you changed are validated and saved (that type's workouts are replaced, Suunto's too; the other type and
    stored "other" workouts stay untouched). Changing page or page size discards unsaved edits.
  - Do not try to recalculate Sleep (h) live while typing: the browser table keeps its first data, so it
    would have to be rebuilt on every change, which breaks editing other columns (tried, dropped).
  - "Saved" / "Nothing changed" fade out by themselves (`flash-*` keys + CSS); errors stay.
- **Matches**: the stat cards (same as the Stats page), then the match history in three layouts picked
  with a switch (F12, to try out; the one I like stays): Feed (one card per match, edge green for a win /
  rose for a loss, map icon, score, K/D/A, colored K/D, ADR, HS%, "Show more"), Table (page size picker "Matches per page" on the right, pager and "Showing 1-25 of N matches" under it; colored Result,
  K/D, ADR, HS%) and Maps (one card per map, colored by win rate). The sidebar "Refresh FACEIT"
  button (in `app.py`) fetches new matches and an Elo snapshot (`elo_snapshots` table).
- **Colors mean something** (F12): a number with a good / bad side is green (good), amber (ok) or rose
  (bad) by `analysis/levels.py` (the one table of thresholds): sleep, sleep quality, day score, workout
  time (per day), win rate, K/D, K/R, ADR, HS%, mood, in cards, day detail and table cells. Numbers
  without one (matches, Elo, coffee days, days logged) keep a neutral accent.
- No settings page for now.

`.env`: `FACEIT_API_KEY`, `FACEIT_NICKNAME`, `LEETIFY_API_KEY`, `STEAM64_ID`, `SUUNTO_ENABLED` (false by default; the sidebar
"Sync Suunto" button only exists when true), `SUUNTO_EMAIL`, `SUUNTO_PASSWORD`, `SUUNTO_TOTP_PART1`,
`SUUNTO_TOTP_PART2`, `SUUNTO_TOTP_XOR_KEY` (the wrapper's constants, kept out of git).
`requirements.txt`: streamlit, pandas, plotly, statsmodels, requests, python-dotenv.

## Development process (Scrum-like)

- Work is planned in `BACKLOG.md`: product backlog (features F1..), current sprint, planned sprints.
  Only features and sprints live there; the process rules are in this section. Product owner = me,
  Claude proposes and implements.
  That file replaces the old "build order"; the order of sources is still FACEIT → Suunto → Leetify → demos.
- One feature branch per feature (`feature/<name>`), merged to `main` via PR. Never push work straight to `main`,
  except small planning commits (BACKLOG.md / CLAUDE.md).
- Flow per feature: implement → commit locally (not pushed yet) → **I look at the work first** → when I say it is
  ready, push the branch → **Claude opens the PR only when I say so** → run `/review-opus <PR#>` on the open PR (an Opus subagent reviews it and the
  findings are posted on the PR)
  → I review them and tell Claude which to fix. Claude never decides on its own which findings to fix.
- **Commits stay local until I have checked the work, and history is tidy before it is pushed.** If I ask for a
  change to something just committed, **amend** that commit. If the change belongs to an earlier commit that is
  a few commits back, fix it there: `git commit --fixup=<sha>`, then `git rebase --autosquash <base>` (no
  interactive editor in this environment: run it with `GIT_SEQUENCE_EDITOR=true` so the todo list is taken
  as it is). Nobody else works on this repo, so rewriting the history of a feature branch is fine, also after
  it was pushed: then push with `git push --force-with-lease` (only the feature branch, never `main`).
  Once the PR is open, review fixes follow the next rule instead (one commit per finding).
- **Commit a feature in slices, not at the end.** While implementing, commit after each coherent layer,
  in build order: database shape / migration, then the facade and its rules, then the source mapping
  and client, then the sync / use case, then the UI, then docs. Each commit leaves Ruff, mypy and
  pytest green and has its tests with it. Never one big commit of the whole feature.
- **Each review fix gets its own commit**: one commit per finding (the message names it), never several
  findings squeezed into one commit, so each fix can be read and reverted on its own. Run Ruff, mypy and
  pytest before each of these commits, then push (these are plain commits on the open PR, not amends, so
  each finding's thread can point at its commit).
  Once a fix is pushed, resolve that finding's review thread on the PR (reply with the commit); threads for
  findings I decide not to fix are closed too, before merge.
- The PR ticks the feature's checkbox in `BACKLOG.md`, in any of its commits (not necessarily the last).
- Planning changes (reordering, new items, sprint goals) are small direct commits to `main`.
- **Definition of Done**: app runs (`streamlit run app.py`), Ruff + mypy strict + pytest green, no secrets
  or personal data in git, the security rules above respected, the code review run on the open PR, the README
  updated for any user-visible behavior change, the database diagram updated for any schema change, and the findings I selected fixed, before merge.

## Open questions

- More workout types beyond endurance / strength, and how Suunto activity types map to them.
- If it goes public: hosting target, hosted DB choice, auth provider.
- Whether to record opponent strength per match (five-stacks skew results).

## Code quality & tooling

- **Best practices first**: for every library and framework used (Streamlit, pandas, Plotly,
  requests, SQLite, ...), follow its current recommended practices and idioms. Check the docs
  when unsure; don't write generic or outdated patterns.
- **Type annotations on everything**: all function parameters and return types, class attributes,
  no implicit `Any`. Modern syntax (`X | None`, `list[int]`), so Python 3.11+.
- **Tools** (dev-only, config in `pyproject.toml`):
  - **Ruff**: linter + formatter (include the `ANN` rules so missing annotations are flagged).
  - **mypy** in `strict` mode: type checker that enforces the annotations (`pandas-stubs` for pandas).
  - **pytest**: tests.
- Run Ruff and mypy after each step, together with the app; fix findings, don't silence them
  without a reason noted in a comment.

## Working rules for this session

- **Never add attribution to commits or PRs**: no `Co-Authored-By` line, no "Generated with Claude Code"
  footer. Commit messages contain only the message itself.
- **Commit messages follow the Angular convention**
  ([guidelines](https://github.com/angular/angular/blob/22b96b9/CONTRIBUTING.md#-commit-message-guidelines)):
  `type(scope): summary`, type one of `feat`, `fix`, `docs`, `refactor`, `perf`, `test`, `build`, `ci`,
  `chore`; the scope is optional (e.g. `stats`, `db`, `faceit`); the summary is imperative present tense,
  lower case, no period at the end. An optional body explains what and why.
- **Keep replies short and to the point.** Say what was done, what's next, any question.
  Keep a brief file-by-file recap of what changed (one short line per file), since it helps me
  orient in the code. No restating the request, no long explanations or option lists unless I ask.
- Small steps, run the app after each one. Ask before adding a new dependency.
- Never commit `.env`, the SQLite file or cached API responses; add them to `.gitignore` first.
- Keep the security & future-deployment rules above in mind for every change, but don't build
  multi-user features until I say so.
- Don't call Suunto more than needed while developing; cache responses to a local JSON for testing.
- **Keep `design/database.md` (the database diagram) in sync with the schema.** Whenever the database
  structure changes (a table, a column, a constraint, a key, the schema version, or how fields are filled or
  merged), update the diagram and its notes in the same change as the migration in `core/db/schema.py`.
- **Keep `README.md` in sync with how the app behaves for the user.** The README is what someone reads to
  understand and use the app (what is stored and when, what a button or sync does, what a default or
  rule means, which settings exist). Whenever a change alters something the user would notice or has to
  know (saving, syncing, defaults, scoring, required inputs, settings, `.env` keys), update the README in
  the same change, in plain words. This file is for me and Claude; the README is for the user.
- **Keep this file and `BACKLOG.md` in sync with reality.** Whenever a decision, data shape, layout,
  dependency or plan changes, update the affected section here in the same change, so nothing
  contradicts the current direction. If a request conflicts with this file, point it out and
  update the file once I decide.

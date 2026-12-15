# Handoff: CS2 performance tracker (FACEIT × lifestyle)

Personal tool that pulls my FACEIT CS2 match stats, collects daily lifestyle data
(sleep, food, drinks, warm-up, later Suunto watch data) and graphs how each factor
relates to my performance, plus one combined "lifestyle score".

Planning doc (more detail, sources): https://claude.ai/artifact/T6k7GjAhHFdqZh8rcM78Zj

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
- Stats refresh on a **button press** (or on page open). Suunto pulled **at most once a day**.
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

@dataclass
class DayRecord:              # one row per calendar day
    day: date
    bedtime: datetime | None          # night BEFORE this day
    wake_time: datetime | None
    sleep_hours: float | None
    deep_sleep_min: float | None      # Suunto only
    rem_sleep_min: float | None       # Suunto only
    sleep_hr_avg: float | None        # Suunto only
    hrv_avg: float | None             # Suunto only
    recovery: float | None            # Suunto, 0..1
    steps: int | None                 # Suunto
    food: int | None                  # manual, 1..5
    drinks: int | None                # manual, 1..5 or a count (TBD)
    warmup_min: int | None            # manual, minutes of deathmatch before playing
    source: str                       # "manual" | "suunto" | "merged"
```

Manual entries must be able to override/fill gaps in Suunto values for the same day.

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
- Cache everything in SQLite; only fetch matches newer than the last stored one.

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
  - `/v1/sleepstages/export` → `{stage: AWAKE|REM|LIGHT|DEEP, duration}`
  - `/v1/recovery/export` → `{balance: 0..1, stressState: int}`
  - `/v1/activity/export` → `{hr, stepCount, energyConsumption (J)}`
- Workouts (optional, later): `GET /apiserver/v1/workouts` on the main host (`limit`, `offset`, `since`).

---

## Analysis

- **Daily stat** = that day's matches averaged, weighted by rounds played.
  Days without matches stay in the log but are left out of the graphs.
- **Stat dropdown**: ADR, K/D, K/R, HS%, win rate, Elo change, Leetify rating (when that source is on).
- **Per factor**: scatter (factor on x, daily stat on y) + OLS trendline + Pearson r and n (number of days)
  shown next to it.
- **Lifestyle score**: each factor scaled to 0–1, averaged into one number per day, plotted against
  the same stat. Scaling rules and weights are open questions.

## Suggested layout

```
tracker/
  app.py                 # Streamlit entry (overview + refresh button)
  pages/                 # 1_Daily_log.py, 2_Graphs.py, 3_Matches.py, 4_Settings.py
  core/models.py         # MatchRecord, DayRecord
  core/db.py             # SQLite schema + read/write
  sources/base.py        # MatchSource / DaySource protocols
  sources/faceit.py  sources/leetify.py  sources/suunto.py  sources/manual.py
  analysis/correlate.py
  tests/
  .env.example  requirements.txt  .gitignore
```

`.env`: `FACEIT_API_KEY`, `FACEIT_NICKNAME`, `LEETIFY_API_KEY`, `STEAM64_ID`, `SUUNTO_EMAIL`, `SUUNTO_PASSWORD`.
`requirements.txt`: streamlit, pandas, plotly, statsmodels, requests, python-dotenv.

## Build order

1. FACEIT source + SQLite + refresh button, daily log form, one graph (hours slept vs ADR).
2. Stat dropdown, the other manual factors, lifestyle score.
3. Suunto source (sleep first), merged with manual entries.
4. Leetify source + FACEIT/Leetify switch with fallback.
5. FACEIT demos (after Downloads API approval): fetch → demoparser2 → KAST + own rating.

## Open questions

- Final 3–4 manual daily inputs, and how food and drinks are rated.
- How each factor maps to 0–1 for the lifestyle score; weights or not.
- Whether to record opponent strength per match (five-stacks skew results).

## Working rules for this session

- Small steps, run the app after each one. Ask before adding a new dependency.
- Never commit `.env` or the SQLite file; add them to `.gitignore` first.
- Don't call Suunto more than needed while developing; cache responses to a local JSON for testing.

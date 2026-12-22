# CSPerfTracker

Tracks how lifestyle (sleep, coffee, mood, warm-up, workouts) relates to CS2 performance.
It pulls FACEIT match stats, collects a daily log, and graphs each factor against a
performance stat, plus one combined lifestyle score.

> **Status: early development.** Project skeleton only; nothing is usable yet.
> Progress is tracked in [BACKLOG.md](BACKLOG.md).

## Features (planned)

- FACEIT match stats (Leetify and demo-based ratings later)
- Manual daily log: sleep times, coffee, mood, warm-up minutes, workouts
- Optional Suunto watch import for sleep and workouts (own account only, off by default)
- Correlation charts (line or scatter with trendline, Pearson r) and a lifestyle score

## Lifestyle score

One number per day, 0 to 1, that combines the daily factors. It uses only the logged inputs
(never performance data), so a day has the same score for every stat.

Each factor is scaled to 0..1, then combined with a weighted average:

| Factor | Scaling to 0..1 | Weight |
|---|---|---|
| Sleep (h) | 1.0 for 7-9 h; falls linearly to 0 at 4 h; falls gently to 0.5 at 12 h | 0.17 |
| Fall asleep time | regularity: `max(0, 1 - d / 2 h)`, d = distance from your usual time | 0.17 |
| Wake-up time | regularity, same formula | 0.17 |
| Mood (1-5) | `(mood - 1) / 4` | 0.17 |
| Warm-up (min) | min-max over your history (shortest = 0, longest = 1); empty = 0 min | 0.17 |
| Coffee | yes = 1, no = 0 (treated as good, fixed) | 0.07 |
| Endurance (min) | min-max over the days with more than 0 min | 0.04 |
| Strength (min) | min-max over the days with more than 0 min | 0.04 |

The weights add up to 1: `5 x 0.17 + 0.07 + 2 x 0.04 = 1`.

```
score = sum(weight_i * scaled_i) / sum(weight_i)      # over the factors that count that day
```

- **Usual time** = median of the previous 14 days, needing at least 7 logged days in that window.
  A day without a baseline gets no score.
- **Rest days:** a workout type with 0 minutes is left out of the average, so the other weights are
  rescaled to add up to 1. Resting does not lower the score.
- **Required inputs:** sleep, fall asleep time, wake-up time, coffee, mood and warm-up. A day missing
  sleep or a time has no score. Coffee, mood and warm-up are still required, but they have defaults that
  count as if they were entered: coffee no, mood normal (3), warm-up 0 minutes. An empty workout counts
  as 0 minutes (a rest day).
- **Known limitation:** timing is measured on a clock that wraps at noon (fall asleep) and at midnight
  (wake-up). If your usual fall asleep time drifts to around 11:00, falling asleep at 12:30 counts as
  about 22 h away and scores 0, although it is 1.5 h away. Wake-up times near midnight have the same
  problem. This only matters for sleep times near those points, so it is accepted for now.
- **Min-max with one distinct value** so far scores 0.5.
- **Sleep range:** 7 h or more is the AASM/SRS consensus for adults; the 4 h and 12 h ends are chosen
  by the project, not taken from research. Regular timing predicted lower mortality than sleep
  duration in a large observational study (UK Biobank); the 14-day window and the 2 h limit are also
  chosen by the project.
- Weights are constants in one place and can be changed. Suunto extras (HRV, deep/REM, steps, ...) are
  not part of the score.

## Color themes

Pick a theme in the sidebar ("Color theme"): Hot pink, Midnight, Ember, Gruvbox, Pastel dark or Pastel
light. **The app remembers your last pick** (stored in the database next to your other data, per
user), so it opens in that theme next time, also in another browser or after a restart. An address
with `?theme=<name>` (for example `?theme=Midnight`) wins over the saved pick for that visit and does
not change it; picking a theme in the sidebar saves it again.

The themes are defined in `assets/themes.toml`. To add one, copy a block there, change the name and
colors, and run `PYTHONPATH=. python design/make_favicons.py` to draw its app icon.

## Defaults in the daily log

Coffee, mood and warm-up are things only you can tell (a watch can't), so an empty cell shows a
default instead of nothing: **coffee No, mood Normal, warm-up 0 minutes**. Workouts default to 0
(a rest day). The same defaults are used by the day score, the graphs and the summary cards, so an
unlogged day counts as "no coffee, normal mood, no warm-up, no workout".

When the defaults are written to the database:

- **Saving a row** stores coffee, mood and warm-up for it too: the value you entered, or the default
  where the cell was empty. A field you cleared in the same save stays cleared (and goes back to
  Suunto, which has nothing for it, so it reads as the default again).
- **A Suunto sync** stores the defaults for every day it brings in (days with sleep, steps or
  workouts), unless you already entered a value: yours is never overwritten. **Sync everything**
  therefore stores them for your whole Suunto history at once.
- **A row nothing happens to** is not written. A day you never touched and that has no watch data
  stays empty, and "Hide empty days" hides it (a day holding only defaults counts as empty).
- Stored defaults count as values you entered, so a synced day shows up as *merged* (Suunto's
  values plus yours). Workouts are not stored as 0: no workout simply means a rest day.
- **Coffee days** on the Health page counts over the logged days: a logged day with no coffee value
  counts as No.

## Setup

Requires Python 3.11+.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt    # add requirements-dev.txt for dev tools
cp .env.example .env               # then fill in your keys
streamlit run app.py
```

Configuration is read from environment variables / `.env` only. Never commit `.env`.

| Variable | Purpose |
|---|---|
| `FACEIT_API_KEY`, `FACEIT_NICKNAME` | FACEIT Data API access and the player to track |
| `LEETIFY_API_KEY`, `STEAM64_ID` | Leetify (optional, later) |
| `SUUNTO_ENABLED`, `SUUNTO_EMAIL`, `SUUNTO_PASSWORD`, `SUUNTO_TOTP_*` | Suunto sync (experimental, off by default, see below) |
| `DB_PATH`, `USER_ID` | Optional: SQLite file (default `data/csperftracker.sqlite`) and user id (default `local`) |

## Experimental features

### Suunto sleep sync

Fills fall asleep time, wake-up time and sleep extras (deep and REM minutes, average heart rate,
HRV, Suunto's sleep quality) from your Suunto watch data, so you don't type them in.

**Experimental, for personal use only.** It talks to the private backend the Suunto app uses, not an
official API. It can break whenever Suunto changes something, it may be against Suunto's terms, and it
only works with your own account. It is off by default and is not meant to be offered to other users.
If Suunto ever grants official API access, this adapter is the one part to swap out.

To turn it on, set in `.env`:

- `SUUNTO_ENABLED=true`
- `SUUNTO_EMAIL` and `SUUNTO_PASSWORD`: your own Suunto login. They are only sent to Suunto at login.
- `SUUNTO_TOTP_PART1`, `SUUNTO_TOTP_PART2`, `SUUNTO_TOTP_XOR_KEY`: the three constants from
  `src/otp/index.ts` in [Marius-Ar/suunto-api-wrapper](https://github.com/Marius-Ar/suunto-api-wrapper),
  which this adapter is ported from. They are not stored in this repository.

Then press **Sync Suunto** in the sidebar. The first sync reads your whole history; after that it
runs at most once a day and re-reads the last 7 days each time (a night can reach Suunto days after
it happened, and a sleep can still grow), plus any day since your first Suunto day that is missing
fall asleep or wake-up, so a day you cleared is refilled. **Sync everything** re-reads the whole
history; it ignores the once-a-day limit, so use it sparingly. **Suunto's values win**: a sync replaces what you typed for the fields Suunto
has a value for (fall asleep, wake-up and the sleep extras), so type those by hand only for days
without watch data. Coffee, mood and warm-up are never overwritten (a sync only stores their defaults where they are empty, see "Defaults in the daily log"). The session key is cached in `data/` (gitignored).
Workouts come with the sync too: running, cycling, hiking, walking, swimming and similar count as
endurance, gym and the generic Indoor mode as strength (the list is in `sources/suunto/activities.py`). Every other
activity is saved too but not counted, and the sync tells you which; to count one, add it to the list
and restart the app (no new sync needed). A day's synced workouts of a type replace the ones you typed
for that type; the other type keeps yours. Steps, deep/REM sleep, sleep heart rate and HRV are stored too
and can be graphed on the Stats page (they are not in the Health table or the score). The first sync after
this update re-reads the whole history once, so nothing is left out.

## Development

```bash
pip install -r requirements-dev.txt
ruff check . && ruff format .
mypy .
pytest
```

Workflow: one feature branch per feature, merged to `main` via PR. See
[BACKLOG.md](BACKLOG.md) for the plan and Definition of Done, and [CLAUDE.md](CLAUDE.md) for
design decisions, data shapes and source details.

## Layout

```
app.py        entry point / router
views/        one file per page (stats, health, matches)
core/         config, data models, storage (generic repository + facades)
sources/      one adapter per data source (FACEIT, Leetify, Suunto, manual)
analysis/     correlation and lifestyle score
tests/
```

## Privacy

Sleep, mood and workout data is personal. Everything is stored locally in SQLite under `data/`,
which is gitignored.

## License

[MIT](LICENSE)

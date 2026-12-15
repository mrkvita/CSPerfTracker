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
| `SUUNTO_EMAIL`, `SUUNTO_PASSWORD` | Suunto import (optional, own account only) |
| `DB_PATH`, `USER_ID` | Optional: SQLite file (default `data/csperftracker.sqlite`) and user id (default `local`) |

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

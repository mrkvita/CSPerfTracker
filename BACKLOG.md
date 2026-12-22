# Backlog & sprints

Process, review flow and Definition of Done: see "Development process" in `CLAUDE.md`.

## Current sprint

**Sprint 3: F5 + F6.** Goal: the full Stats page.

## Product backlog (priority order)

- [x] **F1 Foundation**: config module, DB layer with `user_id`, tooling working.
  Done when: tests pass, DB reads/writes MatchRecord, DayRecord, WorkoutRecord.
- [x] **F2 FACEIT matches**: fetch, cache, incremental refresh, Elo snapshot, Matches page.
  Done when: refresh button fills the match tables.
- [x] **F3 Daily log**: Health page, editable table, validated manual input.
  Done when: a day can be entered and persists.
- [x] **F4 First insight**: round-weighted daily stat, hours slept vs ADR scatter + trendline, the link in plain words with a trust score.
  Done when: first real graph from my data.
- [x] **F5 Stats page**: stat cards, stat and factor dropdowns, date range, line/scatter switch, all manual factors.
  Done when: every manual factor can be graphed against every stat.
- [x] **F6 Day detail**: clicking a day in the chart opens its detail section.
  Done when: matches the wireframe.
- [x] **F7 Lifestyle score**: scaling rules, weights, graph.
  Rules decided (see "Analysis" in `CLAUDE.md`, formulas in `README.md`). To build: scoring module in
  `analysis/`, "Lifestyle score" entry in the health-metric dropdown, read-only "Day score" column in the
  Health table (read-only columns moved to the far right), tests for each scaling rule.
  Done when: the score graphs against every stat and the Health table shows it per day.
- [x] **F8 Suunto sleep**: login, TOTP with unit test, cached sleep data, merge rule.
  Done when: Health form pre-fills sleep; Suunto's values override manual ones (decided on PR #8).
- [x] **F9 Suunto workouts**: activity mapping, merge rule, extra factors (HRV, deep/REM, steps; recovery has no data).
  Done when: workouts pre-filled, Suunto wins over manual per type (decided in F9).
- [ ] **F10 Leetify**: FACEIT/Leetify switch with FACEIT fallback.
  Done when: rating available as a stat.
- [ ] **F11 Demos**: depends on FACEIT Downloads API approval.
  Done when: KAST and own rating available.

- [ ] **F12 Polish**: a standing item for minor changes and UI updates (layout, styling, wording, small
  fixes), done on the long-lived branch `feature/ui-polish`. Each change is its own small commit.
  Anything bigger than a small tweak becomes its own feature.
  So far: required inputs with defaults (stored with a saved or synced row), colors by value level, six
  color themes from `assets/themes.toml` (the last pick is remembered per user), Matches layouts with map
  icons, Home page, Body stats tab, one date picker, shared pager.
  Done when: I say the batch is ready; then the PR is opened, reviewed and merged as usual, and the next
  batch starts from a fresh `feature/ui-polish`.

- [ ] **F13 Other health data sources** (idea, to explore): manual logging won't scale to other users, so
  sleep, steps and workouts should come from their own watch or app. Candidates: Strava, Garmin, Fitbit
  (official APIs, the user clicks "Connect" once), an aggregator such as Terra or Junction (many brands
  through one API, usually paid), Apple Health / Android Health Connect (vendor neutral, but they live on
  the phone, so they need a companion app; Google's old Fit web API is being shut down). Each source
  would be one more `DaySource` adapter (fills the same `DayRecord` / `WorkoutRecord` shapes), connected
  by official OAuth, never by collecting passwords. Needs the login / per-user work first.
  Done when: decided which source(s) to support, with a first adapter working.
- [ ] **F14 Small screens**: the layout on narrow windows and phones (for example eight stat cards in one
  row truncate their values below about 1000 px; two rows of four would fix that). Own branch.
  Done when: every page is readable at phone width.

## Planned sprints

- Sprint 1: F1 + F2. Real FACEIT matches in the app.
- Sprint 2: F3 + F4. First end-to-end insight.
- Sprint 3: F5 + F6. Full Stats page.
- Sprint 4: F7, then Suunto (F8, F9) and Leetify (F10) in the order I prefer.

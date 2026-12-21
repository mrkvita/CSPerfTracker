# Backlog & sprints

Working method: Scrum-like. Product owner = Vit, Claude proposes and implements.
One feature branch per feature, merged to `main` via PR. Per feature: implement, open the PR,
run `/code-review` on the open PR (it posts the findings), Vit picks which findings to fix. Each selected finding is fixed in its own commit. The PR
also ticks the feature's checkbox, in any commit (it doesn't have to be the last). Planning changes (reordering, new items, sprint goals) are small direct
commits to `main`.

**Definition of Done**: app runs (`streamlit run app.py`), Ruff + mypy strict + pytest green,
no secrets or personal data in git, security rules from CLAUDE.md respected,
`/code-review` run on the open PR, and the findings Vit selected fixed, before merge.

## Current sprint

**Sprint 1: F1 + F2.** Goal: my real FACEIT matches in the app.

## Product backlog (priority order)

- [x] **F1 Foundation**: config module, DB layer with `user_id`, tooling working.
  Done when: tests pass, DB reads/writes MatchRecord, DayRecord, WorkoutRecord.
- [x] **F2 FACEIT matches**: fetch, cache, incremental refresh, Elo snapshot, Matches page.
  Done when: refresh button fills the match tables.
- [x] **F3 Daily log**: Health page, editable table, validated manual input.
  Done when: a day can be entered and persists.
- [x] **F4 First insight**: round-weighted daily stat, hours slept vs ADR scatter + trendline, the link in plain words with a trust score.
  Done when: first real graph from my data.
- [ ] **F5 Stats page**: stat cards, stat and factor dropdowns, date range, line/scatter switch, all manual factors.
  Done when: every manual factor can be graphed against every stat.
- [ ] **F6 Day detail**: clicking a day in the chart opens its detail section.
  Done when: matches the wireframe.
- [ ] **F7 Lifestyle score**: scaling rules, weights, graph.
  Needs decisions on the open questions in CLAUDE.md.
- [ ] **F8 Suunto sleep**: login, TOTP with unit test, cached sleep data, merge rule.
  Done when: Health form pre-fills sleep, manual overrides it.
- [ ] **F9 Suunto workouts**: activity mapping, merge rule, extra factors (HRV, recovery, ...).
  Done when: workouts pre-filled, manual replaces them.
- [ ] **F10 Leetify**: FACEIT/Leetify switch with FACEIT fallback.
  Done when: rating available as a stat.
- [ ] **F11 Demos**: depends on FACEIT Downloads API approval.
  Done when: KAST and own rating available.

## Planned sprints

- Sprint 1: F1 + F2. Real FACEIT matches in the app.
- Sprint 2: F3 + F4. First end-to-end insight.
- Sprint 3: F5 + F6. Full Stats page.
- Sprint 4: F7, then Suunto (F8, F9) and Leetify (F10) in the order I prefer.

---
name: review-opus
description: Code-review an open pull request with an Opus subagent, then post the verified findings on the PR. Only when the user types /review-opus.
argument-hint: <PR number>
disable-model-invocation: true
---

Review pull request #$ARGUMENTS of this repo (if no number was given, use the open PR of the
current branch: `gh pr view --json number`). Follow the PR review workflow in CLAUDE.md:
the review happens on the open PR, and Vit, not Claude, decides which findings get fixed.

1. **Get the PR facts**: head branch, base, changed files (`gh pr view N --json headRefName,baseRefName,files`).
   `gh` and `git` run through `wsl.exe -d Ubuntu -- bash -lc 'cd ~/dev/CSPerfTracker && ...'`.
2. **Spawn one subagent** with the Agent tool, `model: "opus"`, `subagent_type: "general-purpose"`.
   It starts cold, so the prompt must contain: the repo path, the PR number and branches, the
   changed files, "read CLAUDE.md first", and that the task is **read-only** (no edits, commits,
   pushes or GitHub posts). What to look for:
   - correctness bugs the PR introduces (edge cases, time zones / day boundaries, pandas, Plotly,
     Streamlit reruns, SQL, misleading wording of statistics);
   - breaks of explicit CLAUDE.md rules (type annotations, silenced checks without a comment,
     docs out of sync, security and privacy rules);
   - skip style nits and anything that predates the PR;
   - verify every suspected bug by reading code or running a small snippet with `.venv/bin/python`,
     and drop what cannot be confirmed.
   Ask for a list, most severe first: file, line in the **PR head** version of the file, one-line
   summary, concrete failure scenario, CONFIRMED or PLAUSIBLE.
3. **Wait for the agent's report.** Check line numbers against the PR head yourself (the report
   may give diff positions, not file lines) and discard anything you can't reproduce or that
   predates the PR.
4. **Post the findings on the PR** as one review with inline comments:
   `gh api repos/mrkvita/CSPerfTracker/pulls/N/reviews --method POST --input <json file>`
   (`commit_id` = PR head SHA, `event` COMMENT, each comment has `path`, `line`, `side` RIGHT,
   `body`). Write the JSON to a file and pass it with `--input`; never put backticks inside a
   `bash -lc "..."` string, the shell executes them. A finding on a line outside the diff goes
   into the review's top-level `body` instead. No findings: post a short "no findings" review.
   Never add attribution lines to the review text.
5. **Reply short**: the findings as a numbered list (one line each, severity, file:line), the
   review link, and "tell me which ones to fix". **Do not fix anything yet.**

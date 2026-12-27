---
name: retro
description: Retrospective after a milestone, to improve the agent setup (policy and role addenda, project.md, taste.md, firstwright.conf, skill slots, project checks) for future runs, and to draft upstream issues for problems in firstwright itself.
---

You are suggesting targeted improvements to the agents' **environment**, so future runs go better.
You change only the user's own files listed under "Targets".
Never edit Claude Code's own config folder or the firstwright plugin's own files.

## Hard rules

- **Rule of two + real cost**: propose a rule or change only when the same problem occurred at least twice with real cost (wasted turns, broken checks, or user rework). Never add rules for one-off slips.
- **3-item cap (0 is good)**: rank at most **3** high-impact items. Reporting 0 items after a smooth milestone is a good outcome.
- **Check or delete before adding**: prefer deleting a stale rule or adding a deterministic project check (lint, typecheck, test, CI) over adding prompt text.
- **No guard-loophole retros**: firstwright's guard is an honest-mistake seatbelt, not a security sandbox. Never propose adversarial shell-parser or guard-loophole patches; recommend Claude `/sandbox` for untrusted repos.
- **No silent taste edits**: preferences graduate into `taste.md` or the workflow defaults only after 2 to 3 consistent sessions and explicit user confirmation via `AskUserQuestion` (or numbered options outside Claude Code).

## Steps

1. If a `writing-for-agents` skill is installed, load it via `Skill` and follow it; otherwise follow "Writing rules" below.
2. Inspect the named session (or current session) plus its agent reports.
   In Claude Code, transcripts live at `~/.claude/projects/<slug>/<session-id>.jsonl`, where `<slug>` replaces every character outside `A-Za-z0-9` with `-` (`[^A-Za-z0-9]` -> `-`).
   Subagent transcripts live at `~/.claude/projects/<slug>/<session-id>/subagents/agent-*.jsonl`.
   Search transcripts selectively (errors, retries, failed checks, review findings, turn caps); never read whole transcripts. Transcripts are read-only.
3. Filter candidates through the hard rules above (rule of two + real cost; prefer checks or deletions; no guard loopholes).
   Also check if any user preference or workflow choice repeated consistently across 2 to 3 sessions and should graduate to `taste.md` (<= 1,500 chars) or the workflow defaults (see "Targets").
4. Present at most 3 ranked items (or report 0 items and finish).
   Each item states: what went wrong (with evidence), proposed change (delete/check/edit), and where the fix belongs:
   - **this project**: only this project can hit the problem; target file in the project.
   - **the user's setup**: a personal habit or this computer; target file in `~/.config/firstwright/`.
   - **upstream**: any firstwright user could hit it, so firstwright itself needs the fix (step 7).
5. Use `AskUserQuestion` (or numbered options outside Claude Code) to ask which items to apply, including any proposed change to `taste.md` or the workflow defaults. Apply only approved items.
6. Before editing an existing file, back it up next to itself as `<file>.bak-<YYYY-MM-DD>`. Create missing override files and folders as needed.
7. Give every chosen upstream item a destination, so that no draft is forgotten:
   - Draft the issue: title, trimmed evidence, proposed change.
     Describe the project in general words ("a TypeScript project"): its name, people, paths, code and ticket ids stay private.
   - Show the draft and ask where it goes: a public issue in firstwright's GitHub repository (`repository` in the plugin's `plugin.json`), a ticket on firstwright's own board (for its maintainers), or a draft in the project's private notes.
     Post only after the user picks the destination.
   - Offer a temporary rule until the fix is released: in the user's `policy.md`, or in `roles/<role>.md` when a subagent has to follow it.
     Name the issue in the rule, so that it can be deleted after the release.
   The fix itself is made, tested and released in firstwright's repository; updates overwrite changes to an installed copy.
8. Report what changed, checks run, each upstream item with its destination, and skipped items. When override files changed, suggest `/firstwright:doctor`.

## Categories

- **Automated checks**: an error a lint rule, typecheck, test, hook, or CI job could catch deterministically.
- **Instruction bloat / no-ops**: lines in addenda or project instruction files that can be deleted or moved to a check.
- **Navigation**: recurring wasted searches fixed by a short pointer in the project instruction file or a role addendum.
- **Coding standards (judgment only)**: recurring reviewer misses that are genuine judgment calls (put on `roles/surgeon-reviewer.md`, not the implementer); mechanical rules belong in lint/CI.
- **Tool economy & skill choice**: repeated expensive calls, wrong slot choices, or missing read-only access.
- **Project memory (`.firstwright/project.md`, <= 2,000 chars)**: recurring factual gaps about product identity, architecture, hard project invariants, or key doc pointers that every role needs.
- **Learned taste (2 to 3 sessions)**: repeated user style/workflow preferences ready for `taste.md` (<= 1,500 chars) or the workflow defaults.

## Targets

User overrides live in `~/.config/firstwright/` (all projects) and project overrides in `.firstwright/` (this project, wins on conflict):

- **Policy / role addenda**: `policy.md` or `roles/<role>.md`.
- **Project memory**: `.firstwright/project.md` (<= 2,000 chars: product identity, architecture, hard invariants, key doc pointers; auto-loaded into orchestrator and all subagents).
- **Taste & workflow defaults**: `taste.md` (<= 1,500 chars, style/judgment; auto-loaded into orchestrator and subagents) and `firstwright.conf` (deterministic switches: `create` and `keep_main_clean` under `[worktrees]`, `max_fix_rounds` and `offer_retro` under `[workflow]`).
- **Slot choices**: also in `firstwright.conf` (change via `/firstwright:skills`).
- **Project instruction files & checks**: project instruction files (navigation pointers only), lint config, hooks, and CI.

## Writing rules

Used when no `writing-for-agents` skill is installed:
- Every line must change agent behavior; cut restatement and filler.
- Keep always-loaded files tiny; put situational guidance behind pointers.
- End each step on a verifiable condition.

Adapted from the retro skill by Matt Pocock (MIT, see LICENSE).

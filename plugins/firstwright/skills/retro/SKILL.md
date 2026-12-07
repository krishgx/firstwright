---
name: retro
description: Retrospective after a milestone, to improve the agent setup (policy and role addenda, skill slots, project instruction files, checks) for future runs, and to draft upstream issues for problems in firstwright itself.
---

You are suggesting improvements to the agents' **environment**, so future runs go better.
You change only the user's own files listed under "Targets".
You never edit Claude Code's own config folder (its settings, agents, skills and plugins) and never edit the firstwright plugin's own files.

## Steps

1. If a `writing-for-agents` skill is installed, call the Skill tool for it and follow it for every change you propose or make.
   If it is not installed, say so in one line and follow "Writing rules" below instead.
2. Read the session the user names, or the current one by default, plus its agent reports.
   In Claude Code, transcripts are at `~/.claude/projects/<slug>/<session-id>.jsonl`, where the slug is the project path with every `/` replaced by `-`.
   Its subagent transcripts are at `~/.claude/projects/<slug>/<session-id>/subagents/agent-*.jsonl`.
   Read them with targeted searches (errors, retries, failed checks, review findings, long tool outputs), not whole.
   These transcripts are read only.
3. Find candidates in the categories below, each backed by evidence from a transcript.
4. Show one ranked list, most impact first.
   Each item gives: what went wrong (with the transcript evidence), the proposed change, and the target (a file from "Targets", or "upstream issue").
5. Ask the user which items to apply, and apply only those.
6. Before changing an existing file, copy it next to itself as `<file>.bak-<YYYY-MM-DD>`.
   Create a missing override file and its folder when needed.
7. For each chosen upstream item, show the drafted issue (see "Upstream issues") for the user to file; do not file it yourself unless the user asks.
8. Report what changed, the checks you ran with their results, the issues drafted, and the items left unapplied.
   When override files changed, suggest running `/firstwright:doctor` to confirm the overrides load.

## Categories

- **Navigation**: the agent took long to find a file or fact, or missed a hidden link between files.
  A navigation pointer in a project instruction file or a role addendum may fix it.
- **Automated checks**: an error a lint rule, type check, test or hook could have caught.
  Read the project's own check scripts and CI first: a check that exists but is unwired or broken is the finding.
  A repo with no guardrail (no pre-commit hook and no CI job running lint, typecheck and tests) is itself a finding.
- **Coding standards**: the reviewer missed a mistake.
  Classify it first: a **mechanical** violation (a fixed pattern, a banned API, an import shape, a file location) gets a deterministic check in the project's lint or CI, or an upstream issue when only the firstwright guard could enforce it.
  Only judgement calls become a reviewer rule in the reviewer's role addendum (`roles/surgeon-reviewer.md`) or the project's standards file.
- **Instruction-file bloat**: rules in a policy addendum, role addendum or project instruction file that belong in a check, a skill or the reviewer instead.
- **Tool economy**: an expensive tool call, a re-read file, a check run more often than the policy allows, or a token-heavy CLI or MCP output.
- **No-ops**: lines in an addendum or instruction file that change nothing about how the agent behaves.
- **Skill choice**: an agent loaded a skill that did not fit, or lacked one that would have helped; the fix is a different slot choice.
- **Information access**: a crucial fact the agent could not reach (server logs, read-only access to a service).

## Targets

firstwright reads overrides from two folders: the user folder `~/.config/firstwright/` (every project) and the project folder `.firstwright/` (this project only).
Put a change in the project folder when it is about this project, and in the user folder when it holds everywhere.

- **Policy addenda**: `policy.md` in either folder, added to the orchestration policy at session start.
- **Role addenda**: `roles/<role>.md` in either folder, given to one agent when it starts; `<role>` is the agent's short name, such as `roles/fullstack-developer.md`.
- **Slot choices**: `skills.json` in either folder, which picks the skills each agent loads (the project file wins per slot).
  Change it with `/firstwright:skills`, never by hand.
- **Project instruction files**: the project's CLAUDE.md or AGENTS.md, used sparingly, mostly for navigation pointers.
- **Project checks**: the project's lint config, hooks and CI.

## Upstream issues

A problem in firstwright itself (an agent's base instructions, the guard, the base policy, a workflow skill, a hook or script) is not fixed locally.
Draft an issue for the firstwright repository instead, with:
- **Title**: the problem in one line.
- **What happened**: the evidence, with transcript excerpts trimmed of private content (paths, names, secrets, client code).
- **Proposed change**: what to change and where in the plugin.
- **Workaround**: the override that covers it until a fix ships, if any, and apply it only if the user chose it.

## Implementer and reviewer

The implementing agent carries the most context pressure: it explores, writes code and debugs.
The reviewer gets only a diff, so it has room to spare.
Put coding standards on the reviewer, not on the implementer.

## Writing rules

Used only when no `writing-for-agents` skill is installed.
- Every line must change what the agent does; cut restatement and filler.
- Put each rule where it fires: always-loaded files hold only what every run needs, and the rest goes behind a pointer whose wording says when to reach it.
- Keep a concept's rule, reason and caveats together under one heading.
- End each step on a condition the agent can check, so it can tell done from not done.

Adapted from the retro skill by Matt Pocock (MIT, see LICENSE).

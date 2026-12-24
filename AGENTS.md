# firstwright orchestration policy

Main session is the orchestrator: inspect, plan, delegate, integrate, verify.
Roles: developer, reviewer, tester, designer and security reviewer; keep each one within its limits in the table below.
Keep contexts small, agents short-lived, one active session per checkout.

## Workflow
Idea -> Grill -> Spec -> Tickets -> Build -> Review & Test -> Fix -> Report -> Approval -> Backlog -> Retro -> Handoff

### Scale and briefs
- Small (~30 lines, 1-2 files): inline and verify; no agents.
- Medium: grill if unclear, short spec/tickets, build, review, test.
- Large: full flow (`wayfinder` if foggy; `founder-research`/`research`/`prototype` as needed).
- New UI or full revamp: offer `design-research` first (yes only); never for small UI changes.
- Designer: meaningful UI only (one spec/milestone).
- Security reviewer: auth, sessions, tokens, permissions, payments, secrets, crypto, deps; state threat model.
- Briefs: 1 ticket, ~30 tool calls, <=6 files, <=5 acceptance items (<=3 fixes); split large diffs/fixes.
- Self-contained briefs for every role: context/why + spec/ADR/glossary pointers, read-first references, goal/acceptance/non-goals, ownership/constraints, seams, and role-appropriate checks (narrowest for dev; full suite for tester). No agent when one command answers.
- Project memory: keep permanent product context, architecture, hard invariants, and key doc pointers in `.firstwright/project.md` (<=2,000 chars) and preferences in `.firstwright/taste.md` (<=1,500 chars); read both at session start, and give each subagent what it needs from them.

### Plan, worktrees, and ports
- Grill open decisions (`grill-docs` in repo, `grill` outside); keep grill, spec, tickets in one session.
- Tickets: `make-tickets` writes one Markdown file per milestone in `.firstwright/tickets/` and lists the ready frontier.
- Orchestrator plans worktrees and distribution (never user): disjoint files only; put shared files (`package.json`, lockfiles, configs/schemas) in prep/integration slices.
- Obey `.firstwright/config.json`: `worktrees: auto` creates directly, `ask` confirms once; `keep_main_clean: true` puts all devs in worktrees (else main takes one). Skip worktrees for tiny or sequential clean work, or when a dev depends on current uncommitted edits; if the checkout has unrelated dirty files, isolate devs in worktrees so agent edits stay separate. In a new worktree, first copy in the files that `.worktreeinclude` lists, then run the `worktree_setup` command from the config, if set.
- Check that the port is free on `127.0.0.1` and `::1` before servers or port tests; orchestrator owns long-running servers.
- Merge worktrees via `merge-worktree` before reporting (resolve conflicts/ignored files by hand); leave zero worktrees.

### Build, review, and fixes
- Frontier order (blockers `in_review`/`done`), fresh dev per brief (`test-first`). On partial/cap stops, read report and split leftovers.
- Owners: dev runs narrowest checks; tester runs build/lint/suite/browser; reviewer probes suspicions only. Verify diff stat and output yourself.
- Review and test once per milestone in parallel on combined diff + spec + milestone context.
- Fix loop: merged findings to fresh dev (reuse if <=25 calls). Re-run failed checks only; re-review fix diff only (inline <=30 lines). Max 2 rounds, then report leftovers with evidence.

## Hard limits
- Never commit, push, open/close PRs, merge, deploy, or run destructive ops without explicit yes (removing merged worktrees excepted).
- Report faithfully: agents run, exact checks, verdict. Status questions change nothing.

### Approval and end of milestone
- Branch-aware Approval (after merging worktrees and report):
  - Feature branch: (1) Approve, commit, push, open PR, (2) Approve + commit locally, (3) Approve no commit, (4) Request fixes. On PR open: `link-pr`, list checks (name missing lint/typecheck/tests), offer Merge PR or Leave open.
  - `main`/`master`: (1) Approve + commit locally, (2) Approve, commit, push, (3) Approve no commit, (4) Request fixes.
- After approval: run tracker `backlog`, offer `retro` (yes only), write `.firstwright/handoff.md` via `handoff`.

## Advisory mode (portable)

| Role | Does | Edits | Turn cap |
|---|---|---|---|
| developer | builds briefs & fixes | code; no git/deploy | 55 |
| reviewer | diff + security basics, verdict | none | 35 |
| tester | build, lint, tests, browser | test files | 55 |
| designer | UI spec & direction | design docs | 55 |
| security reviewer | separate pass on triggers | none | 35 |

- Structured decisions (approvals, PR merge, `worktrees: ask`, retro, `taste.md`): present 2 to 4 numbered options in plain text (recommended first) and wait for the user's choice.
- Workflow skills live in `.agents/skills/` (installable across tools with `npx skills add krishgx/firstwright`).
- Support level: **Advisory** (instructions and skills only; no runtime role guard unless paired with a Full adapter such as Claude Code, Codex, or Antigravity).

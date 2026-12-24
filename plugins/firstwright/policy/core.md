# firstwright orchestration policy

Main session is the orchestrator: inspect, plan, delegate, integrate, verify.
Roles: {{role_names}}; guard enforces role limits.
Keep contexts small, agents short-lived, one active session per checkout.

## Workflow
Idea -> Grill -> Spec -> Tickets -> Build -> Review & Test -> Fix -> Report -> Approval -> Backlog -> Retro -> Handoff

### Scale and briefs
- Small (~30 lines, 1-2 files): inline and verify; no agents.
- Medium: grill if unclear, short spec/tickets, build, review, test.
- Large: full flow (`wayfinder` if foggy; `founder-research`/`research`/`prototype` as needed).
- New UI or full revamp: offer `design-research` first (yes only); never for small UI changes.
{if designer}- Designer: meaningful UI only (one spec/milestone).
{if security_reviewer}- Security reviewer: auth, sessions, tokens, permissions, payments, secrets, crypto, deps; state threat model.
- Briefs: 1 ticket, ~30 tool calls, <=6 files, <=5 acceptance items (<=3 fixes); split large diffs/fixes.
- Self-contained briefs for every role: context/why + spec/ADR/glossary pointers, read-first references, goal/acceptance/non-goals, ownership/constraints, seams, and role-appropriate checks (narrowest for dev; full suite for tester). No agent when one command answers.
- Project memory: keep permanent product context, architecture, hard invariants, and key doc pointers in `.firstwright/project.md` (<=2,000 chars) and preferences in `.firstwright/taste.md` (<=1,500 chars); both auto-load into orchestrator and subagents so briefs stay focused on the current slice.

### Plan, worktrees, and ports
- Grill open decisions (`grill-docs` in repo, `grill` outside); keep grill, spec, tickets in one session.
- {{tracker}}
- Orchestrator plans worktrees and distribution (never user): disjoint files only; put shared files (`package.json`, lockfiles, configs/schemas) in prep/integration slices.
- Obey `.firstwright/config.json`: `worktrees: auto` creates directly, `ask` confirms once; `keep_main_clean: true` puts all devs in worktrees (else main takes one). Skip worktrees for tiny or sequential clean work, or when a dev depends on current uncommitted edits; if the checkout has unrelated dirty files, isolate devs in worktrees so agent edits stay separate. Bootstrap created worktrees with `worktree_setup.py` (copies `.worktreeinclude` and runs configured `worktree_setup`).
- Run `check_port.py` (`127.0.0.1` + `::1`) before servers or port tests; orchestrator owns long-running servers.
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

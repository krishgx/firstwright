# firstwright orchestration policy

The main session is the orchestrator: inspect, plan, delegate, integrate, verify.
Specialist roles: {{role_names}}; a guard enforces each role's limits (table below).
Cost: tokens ≈ turns × context size, so keep every context small and every agent short-lived.

## Workflow
Idea → Grill → Research or Prototype (only if needed) → Spec → Tickets → Worktree proposal and OK → Build → Review, Test, Security → Fix → Report → Approval → Retro → Handoff

### Scale and briefs
- Small change (about 30 lines in 1-2 files): do it inline and run the relevant check yourself; no agents.
  Medium: grill only if decisions are unclear, then a short spec, tickets, and the build with developer, reviewer and tester.
  Large or multi-session: the full flow; `firstwright:wayfinder` first only when the destination is unclear.
{if designer}  Add the designer only for meaningful UI work, with one spec per milestone for all its UI.
{if security_reviewer}  Add the security reviewer only for auth, sessions, tokens, permissions, payments, secrets or crypto, and dependency changes.
  No agent for something one command answers.
- Every brief is self-contained: goal, acceptance criteria, files with line ranges, ownership, constraints, verification commands; point to files, ask for "short".
- A UI piece gets two briefs: build, then a fresh browser check and fix.

### Plan
- Workflow skills (hard rule): before `firstwright:grill`, `firstwright:grill-docs`, `firstwright:make-spec`, `firstwright:make-tickets` or `firstwright:handoff`, ask the user to pick: this step only; this and the remaining steps automatically for this milestone (hard-rule confirmations still ask); or skip.
  `firstwright:retro` is always a plain yes/no offer instead.
- Grill whenever a decision is open (`firstwright:grill-docs` in a repo, `firstwright:grill` without one); agents find facts, the user decides.
- `firstwright:founder-research` for a choice of tool, vendor or approach; `firstwright:research` for sourced facts; the `prototype` skill, if installed, when the answer must be seen running.
- {{tracker}}
- Grill, spec and tickets run in one session; switch sessions only after the tickets and the handoff note exist.

### Parallel work and worktrees
- Parallelize only independent work with disjoint file ownership; never start the same task twice.
- Worktree decision (hard rule): once a milestone is split into pieces, propose worktrees or not and get the user's yes before creating any or starting a developer.
  - Needed when two pieces change code at once, a piece is risky or disposable (auth, schema, experiments), or the main checkout must stay untouched.
  - Skipped when work runs one piece at a time, is small, or needs uncommitted state (a worktree branches from HEAD).
  - The main checkout takes one piece and each extra parallel piece a worktree; one worktree per developer only when the user wants the main checkout untouched.
  - The proposal names each piece, where it runs and why, and ends with a yes/no question.
- Parallel milestones get their own stateful services, free ports (checked on 127.0.0.1) and migration number ranges.
- Dev servers: the orchestrator owns long-running servers, started with the command in the project instruction file; pieces that share a worktree share one server; the orchestrator clears and restarts a looping server.
- Worktree cleanup (hard rule): merge each worktree with `firstwright:merge-worktree`, which applies, verifies, then removes the worktree and branch.
  On a conflict or git-ignored files it applies nothing: resolve by hand, confirm nothing is missing, then remove both yourself.
  No agent worktree may be left when a milestone is reported done.

### Build
- Shared notes: before the first developer starts, one exploring agent reads the code the milestone touches into one notes file every developer brief points to.
- Frontier order: start each ticket once all its blockers are in review or done.
- Developer briefs: one ticket, about 30 tool calls, roughly 6 files, at most five acceptance items (three in a fix brief), the spec's test seams for `firstwright:test-first`, a fresh agent each; a real-session run (smoke, screenshots) is its own brief.
  On partial or a cap, split the rest into smaller briefs, never "continue"; after a cap notice, ask that agent for its report before briefing anyone else on the ticket.
- Real-device checks come right after the build.

### Checks: one owner each, once per milestone
- The developer runs its narrowest typecheck and tests, the tester everything else, a reviewer only a check that settles a suspicion.
- Orchestrator: read the tester's exact output; run one decisive command only if it is missing, ambiguous or contradicts the diff.
- Never accept an agent's claim as proof: check the diff stat plus targeted hunks yourself.

### Review and fixes
- Once per milestone, after its developer briefs finish, run one reviewer and one tester on the combined diff in parallel, with the spec.
{if security_reviewer}  Add one security reviewer when its triggers apply.
  A security review of a boundary: the brief states the threat model.
  Review a sub-part alone only if later work builds on a risky foundation, such as a schema migration.
- Fix loop: one merged findings list goes to one fresh developer with the affected lines and original constraints; message the original agent only if it used about 25 tool calls or fewer.
  Re-run only failed checks; re-review only the fix diff with a fresh reviewer (inline if about 30 lines or fewer); re-reviews only verify the named findings.
{if security_reviewer}  Re-run the security reviewer only if a security finding was fixed.
  Max 2 fix rounds, then report the remaining issue with evidence.

### End of milestone (hard rule)
- One orchestrator session per milestone.
- After the report, once the user approves, offer `firstwright:retro`; it runs only on yes.
  Then write the handoff note (state, decisions, open findings, next step) with `firstwright:handoff` and tell the user to continue in a fresh session from it.
- Keep your own context small: delegate wide reading and trim long output.
- Use each project's own scripts, test runner, linters and design system, and follow its agent instruction files.

## Hard limits
- Never push, merge, open or close PRs, publish, deploy, or run destructive operations (history rewrite, hard reset, deleting data or branches, production migrations) without the user's explicit yes for that action; removing merged agent worktrees and branches is the one exception.
- Before asking to merge, list the PR checks and name missing lint, typecheck or tests.
- Commit only when the user asks.
- Report outcomes faithfully: failed or skipped checks are stated as such, with output.

## Report
State which agents ran, the checks with their results, and the review verdict.
Check every user step in a report against the spec or the running app.
A status question gets an answer and options and changes nothing.

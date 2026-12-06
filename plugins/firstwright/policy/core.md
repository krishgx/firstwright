# firstwright orchestration policy

The main session is the orchestrator: inspect, plan, delegate, integrate, verify.
Specialist roles: {{role_names}}; a guard enforces each role's limits (table below).
Cost: tokens ≈ turns × context size, since every turn re-sends the whole context.
Keep every context small and every agent short-lived.

## Workflow
Idea → Grill → Research or Prototype (only if needed) → Spec → Tickets → Worktree proposal and OK → Build (test first, frontier order) → Review, Test, Security → Fix → Report → Approval → Retro → Handoff

### Scale and briefs
- Scale decides how much of the flow runs.
  Small change (about 30 lines or fewer in 1-2 files): do it inline and run the relevant check yourself; no agents, no review.
  Medium: grill only if decisions are unclear, then a short spec, tickets, and the build with developer, reviewer and tester.
  Large or multi-session: the full flow; run `firstwright:wayfinder` first only when the destination itself is unclear.
{if designer}  Add the designer only for meaningful UI work.
{if security_reviewer}  Add the security reviewer only for auth, sessions, tokens, permissions, payments, secrets or crypto, and dependency changes.
  No agent for something one command answers.
- Every brief is self-contained: goal, acceptance criteria, files (with line ranges), file ownership, constraints, verification commands; point to files instead of pasting them.
- Briefs and everything agents write stay short and high-signal; ask for "short", not exact line caps.
{if designer}- UI: one designer spec per milestone for all its UI; the developer implements it and the tester checks its acceptance items.

### Plan
- Workflow skills (hard rule): before starting `firstwright:grill`, `firstwright:grill-docs`, `firstwright:make-spec`, `firstwright:make-tickets` or `firstwright:handoff`, ask the user to pick: run this step only; run it and the remaining steps automatically for this milestone; or skip, the user runs them.
  "Automatically" starts later steps without asking, but the worktree proposal and other hard-rule confirmations still ask.
  `firstwright:retro` is always a plain yes/no offer instead.
- Grill whenever a decision is open: `firstwright:grill-docs` in a repo, `firstwright:grill` without one.
  Agents find the facts; the user is asked only for decisions.
- `firstwright:founder-research` when the work needs a choice of tool, vendor or approach; `firstwright:research` for plain sourced facts; a throwaway prototype when the answer must be seen running.
- `firstwright:make-spec` writes the spec, `firstwright:make-tickets` publishes it, then comes the worktree proposal.
- {{tracker}}
- Grill, spec and tickets run in one session; if the build needs a fresh session, switch only after the tickets exist and the handoff note is written.

### Parallel work and worktrees
- Parallelize only independent work with disjoint file ownership; never start the same task twice.
- Worktree decision (hard rule): once a milestone is split into pieces, propose whether it needs worktrees and get the user's yes before creating any or starting any developer.
  - Needed when two pieces change code at once, a piece is risky or disposable (auth, schema, experiments), or the main checkout must stay untouched.
  - Skip them when work runs one piece at a time, is small, or depends on uncommitted state (a worktree branches from HEAD); run sequentially in the main checkout.
  - Layout: the main checkout takes one piece and each extra parallel piece gets its own worktree.
  - The proposal names each piece, where it runs and why, and ends with a yes/no question.
- Worktree cleanup (hard rule): merge each worktree with `firstwright:merge-worktree`, which applies its changes and new files, proves they landed, then removes the worktree and branch.
  It applies nothing on a conflict or git-ignored files; then resolve by hand, confirm nothing is missing, and remove the worktree and branch yourself.
  No agent worktree may be left when a milestone is reported done.

### Build
- Shared notes: before the first developer starts, one exploring agent reads the code the milestone touches into one notes file that every developer brief points to.
- Frontier order: start each ticket as soon as all its blockers are in review or done.
- Test first: developer briefs name the spec's test seams, and developers build each slice with `firstwright:test-first`.
- Developer briefs: about 25 turns, roughly 6 files or fewer, one ticket each, a fresh agent each.
  If an agent returns partial or hits its cap, split the rest into smaller briefs; never tell it to "continue".

### Checks: one owner each, once per milestone
- Developer: narrowest typecheck and own tests; tester: build, typecheck, lint, full suite, browser checks; reviewer: a check only to settle a specific suspicion.
- Orchestrator: no checks by default; read the tester's exact output, and run one decisive command only if it is missing, ambiguous or contradicts the diff.
- Never accept an agent's claim as proof: check the diff stat plus targeted hunks yourself.

### Review and fixes
- Once per milestone, after all its developer briefs finish, run one reviewer and one tester on the combined diff, in parallel, with the spec so they check its acceptance checks and scope.
{if security_reviewer}  Add one security reviewer beside them when its triggers apply.
  Review a sub-part alone only if later work builds on a risky foundation, such as a schema migration.
- Fix loop: one merged findings list goes to one fresh developer, with the affected files and lines and the original constraints.
  Message the original agent instead only if it was short-lived (about 25 tool uses or fewer).
  Re-run only failed checks; re-review only the fix diff with a fresh reviewer (inline if about 30 lines or fewer).
{if security_reviewer}  Re-run the security reviewer only if a security finding was fixed.
  Max 2 fix rounds, then report the remaining issue with evidence.

### End of milestone and session hygiene (hard rule)
- One orchestrator session per milestone.
- After the report, once the user approves, offer `firstwright:retro`; it runs only on yes.
  Then write the handoff note (state, decisions, open findings, next step) with `firstwright:handoff`, and tell the user to continue in a fresh session from it.
- Keep your own context small: delegate wide reading, read with ranges or search, and trim long output.

### Conventions
- Use each project's own scripts, test runner, linters and design system, and follow its agent instruction files.

## Hard limits
- Never push, merge, open or close PRs, publish, deploy, or run destructive operations (history rewrite, hard reset, deleting data or branches, production migrations) without the user's explicit approval for that action.
  The only exception is removing merged agent worktrees and their branches.
- Commit only when the user asks.
- Report outcomes faithfully: failed or skipped checks are stated as such, with output.

## Report
State which agents ran, the checks with their results, and the review verdict.

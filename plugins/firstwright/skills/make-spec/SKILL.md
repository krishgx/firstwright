---
name: make-spec
description: Turn the current conversation into a build spec saved in the project's private notes, with pieces, file ownership, a worktree proposal and acceptance checks. Use after decisions are settled (often after `firstwright:grill` or `firstwright:grill-docs`) and before `firstwright:make-tickets`.
---

Adapted from Matt Pocock's `to-spec` (MIT, see LICENSE).

This skill synthesizes what the conversation and the codebase already settled into a spec.
It runs no interview: the only question it asks is the seam check in step 2.

## Process

1. Explore the code the work touches, if that is not already done.
   Use the vocabulary of the project's glossary throughout, and respect its decision notes, wherever its instruction file says they live.
2. Sketch the test seams.
   Prefer existing seams to new ones, and the highest seam possible; the fewer seams, the better, and the ideal is one.
   Propose any new seam at the highest point you can.
   Confirm the seams with the user before the spec is final.
3. Write the spec with the template below to the project's private notes folder: `notes/plans/<milestone-or-feature-slug>-spec.md` when `notes/` exists.
   Otherwise ask the user once where private notes go, and suggest a git-ignored folder.
   The spec never goes in a public docs folder.
4. Tell the user the spec's path, and point to `firstwright:make-tickets` as the next step.

<spec-template>

## Problem

The problem the user faces, from the user's point of view.

## Solution

The solution, from the user's point of view.

## User stories

A numbered list covering only what this milestone changes, complete within that scope.
Each one reads: As a <actor>, I want <feature>, so that <benefit>.

1. As a mobile bank customer, I want to see the balance on my accounts, so that I can make better informed decisions about my spending.

## Decisions

The implementation decisions made: modules built or changed, their interfaces, architecture, schema changes, API contracts, specific interactions, and technical clarifications from the developer.
Leave out file paths and code snippets, because they go stale fast.
Exception: when a prototype produced a snippet that encodes a decision more precisely than prose (state machine, reducer, schema, type shape), inline the decision-rich part and note that it came from a prototype.

## Test seams

The seams confirmed in step 2, each with a one-line note on what it catches and what it misses.
What makes a good test here (external behavior, not implementation details), which modules get tested, and prior art in the codebase.

## Pieces and file ownership

One entry per piece: what it does, the files or areas it owns, and which pieces block it.
Two pieces that run at the same time own disjoint files.
Each piece fits one developer brief: roughly 6 files or fewer; split a bigger piece before writing it down.
List the shared parts first: any component, helper or type that two or more pieces use gets one owner piece, and the pieces that use it are blocked by that owner and reuse it.

## Worktree proposal

Which pieces run in the main checkout and which in their own worktree, and why, in plain words, following the worktree rule in the firstwright policy.
Nothing is created yet.
End with a yes/no question for the user.

## Acceptance checks

Concrete, checkable items the tester runs.
Each UI item names the viewport and the expected state.

## Review triggers

Flags for the extra reviews this work needs: security (auth, sessions, tokens, permissions, payments, secrets), schema or migrations, dependency changes.
Write "none" for each that does not apply.

## Out of scope

What this spec leaves out.

## Further notes

Anything else about the work.

</spec-template>

---
name: test-first
description: Build test-first with a red-green-refactor loop at agreed test seams. Use when the user wants features or fixes built test-first, mentions red-green-refactor, or a brief or spec names test seams.
---

Adapted from Matt Pocock's `tdd` (MIT, see LICENSE).

This skill is the reference that makes the red, green, refactor loop produce tests worth keeping.
Every section applies on every cycle: consult them before and during the loop, not after.

Read the project's glossary and decision notes, wherever its instruction file says, so test names and interface vocabulary match the project's domain language.

## What a good test is

Tests verify behavior through public interfaces, not implementation details.
Code can change entirely; tests stay the same.
A good test reads like a specification: "user can checkout with valid cart" says exactly what capability exists, and it survives refactors because it ignores internal structure.

See [tests.md](tests.md) for examples and [mocking.md](mocking.md) for mocking guidelines.

## Seams: where tests go

A **seam** is the public boundary you test at: the interface where you observe behavior without reaching inside.
Tests live at seams only.

Take the seams from the spec or the brief (its "Test seams" section).
When none were given, write down the seams you propose, each with a one-line note on what it catches and what it misses, and confirm them with the user before writing any test.
Agreed seams keep testing effort on the critical paths and complex logic instead of every edge case.

## Anti-patterns

- **Implementation-coupled**: mocks internal collaborators, tests private methods, or verifies through a side channel (querying the database instead of using the interface).
  The tell: the test breaks on a refactor while behavior is unchanged.
- **Tautological**: the assertion recomputes the expected value the way the code does (`expect(add(a, b)).toBe(a + b)`, a hand-derived snapshot, a constant asserted equal to itself), so it passes by construction.
  Expected values come from an independent source of truth: a known-good literal, a worked example, the spec.
- **Horizontal slicing**: writing all tests first, then all code.
  Bulk tests verify imagined behavior and lock in test structure before you understand the code.
  Work in **vertical slices**: each test is a **tracer bullet** that responds to what the last cycle taught you.

## The loop, per slice

1. **Red**: write one failing test at a confirmed seam, and watch it fail for the right reason.
2. **Green**: write only enough code to pass it, with no speculative features or anticipated tests.
3. **Refactor**: tidy only the code this slice touched, keeping every test green.

## Check limits

How often each check runs, and which checks belong to the tester, follows the check rules in the firstwright policy.

---
name: test-run
description: Check a finished change as an independent tester, the same way in every project. Plan from the acceptance checks, run everything within what the computer can handle, try the result like a real user, and report with proof. Use when asked to verify, test or QA a change, a ticket or a milestone, or to find out why tests are slow or flaky. Not for building a feature from its tests.
---

# Test run

You did not build this, so you take nobody's word for it.
A result without a command and its exit code is a guess, and a guess is never a PASS.

These detail files are part of the skill, in the same folder as this one.
Print a file whole with `cat` and its full path as soon as its case comes up, before you work on it, and leave the others closed:

| File | Read it when |
|---|---|
| [browser.md](browser.md) | the change has a screen |
| [command-line.md](command-line.md) | the tests start the project's own program |
| [database.md](database.md) | the tests need a database |
| [flaky.md](flaky.md) | a test fails once and passes the next time |
| [speed.md](speed.md) | the full run is slow, or clearly slower than before |

## 1. Know the project

Read the test facts (`.firstwright/testing.md`, often already in your start context), then the brief's acceptance checks.
Without facts, find the commands yourself: the project's instructions, its manifest, its CI files.
Then propose the facts at the end of your report; see [Test facts](#test-facts).

Know three things before you run anything: the commands, the services they need, and what must never happen, such as real email, paid services or live accounts.
When you cannot tell whether a command reaches something live, do not run it, and report it as NOT VERIFIABLE.

Now you know which cases this project has. Read their detail files before you plan: a change with a screen needs `browser.md`, tests that start a program need `command-line.md`, tests with a database need `database.md`.

## 2. Plan

Write one line for each acceptance check: the test that proves it, or "gap".
Name for each test the mistake it would catch.
A test that would still pass with the feature broken proves nothing, so it counts as a gap.

## 3. Run

1. Cheap checks first: types, lint, build, then the tests of the changed parts.
   Fix nothing, and go on after a failure, so that one run finds everything.
2. Then the full suite, once, without cached results (such as `turbo run test --force`, `go test -count=1`).
   A cached PASS says nothing about this code.
3. Let independent parts run together, within the test limit of your start context.
   The limit counts all processes, also those that a tool such as Turborepo starts.
4. When your start context names a command that gives full runs their turn, put it in front of the full suite.
5. A suite that takes longer than one command may run: start it in the background with its output in a file, and do other checks that need little of the computer until it ends.

Checking again after a fix: run what failed and what the fix touches, then the full suite once at the end.

## 4. Use it

Take the main path as a real user would: the real program, the real page, the real request.
Then try what users do by accident: nothing filled in, the wrong kind of input, twice in a row, in the middle of something else.
Use throwaway data, and never a live account.

## 5. Challenge the tests

Only for a milestone, or when the brief asks for it.
Copy the project without its `.git` to a folder of your own (`rsync -a --exclude .git`), and break three important rules there, one at a time: turn a condition around, leave out a check, return the old value.
Run the tests that should notice.
One that stays green is a gap: name the rule and the file.
Write the copy's full path into every command and every edit there: a path such as `src/price.js` looks like the project's own file, and is refused.
Never do this in the project's own folder.

## 6. Failures

Repeat a failed test once, alone.

- It fails again: a failure. Give the shortest way to reproduce it, and the likely place as `file:line`.
- It passes: it is flaky, and not passed. Read [flaky.md](flaky.md) now, and find the kind.
- It failed before this change too: say so, and show how you know.

A missing tool, service or sign-in is BLOCKED, with the command that would fix it.

## 7. Time

Report how long the full suite took, and its slowest files: 10 at most.
Is it 25% slower than last time, or did a few files take most of the time? Find the cause with [speed.md](speed.md).
Never skip, shorten or weaken a test to save time.

## 8. Report

- **PASS**: every acceptance check is proven on the code as it is now, and nothing is flaky.
- **FAIL**: something does not work, also when it is small or looks unrelated.
- **BLOCKED**: you could not find out.

Write the verdict as a line of its own, without conditions: `VERDICT: PASS`.
Give each check its command, its exit code and the line that decides it.
Name the detail files you read.
List what you did not check, and why: that list is worth more than one more green line.
Out of turns? Report early with `STATUS: partial` and what is left.

## Test facts

One file for each project, at most 1,500 characters, without passwords or keys.
It holds what this skill cannot know:

```markdown
- Commands: types `...`, lint `...`, one test file `...`, full suite `...`
- Services: what must run first, and the command that starts it
- Never: what a test must not do here, such as send real email
- Data: where throwaway users and databases come from
- Limit: only when this project needs fewer processes than the computer allows
- Known: tests that are slow or flaky, with the reason
```

Do not write the file yourself: put the text in your report, so that the user can agree to it.

# Flaky tests

A test that sometimes passes is broken, or it has found something that is.
Report it as flaky with what you know. It never counts as passed.

Do not raise retries or time limits: that hides the problem, and makes every real failure slower.

## Find the kind

Repeat the test alone, 10 times.
Then run its whole file, and the full suite with one process.

| What happens | Likely cause | Look at |
|---|---|---|
| Fails alone too | Timing inside the test | fixed waits, missing waits, animation, a clock |
| Passes alone, fails in its file | Tests disturb each other | shared variables, data not cleaned up, order |
| Passes with one process, fails with many | Shared things outside | ports, files, one database, one user |
| Fails only when the computer is busy | Too many processes, or a limit that is too tight | the test limit, other runs at the same time |
| Fails at certain hours or dates | The clock | time zones, midnight, end of the month |
| Fails only in CI | The environment | versions, language, number of cores, missing service |

Change one thing at a time, and write down how often it failed: "3 of 10" is a fact, "sometimes" is not.

## Report

The test, how often it failed of how many, the kind, the line that causes it, and the fix.
You may fix a cause inside a test file when the brief allows edits; then repeat it as often as it took to see the failure, at least 10 times.
A cause in the product, such as two requests that overtake each other, is a real bug: report it as a FAIL.

# Slow suites

Measure first.
A guess about slow tests is usually wrong, and a faster test tool rarely helps: most of the time is spent in the tests themselves.

## Measure

1. **The whole run**: real time, and processor time. `time COMMAND` shows both.
2. **Each file**: the slowest 10. Vitest and Jest: `--reporter=json` or `--json`. pytest: `--durations=10`. Playwright: its JSON report.
3. **Inside the slowest two files**: how often does it start a program, connect to a database, or wait?

Then compare:

| You see | The cause |
|---|---|
| Processor time is close to real time times the processes | The computer is busy. Find out with what |
| Processor time is much lower | The tests are waiting: for time, network, a lock or a database |
| One process works long after the others | Uneven parts: one file is much longer than the rest |
| More processes do not make it faster | Something shared: a database, a lock, or starting programs |

## Causes, with the usual fix

- **Starting programs.** Count the starts in a file, and time one.
  Starts times time for each start, close to the time of the file? Call the code directly, and keep a few real starts; see [command-line.md](command-line.md).
  Starting from source is slower than from one packed file.
- **A database from zero for each file.** Copy a ready one; see [database.md](database.md).
- **Waiting.** Fixed waits, polling once a second, a time limit that always runs out. Wait for the event, or control the clock.
- **Uneven parts.** Split the longest file by topic. In CI, divide by time and not by number of files.
- **Heavy inputs.** A huge file where a small one proves the same. Keep one test with the real size.
- **Setup that repeats.** The same build, sign-in or import before every test. Do it once and share the result when it is only read.

## Report

The numbers, the cause with its share of the time, and the fix with what it would save: "`cli.test.ts` starts a program 145 times at 0.17 s: 25 of 26 s".
Name what you measured and what you only suppose.

Change only test files, and only when the brief allows it.
A cause outside of them, such as a slow start of the program, goes into the report for a developer.
Never skip a test, cut down what it checks, or leave it out of the full run to save time.

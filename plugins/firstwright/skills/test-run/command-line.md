# Tests of command-line programs

Each start of a program costs 50 to 500 ms before it does anything.
A suite that starts one for every small check spends nearly all its time on starting.

## Which way

| What you want to know | How |
|---|---|
| Options are read, output goes to the right place, the exit code is right | Start the real program, once for each kind of outcome |
| A rule, a calculation, a message | Call the function directly |
| The installed program works | One test with the packed or installed version, not with the source |

A few real starts for each command are enough.
Report a file with dozens of starts as a cause of slowness; see [speed.md](speed.md).

## What to check

- Exit code, normal output and error output, each on its own.
- Wrong option, missing file, no permission, no network: a message that helps, and a code that is not 0.
- Input from a pipe, output to a pipe, and a terminal that is 80 characters wide.
- Spaces and accents in paths.
- Stopped in the middle with Ctrl-C: no half-written file stays behind.
- Started twice at the same time, when it writes something.

## Keep it away from the real computer

Give each test its own home folder, settings and working folder, and only the environment variables that it needs.
A test must not read the developer's own settings, and never write them.

## Checking guard decisions

To see what the guard decides for a command or edit, run `python3 scripts/guardrun.py ROLE 'command'` or `python3 scripts/guardrun.py ROLE --edit TOOL PATH`; `--help` explains the sandbox and `--where` prints its paths.
It builds a throwaway project and home in the temp folder with every protected file in place, so probe there instead of building your own sandbox, whose setup the guard blocks.
Batch several probes in one Bash call to stay inside your tool-call budget.

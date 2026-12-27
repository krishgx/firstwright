# Security policy

## Report a problem

Report security problems privately: open the [Security tab](https://github.com/krishgx/firstwright/security/advisories/new) and send a private report.
Please do not open a public issue for them.

Say which tool you use (Claude Code, Codex or Antigravity), its version, the firstwright version, and the steps that show the problem.
firstwright is maintained in spare time, so an answer can take a few days.

Fixes go into the newest version only.

## What counts

firstwright's guard is a seatbelt against honest mistakes, not a sandbox.
[What it checks](docs/guard.md) is documented.

| Please report privately | An ordinary issue is fine |
|---|---|
| firstwright runs code or changes files that it should not, for example because of a file in a downloaded project | An unusual shell command that the guard does not recognise |
| A project's files can turn the guard down or off | The guard blocks something that a role should be allowed to do |
| firstwright exposes a secret or private data | |

For code you do not trust, use your tool's own sandbox.

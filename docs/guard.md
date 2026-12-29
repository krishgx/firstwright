# The guard

The guard is a hook that checks a firstwright role's shell commands and file edits before they run.
Claude Code, Codex and Antigravity share the same rules.
Other tools have no guard, so there the limits are instructions only.

## What each role may do

| Role | Edit files | Shell |
|---|---|---|
| `fullstack-developer` | Files in the project | Build, test and install packages; may stage files |
| `surgeon-reviewer` | None | Read-only |
| `test-automator` | Test files, logs and git-ignored output | Run checks and lockfile installs such as `npm ci` |
| `ui-designer` | Design docs, such as `DESIGN.md` and `docs/design/` | Read-only |
| `security-reviewer` | None | Read-only |

Read-only roles may still write temporary files outside the project.

No role may:

- commit, push, merge, reset, switch branches with git, or change git worktrees;
- run a deploy command that the guard knows, such as `vercel`, `kubectl` or `terraform`, publish a package, or open or merge a pull request;
- start another agent with `claude`, `codex` or `agy`, or with firstwright's own `run_helper.py`: only the main session does that;
- change your fleet presets with `fleet.py`;
- write outside the project, apart from temporary files;
- change firstwright's own configuration or the coding tool's.
  That covers the project's `.claude/`, `.mcp.json` and most of `.firstwright/`, and the user's Claude, Codex and Antigravity configuration.

Inside `.firstwright/`, the developer can still edit tickets, and each role can work in agent worktrees within its own limits.

In Claude Code, the two reviewers also have no edit tool at all, so the guard mostly stops them from changing files through the shell.

## What it does not do

- **It is not a sandbox.**
  firstwright trusts the repository you run it in.
  The guard reads commands before they run, but it cannot see what a script does once it has started.
  By day it also does not know every deploy tool: `npm run deploy`, `aws` and `gcloud` are not blocked.
  For untrusted repositories or hostile prompts, use your tool's own sandbox and permission controls, such as `/sandbox` in Claude Code or `--sandbox` in Codex and Antigravity.
- **It does not limit the main session.**
  The policy tells the main session to ask before it commits, pushes, merges or deploys, but no hook enforces that.
  During an [autopilot](autopilot.md) night it does get limits, much like a developer's.
  The night also has stricter rules for the main session and its helpers alike: no deploy scripts, no sending of data, no databases on other computers, no packages that you did not approve.
- **It does not touch other agents.**
  Agents that are not firstwright's run as before.

If the guard hits an error while it checks a firstwright role, it blocks the action.
If it cannot start at all, for example because `python3` is missing, the tool may run the action unchecked.
In Claude Code, `/firstwright:doctor` shows whether the hooks ran.

## In Codex, approve the hooks

Codex runs no hook until you approve it, so **until then the roles have no limits**.
An update that changes firstwright's files switches the hooks off again until you approve them.
Codex shows "Hooks need review" at the next start.

To check the guard at any time, ask Codex to `use the firstwright-setup skill`.
It gives the reviewer a command that must be blocked, and says "Ready" only if the guard recorded that it blocked it.

## Report without blocking

In Claude Code, set `guard = warn` in your own [`firstwright.conf`](configuration.md#settings-firstwrightconf) to see what the guard would block without blocking it.

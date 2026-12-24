# Configuration

firstwright has defaults for everything, and your own settings survive updates.
Some settings work in Claude Code only; each section says so.

## Options

Claude Code only.
Change them with `/plugin configure firstwright@firstwright` (or `/plugin`, Installed, firstwright, Configure), then restart Claude Code.
They also show in `/config`.

| Option | Default | Choices |
|---|---|---|
| `tracker` | `none` | `none` keeps one Markdown file per milestone in `.firstwright/tickets/`; `mintask` needs `firstwright-mintask`; `github` needs `firstwright-github`. |
| `designer` | `true` | Include the `ui-designer` agent. |
| `security_reviewer` | `true` | Include the `security-reviewer` agent. |
| `model` | `defaults` | `defaults`: each agent uses its own model. `session`: every agent uses the main session's model. |
| `guard` | `enforce` | `enforce` blocks out-of-role actions; `warn` reports them without blocking. |

In Codex and Antigravity you always get all five roles, the guard has no `warn` mode, and tickets are Markdown files.
In Codex the guard works only after you [approve its hooks](guard.md#in-codex-approve-the-hooks).
To leave out the optional roles there, use the script route for [Codex](../adapters/codex/README.md#advanced-install-with-the-script) or [Antigravity](../adapters/antigravity/README.md#advanced-install-with-the-script).
Antigravity roles use your session's model unless you set [model tiers](../adapters/antigravity/README.md#model-tier-customization).

## Workflow defaults

These live in `.firstwright/config.json` for one project, or `~/.config/firstwright/config.json` for all of them.
In Claude Code you can also change them in `/firstwright:setup`; the `/firstwright` panel edits the first two.

| Key | Default | What it does |
|---|---|---|
| `worktrees` | `ask` | `auto` creates planned worktrees directly; `ask` shows you the plan once first. |
| `keep_main_clean` | `false` | `true` puts every developer in a worktree; `false` lets one work in a clean main checkout. |
| `worktree_setup` | none | One command to run in each new worktree, such as `pnpm install --frozen-lockfile --offline`. |

List git-ignored files that a new worktree needs, such as `.env`, in a `.worktreeinclude` file at the root of the project.

## Your own rules and memory

| File | Limit | What it holds | Loaded in |
|---|---|---|---|
| `.firstwright/policy.md` | 4,000 characters, both policy files together | Rules that add to firstwright's policy or override it | Claude Code |
| `.firstwright/project.md` | 2,000 characters | Lasting facts about the product, its architecture and its invariants | Claude Code, Codex, Antigravity |
| `.firstwright/taste.md` | 1,500 characters; in Claude Code, both taste files together | Settled preferences | Claude Code, Codex, Antigravity |
| `.firstwright/roles/<role>.md` | None of its own | Guidance for one role, such as `roles/test-automator.md` | Claude Code, Codex, Antigravity |

All of these except `project.md` can also live in `~/.config/firstwright/`, where they apply to every project.
A project rule wins over your user rule, and both win over the built-in policy.
Project memory and taste reach the main session and every firstwright role.
In Codex and Antigravity, a project `taste.md` replaces your user one.

In Claude Code a file over its limit is skipped, and you are told.
The files also share one session-start budget with the built-in policy.
Together, `project.md`, `taste.md` and `policy.md` fit when they stay below about 3,500 characters.
Your `policy.md` gets room first.
A file that no longer fits is replaced by a note that tells the agent to read it first, and you are told which one it is and how much to cut.
`/firstwright:doctor` shows the total.

In other tools, the policy in `AGENTS.md` tells the agent to read `project.md` and `taste.md` itself.

If `XDG_CONFIG_HOME` is set, firstwright uses that folder instead of `~/.config`.

## Skill slots

Claude Code only.
A slot is a place where a role loads a skill that you can swap.

| Role | Slot | Default |
|---|---|---|
| `fullstack-developer` | `test-first` | `firstwright:test-first` |
| `fullstack-developer` | `motion` | Built-in guidance |
| `test-automator` | `browser-testing` | Built-in guidance |
| `ui-designer` | `design` | `impeccable:impeccable` if you have it, else built-in guidance |

Change a slot with `/firstwright:skills` or in the `/firstwright` panel, for one project or for all of them.

## Context reminder

Claude Code only.
When an agent finishes and your main session is past 60% of its context window, firstwright suggests `/compact` or `/clear`.
Set the environment variable `FIRSTWRIGHT_CONTEXT_LIMIT` to a number of tokens to measure against that instead.
For example, `400000` brings the reminder before Claude Code compacts a 1M session by itself.

## Transcripts

firstwright does not delete transcripts.
Claude Code does that itself after the number of days in its `cleanupPeriodDays` setting, and `/firstwright:setup` can help you choose one.

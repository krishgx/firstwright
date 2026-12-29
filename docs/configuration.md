# Configuration

firstwright has defaults for everything, and your own settings survive updates.
You change them in two text files: `firstwright.conf` for the settings, and `fleet.conf` for the model and effort of each helper.
Some settings work in Claude Code only; each section says so.

## Settings: firstwright.conf

Claude Code only; see [Codex and Antigravity](#codex-and-antigravity) for those tools.
This is a full file.
You only need the lines you want to change.

```ini
[team]
designer = on
security_reviewer = on

[safety]
guard = enforce

[tickets]
tracker = mintask
mintask_project = FW
github_repo =

[worktrees]
create = ask
keep_main_clean = no
setup_command = npm ci

[workflow]
max_fix_rounds = 2
offer_retro = yes

[autopilot]
stop_at = 07:00
open_report = yes

[reminders]
context = on
suggest_compact_at = 60
suggest_clear_at = 75

[skills]
test_first = firstwright:test-first
motion = builtin
browser_testing = builtin
design = impeccable:impeccable
```

| Section | Setting | Default | What it does |
|---|---|---|---|
| `[team]` | `designer` | `on` | Includes the `ui-designer` role. |
| | `security_reviewer` | `on` | Includes the `security-reviewer` role. |
| `[safety]` | `guard` | `enforce` | `enforce` blocks what a role may not do; `warn` only reports it. |
| `[tickets]` | `tracker` | `none` | `none` keeps one Markdown file per milestone in `.firstwright/tickets/`; `mintask` needs `firstwright-mintask`; `github` needs `firstwright-github`. |
| | `mintask_project` | not set | The key of your mintask project, such as `FW`. |
| | `github_repo` | not set | The GitHub repository, as `owner/name`. When it is not set, the repository's own GitHub remote is used. |
| `[worktrees]` | `create` | `ask` | `ask` shows you the worktree plan once first; `auto` creates planned worktrees directly. |
| | `keep_main_clean` | `no` | `yes` puts every developer in a worktree; `no` lets one work in a clean main checkout. |
| | `setup_command` | not set | One command to run in each new worktree, such as `npm ci`. |
| `[workflow]` | `max_fix_rounds` | `2` | How many times review and test findings are fixed and checked again before the rest is reported to you: `1` to `5`. |
| | `offer_retro` | `yes` | `no` stops the offer of a `retro` after a milestone. You can still ask for one. |
| `[autopilot]` | `stop_at` | `07:00` | When a night run of [autopilot](autopilot.md) stops, unless you choose another time that evening: `00:00` to `23:59`. |
| | `open_report` | `yes` | Opens the morning page in your browser when a night is over; `no` only names the file. |
| `[reminders]` | `context` | `on` | Suggests `/compact` or `/clear` when your main session fills up. See [Context reminder](#context-reminder). |
| | `suggest_compact_at` | `60` | The first reminder comes when this percentage of the context is used. |
| | `suggest_clear_at` | `75` | From this percentage on, the reminder suggests `/clear`. It must be above `suggest_compact_at`. |
| `[skills]` | `test_first` | `firstwright:test-first` | The skill the developer loads to build test-first. See [Skill slots](#skill-slots). |
| | `motion` | `builtin` | The skill the developer loads for motion. |
| | `browser_testing` | `builtin` | The skill the tester loads for browser checks. |
| | `design` | `impeccable:impeccable` | The skill the designer loads. |

### Get the file

Run `/firstwright:setup`.
It writes a file with a comment above every setting, and takes over settings from the [older places](#older-places).
You can then edit the file in any editor, or change the settings in the `/firstwright` pane of the [panel add-on](../plugins/firstwright-panel/README.md).

From a copy of this repository you can also use the script:

```sh
python3 plugins/firstwright/scripts/settings.py init
python3 plugins/firstwright/scripts/settings.py set worktrees.create auto
python3 plugins/firstwright/scripts/settings.py show
```

`show` prints every setting, its value and the file and line it comes from.
`init` and `set` take `--scope user` or `--scope project`.

### Where it lives

| Place | Counts for |
|---|---|
| `~/.config/firstwright/firstwright.conf` | All your projects |
| `.firstwright/firstwright.conf` | One project |

The project's file wins line by line: what it does not set comes from your own file.
`guard` counts only in your own file, so that a project cannot switch it off.
When a project's file switches off the security reviewer or sets anything under `[tickets]`, you are told once at session start, and again when those values change.

If `XDG_CONFIG_HOME` is set, firstwright uses that folder instead of `~/.config` for all its files.

### How to write it

- An empty value means: not set.
- For on and off you can write `on`, `yes` or `true`, and `off`, `no` or `false`.
- Upper and lower case do not matter in section names, setting names and fixed choices.
- A line that starts with `#` or `;` is a comment, and so is the rest of a line after a space and `#`.

A mistake never stops firstwright.
Only the wrong line is ignored, and the next place or the default counts instead.
You are told the file and the line at session start and in `/firstwright:doctor`, for the first five mistakes in a file.
A file over 64 KB, or one that is not a regular file, is ignored as a whole; this also goes for `fleet.conf`.

### When a change counts

Start a new session after a change, and everything counts.
`guard` and `[reminders]` count at once, and `[skills]` from the next helper that starts.

## Fleet presets

Claude Code only; Codex and Antigravity do not read this file.
A preset in `fleet.conf` sets the model and effort of each helper.
The file lives in the same two places as `firstwright.conf`, and is written in the same way.

```ini
[fleet]
use = balanced
ask = no

# Provider, model, effort
[balanced]
developer = claude, opus, medium
reviewer  = claude, opus, high
tester    = claude, sonnet, medium
designer  = claude, opus, high
security  = claude, sonnet, high

[cheap]
developer = claude, sonnet, medium
tester    = claude, haiku
```

To get a first file with the built-in values, run `/firstwright:setup`, or `python3 plugins/firstwright/scripts/fleet.py init` from a copy of this repository.
Add `--scope project` for a file in the current project.
It never overwrites a file you already have.
In the same way, `fleet.py show` prints the active preset, what each helper gets, and any mistakes.

| Setting in `[fleet]` | Default | What it does |
|---|---|---|
| `use` | `default` | The name of the preset to use; `default` means none. |
| `ask` | `no` | `yes`: the main session confirms the preset with you once before it builds. A project cannot switch your `yes` off. |

Every other section is a preset, and you choose its name.
Each line in it names a helper, then the provider, the model and the effort:

| Part | Allowed values |
|---|---|
| Helper | `developer`, `reviewer`, `tester`, `designer`, `security`, or the full role name such as `surgeon-reviewer` |
| Provider | `claude`, `codex` or `antigravity` |
| Model for `claude` | `opus`, `sonnet`, `haiku`, `fable`, `session` (the main session's model) or `default` |
| Model for `codex` and `antigravity` | The exact name of one of that tool's models; it is required |
| Effort | `low`, `medium`, `high`, `xhigh`, `max` or `default`; for `codex` any effort that the model has; none for `antigravity`, which has the effort inside the model name |

If you leave out the model or effort of a `claude` line, or write `default`, the helper keeps its built-in one.
A `codex` line without an effort uses the model's own default.

### Helpers in Codex or Antigravity

```ini
[mixed]
developer = codex, gpt-5.6-luna, high
reviewer  = claude, opus, high
security  = antigravity, gemini-4-neon-high
```

The main session stays in Claude Code and starts such a helper in its own tool.
The helper gets the same instructions, project memory, taste and brief as in Claude, and its report comes back to the main session.
A role's limits are the same in every tool: a reviewer in Codex cannot edit your code either.
After you edit the file by hand or in the panel, start a new session, because the main session learns at its start how to reach the other tool.
A team you make by chatting with `/firstwright:fleet` counts at once.

- **Only your own file counts:** a line that sends a helper to another tool works only in your own `~/.config/firstwright/fleet.conf`, so a downloaded project cannot send your code somewhere.
  To use such a team in one project only, keep the preset in your own file and write `use = mixed` in the project's.
  The main session then confirms the team with you once before it builds.
- **When a tool is not ready:** the helper runs in Claude on its built-in model, and you are told.
  Ready means that the tool is installed and signed in, and has a firstwright with its guard on.
- **When a run fails:** the main session gets the reason and the tool's last error lines.
  A run ends after 45 minutes at the latest, unless the main session gives it another limit.
- **Privacy:** the brief, your project memory and the code that the helper reads go to that tool's provider.
  The helper also sees your environment variables, except those of Claude Code and Anthropic.
- **Codex:** the helper works inside Codex's sandbox, without network and without asking you anything.
  What the sandbox forbids fails, so keep a helper that has to download something in Claude.
- **Antigravity:** a project that brings its own hooks, plugins or MCP servers in `.agents/` (or `.agent/`, `_agents/`, `_agent/`) runs no helper there, because Antigravity would start them without asking you.
- **Skills:** the skill slots of `firstwright.conf` count only in Claude.

`fleet.py models codex` and `fleet.py models antigravity` list the models you can use.
They ask the `codex` or `agy` command, so that tool must be installed.

### Add or change a preset from the command line

```sh
python3 plugins/firstwright/scripts/fleet.py create mixed "developer=codex, gpt-5.6-luna, high" "tester=claude, haiku" --use
python3 plugins/firstwright/scripts/fleet.py set developer "claude, opus, high"
```

`create` adds a preset to your own file, or to the project's with `--scope project`, and never changes a preset that exists.
`--use` also puts it in use.
`set` changes one helper in the active preset.
Both refuse a wrong value and then change nothing.
For Codex and Antigravity they also look the model up in the tool's list, and for Codex the effort too.
When that list cannot be read, the line is saved and you are told that the model is unchecked.
`create` names every file it changed.
A name you write into the file yourself is not looked up.

### What wins

What wins, from strongest to weakest:

1. A model or effort you ask for in the chat, each on its own.
2. The active preset, for the helpers it names.
3. The older `model` [plugin option](#older-places), for all other helpers.
4. The helper's built-in model and effort.

With the `model` option on `session`, a helper that the preset does not name always runs on the session's model, whatever you ask for in the chat.

A change to a model or effort counts from the next helper that starts, without a restart.
The main session reads the list of models only when a session starts, so after a change it can show the old ones while your helpers already run on the new ones.

A mistake never stops a helper.
Only the wrong value falls back to the built-in one, and you are told the file and line at session start, in `/firstwright:doctor`, and when a helper it concerns starts.

## Older places

Before `firstwright.conf`, settings lived in three places.
They still count for every setting that the new file does not set, so you do not have to move anything.

| Older place | Setting there | Now |
|---|---|---|
| Plugin options, in `/config` | `tracker`, `designer`, `security_reviewer`, `guard` | The same names in `firstwright.conf` |
| | `model` | A preset in [`fleet.conf`](#fleet-presets) |
| `config.json` | `worktrees`, `keep_main_clean`, `worktree_setup` | `create`, `keep_main_clean` and `setup_command` under `[worktrees]` |
| | `mintask.project`, `github.repo` | `mintask_project` and `github_repo` under `[tickets]` |
| `skills.json` | Skill slots | `[skills]` |

For each setting the first of these that has a value counts:

1. The project's `firstwright.conf`.
2. The project's `config.json` or `skills.json`, in `.firstwright/`.
3. Your own `firstwright.conf`.
4. Your own `config.json` or `skills.json`, in `~/.config/firstwright/`.
5. The plugin option.
6. The default.

To move your settings, run `/firstwright:setup`.
It copies them into `firstwright.conf`, keeps a backup of each JSON file it changes, and never replaces a value that the new file already has.
The mintask project and the GitHub repository also stay in `config.json`, because an older version of the add-ons reads them there.

A later release removes the plugin options.
Antigravity's [model tiers](../adapters/antigravity/README.md#model-tier-customization) stay in `config.json`.

## Worktree files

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

## Skill slots

Claude Code only.
A slot is a place where a role loads a skill that you can swap.

| Role | Slot | Default |
|---|---|---|
| `fullstack-developer` | `test-first` | `firstwright:test-first` |
| `fullstack-developer` | `motion` | Built-in guidance |
| `test-automator` | `browser-testing` | Built-in guidance |
| `ui-designer` | `design` | `impeccable:impeccable` if you have it, else built-in guidance |

Change a slot under `[skills]` in `firstwright.conf`, with `/firstwright:skills`, or in the `/firstwright` pane.
`builtin` means the role's built-in guidance.
More names after the first one, with commas between them, are extra skills for the same slot, such as `design = impeccable:impeccable, my-brand`.
Your own extra skills are never copied into a project's file.

## Context reminder

Claude Code only.
When an agent finishes and your main session is past the percentage in `suggest_compact_at`, firstwright suggests `/compact` or `/clear`.
Set the environment variable `FIRSTWRIGHT_CONTEXT_LIMIT` to a number of tokens to measure against that instead of the whole context window.
For example, `400000` brings the reminder before Claude Code compacts a 1M session by itself.

## Codex and Antigravity

These tools do not load `firstwright.conf` or `fleet.conf`.
You always get all five roles, the guard has no `warn` mode, and tickets are Markdown files.

- **Worktrees.**
  The policy tells the agent to follow the worktree settings it finds in the project's `.firstwright/` folder, in `firstwright.conf` or `config.json`.
- **The guard in Codex.**
  It works only after you [approve its hooks](guard.md#in-codex-approve-the-hooks).
- **Fewer roles.**
  To leave out the optional roles, use the script route for [Codex](../adapters/codex/README.md#advanced-install-with-the-script) or [Antigravity](../adapters/antigravity/README.md#advanced-install-with-the-script).
- **Models in Antigravity.**
  Roles use your session's model unless you set [model tiers](../adapters/antigravity/README.md#model-tier-customization) in `config.json`.

## Transcripts

firstwright does not delete transcripts.
Claude Code does that itself after the number of days in its `cleanupPeriodDays` setting, and `/firstwright:setup` can help you choose one.

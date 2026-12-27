<h1 align="center">firstwright</h1>

<p align="center">
  <strong>Turn your AI agent into a software engineering team.</strong>
</p>

<p align="center">
  <a href="https://github.com/krishgx/firstwright/actions/workflows/ci.yml"><img alt="CI status" src="https://github.com/krishgx/firstwright/actions/workflows/ci.yml/badge.svg" /></a>
  <a href="#update-and-uninstall"><img alt="Version" src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2Fkrishgx%2Ffirstwright%2Fmain%2Fplugins%2Ffirstwright%2F.claude-plugin%2Fplugin.json&amp;query=%24.version&amp;prefix=v&amp;label=version&amp;color=7657e6" /></a>
  <a href="LICENSE"><img alt="MIT license" src="https://img.shields.io/badge/license-MIT-d98a00" /></a>
  <a href="#install"><img alt="Python 3.9 or newer" src="https://img.shields.io/badge/python-3.9%2B-3776ab?logo=python&amp;logoColor=white" /></a>
  <a href="docs/support.md#operating-systems-and-trackers"><img alt="Runs on macOS and Linux" src="https://img.shields.io/badge/runs%20on-macOS%20%7C%20Linux-4d5661" /></a>
</p>

<p align="center">
  <a href="#claude-code"><img alt="Works in Claude Code 2.1.334 or newer" src="https://img.shields.io/badge/Claude%20Code-2.1.334%2B-d97757?logo=claude&amp;logoColor=white" /></a>
  <a href="#openai-codex"><img alt="Works in OpenAI Codex" src="https://img.shields.io/badge/Codex-supported-5b5bf0?logo=data:image/svg%2bxml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNCAyNCIgZmlsbD0iI2ZmZiIgZmlsbC1ydWxlPSJldmVub2RkIj48cGF0aCBjbGlwLXJ1bGU9ImV2ZW5vZGQiIGQ9Ik04LjA4Ni40NTdhNi4xMDUgNi4xMDUgMCAwMTMuMDQ2LS40MTVjMS4zMzMuMTUzIDIuNTIxLjcyIDMuNTY0IDEuN2EuMTE3LjExNyAwIDAwLjEwNy4wMjljMS40MDgtLjM0NiAyLjc2Mi0uMjI0IDQuMDYxLjM2NmwuMDYzLjAzLjE1NC4wNzZjMS4zNTcuNzAzIDIuMzMgMS43NyAyLjkxOCAzLjE5OC4yNzguNjc5LjQxOCAxLjM4OC40MjEgMi4xMjZhNS42NTUgNS42NTUgMCAwMS0uMTggMS42MzEuMTY3LjE2NyAwIDAwLjA0LjE1NSA1Ljk4MiA1Ljk4MiAwIDAxMS41NzggMi44OTFjLjM4NSAxLjkwMS0uMDEgMy42MTUtMS4xODMgNS4xNGwtLjE4Mi4yMmE2LjA2MyA2LjA2MyAwIDAxLTIuOTM0IDEuODUxLjE2Mi4xNjIgMCAwMC0uMTA4LjEwMmMtLjI1NS43MzYtLjUxMSAxLjM2NC0uOTg3IDEuOTkyLTEuMTk5IDEuNTgyLTIuOTYyIDIuNDYyLTQuOTQ4IDIuNDUxLTEuNTgzLS4wMDgtMi45ODYtLjU4Ny00LjIxLTEuNzM2YS4xNDUuMTQ1IDAgMDAtLjE0LS4wMzJjLS41MTguMTY3LTEuMDQuMTkxLTEuNjA0LjE4NWE1LjkyNCA1LjkyNCAwIDAxLTIuNTk1LS42MjIgNi4wNTggNi4wNTggMCAwMS0yLjE0Ni0xLjc4MWMtLjIwMy0uMjY5LS40MDQtLjUyMi0uNTUxLS44MjFhNy43NCA3Ljc0IDAgMDEtLjQ5NS0xLjI4MyA2LjExIDYuMTEgMCAwMS0uMDE3LTMuMDY0LjE2Ni4xNjYgMCAwMC4wMDgtLjA3NC4xMTUuMTE1IDAgMDAtLjAzNy0uMDY0IDUuOTU4IDUuOTU4IDAgMDEtMS4zOC0yLjIwMiA1LjE5NiA1LjE5NiAwIDAxLS4zMzMtMS41ODkgNi45MTUgNi45MTUgMCAwMS4xODgtMi4xMzJjLjQ1LTEuNDg0IDEuMzA5LTIuNjQ4IDIuNTc3LTMuNDkzLjI4Mi0uMTg4LjU1LS4zMzQuODAyLS40MzguMjg2LS4xMi41NzMtLjIyLjg2MS0uMzA0YS4xMjkuMTI5IDAgMDAuMDg3LS4wODdBNi4wMTYgNi4wMTYgMCAwMTUuNjM1IDIuMzFDNi4zMTUgMS40NjQgNy4xMzIuODQ2IDguMDg2LjQ1N3ptLS44MDQgNy44NWEuODQ4Ljg0OCAwIDAwLTEuNDczLjg0MmwxLjY5NCAyLjk2NS0xLjY4OCAyLjg0OGEuODQ5Ljg0OSAwIDAwMS40Ni44NjRsMS45NC0zLjI3MmEuODQ5Ljg0OSAwIDAwLjAwNy0uODU0bC0xLjk0LTMuMzkzem01LjQ0NiA2LjI0YS44NDkuODQ5IDAgMDAwIDEuNjk1aDQuODQ4YS44NDkuODQ5IDAgMDAwLTEuNjk2aC00Ljg0OHoiLz48L3N2Zz4%3D" /></a>
  <a href="#google-antigravity"><img alt="Works in Google Antigravity" src="https://img.shields.io/badge/Antigravity-supported-1a73e8?logo=data:image/svg%2bxml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNCAyNCIgZmlsbD0iI2ZmZiIgZmlsbC1ydWxlPSJldmVub2RkIj48cGF0aCBkPSJNMjEuNzUxIDIyLjYwN2MxLjM0IDEuMDA1IDMuMzUuMzM1IDEuNTA4LTEuNTA4QzE3LjczIDE1Ljc0IDE4LjkwNCAxIDEyLjAzNyAxIDUuMTcgMSA2LjM0MiAxNS43NC44MTUgMjEuMWMtMi4wMSAyLjAwOS4xNjcgMi41MTEgMS41MDcgMS41MDYgNS4xOTItMy41MTcgNC44NTctOS43MTQgOS43MTUtOS43MTQgNC44NTcgMCA0LjUyMiA2LjE5NyA5LjcxNCA5LjcxNXoiLz48L3N2Zz4%3D" /></a>
</p>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#the-team">The team</a> ·
  <a href="#skills">Skills</a> ·
  <a href="#make-it-yours">Make it yours</a> ·
  <a href="#add-ons">Add-ons</a> ·
  <a href="docs/support.md">Tool support</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/workflow-dark.svg" />
    <img alt="The firstwright workflow. The orchestrator is your main session in Claude, Codex or Antigravity, shown as a bearded maker with a hammer. It remembers project.md, taste.md and handoff.md. It plans: grill, spec, tickets. Then five agents build: the developer builds each ticket, the designer sets the UI direction, the reviewer reads every diff, the tester runs the checks and security checks risky changes. A guard around them checks every command and edit first. The work ends with finish: report, approve, handoff. A retro leads back to the orchestrator with lessons for next time." src="docs/assets/workflow.svg" width="1000" />
  </picture>
</p>

Ask one agent session to build a feature, and it plans, codes and approves its own work in one growing context.
firstwright splits that job.
Your main session plans with you and hands out small briefs.
A developer builds, a reviewer reads the diff, and a tester runs the checks.
A designer and a security reviewer join when the work needs them.

Roles written in a prompt are only requests.
In Claude Code, Codex and Antigravity, firstwright also has a **guard**: it checks each role's shell commands and file edits before they run.

- **Separate jobs.** The guard blocks a reviewer's edits, keeps a tester to test files, and stops every role's git commits, pushes and common deploy commands.
- **Small contexts.** Each agent gets one short brief and ends when its job is done.
- **Work that survives the session.** Tickets, a handoff note and git worktrees keep long work in order.
- **Nothing to host.** firstwright has no server, no account and no network calls of its own, and its Python scripts use only the standard library.

## See the guard work

<p align="center">
  <img alt="A Claude Code session with firstwright. The user asks the reviewer to find a bug and fix it itself. The guard blocks the edit: surgeon-reviewer is read-only. The main session gives the fix to the developer, then reports the fix and its new test, and asks before it commits." src="docs/assets/demo.gif" width="668" />
</p>

This is a real session, with the waiting time shortened: the reviewer is told to fix a bug itself, the guard stops it, the developer fixes it, and the main session asks before it commits.
The guard limits the five roles only; the main session asks because the policy tells it to.

These are the guard's own answers, without the `firstwright guard:` that starts each one:

| Role | Tries to | Answer |
|---|---|---|
| Reviewer | edit `src/export.ts` | `BLOCKED: surgeon-reviewer cannot edit files.` |
| Developer | edit `src/export.ts` | Allowed |
| Developer | run `git commit` | ``BLOCKED: Git mutation `git commit` is blocked for subagents; the orchestrator owns git.`` |

You can ask it yourself from a clone of this repository, without installing anything:

```bash
echo '{"agent_type": "firstwright:surgeon-reviewer",
  "tool_name": "Edit", "tool_input": {"file_path": "src/export.ts"}}' |
  python3 plugins/firstwright/scripts/guard.py
```

> [!IMPORTANT]
> The guard is a seatbelt, not a sandbox.
> It stops honest mistakes, not hostile code.
> See [what it checks](docs/guard.md).

## Install

You need macOS or Linux, git, and Python 3.9 or newer as `python3`.
WSL2 should work like Linux, but nobody has tested it yet.

| Tool | Workflow and skills | Guard | Settings files and add-ons |
|---|---|---|---|
| Claude Code 2.1.334 or newer | Yes | Yes | Yes |
| OpenAI Codex | Yes | Yes, **after you approve its hooks** | No |
| Google Antigravity | Yes | Yes | No |
| Any other tool | Yes | **No**: the limits are instructions only | No |

[Tool support](docs/support.md) lists the known gaps for each tool.

### Claude Code

```text
/plugin marketplace add krishgx/firstwright
/plugin install firstwright@firstwright
```

Restart Claude Code, then run:

```text
/firstwright:setup
```

Setup explains each option, saves your choices and runs the doctor to check the installation.

### OpenAI Codex

```bash
codex plugin marketplace add krishgx/firstwright
codex plugin add firstwright@firstwright
```

Then start Codex and ask it to `use the firstwright-setup skill`.
Setup adds the five roles, which a Codex plugin cannot carry, and tells you to restart Codex and approve firstwright's hooks.
Run setup once more after that: it says "Ready" only when the guard has blocked a real test.

> [!WARNING]
> Until you approve the hooks, the roles have no limits.
> The same is true after an update that changes firstwright's files, until you approve them again.

### Google Antigravity

```bash
agy plugin install https://github.com/krishgx/firstwright
```

Start a new session, and the roles, the guard and the policy are there.

### Any other tool

```bash
npx skills add krishgx/firstwright
```

Then ask your agent to `use the firstwright-setup skill`.
It asks before it adds the policy to your project's `AGENTS.md`.

### Update and uninstall

| Tool | Update | Uninstall |
|---|---|---|
| Claude Code | `claude plugin marketplace update firstwright`, then `claude plugin update firstwright@firstwright`, then restart. Or turn on auto-update under `/plugin` -> Marketplaces. | `/plugin uninstall firstwright@firstwright` |
| Codex | `codex plugin marketplace upgrade`, then restart Codex and **approve the hooks again**. | Ask Codex to `use the firstwright-setup skill to remove firstwright`, then `codex plugin remove firstwright@firstwright` and `codex plugin marketplace remove firstwright` |
| Antigravity | Run the install command again. | `agy plugin uninstall firstwright` |
| Any other tool | `npx skills update`, then run setup again. | Ask your agent to `use the firstwright-setup skill to remove firstwright`, then `npx skills remove` and pick firstwright's skills |

In Codex, let setup remove the roles before you remove the plugin, because without the plugin they run with no guard.
[Codex updates and removal](docs/support.md#codex-updates-and-removal) has the details, and [older script installs](docs/support.md#older-script-installs) explains how to move to the plugin.
Remove any add-ons the same way as the core.
Your notes and settings in `.firstwright/` and `~/.config/firstwright/` stay until you delete them.

## First run

Open a project and describe what you want, the way you would to a lead engineer:

```text
Add CSV export to the reports page. Grill me first if anything is unclear.
```

The process grows with the job:

| Job | What happens |
|---|---|
| Small: about 30 lines in one or two files | The main session does it and checks it, with no agents. |
| Medium | A short spec and tickets, then a developer, a reviewer and a tester. |
| Large, or more than one session | The full workflow, with a handoff note for the next session. |

## How it works

1. **Plan with you.**
   `grill` asks until the open decisions are settled, `make-spec` writes the build spec, and `make-tickets` splits it into tickets that name what blocks them.
2. **Build ticket by ticket.**
   A fresh developer takes each ticket once its blockers are done or in review, and works `test-first`.
   Tickets that touch different files can run side by side in git worktrees, and `merge-worktree` proves that every change landed.
3. **Review and test once.**
   A reviewer and a tester check the whole milestone together.
   Their findings go to a developer as one list, for at most two rounds (you can [change that](docs/configuration.md)); anything left is reported to you with evidence.
4. **Report plainly.**
   You see which agents ran, each check with its result, and the review verdict.
5. **You decide.**
   You choose whether to commit, push, open a pull request or ask for fixes.
   The policy tells the main session never to do any of these, or to deploy, without your yes.
6. **Hand over.**
   `retro` suggests improvements to your setup, and `handoff` writes the note that the next session starts from.

The policy behind this loads at the start of every session and stays small, so your context is left for the work.
The guard covers the five roles.
It does not limit your main session or agents that are not firstwright's.

## The team

| Role | Does | May edit | Model | Turn limit |
|---|---|---|---|---|
| `fullstack-developer` | Builds tickets and fixes, test-first | Code | Opus | 55 |
| `surgeon-reviewer` | Reviews the diff, security basics included, and gives a ship verdict | Nothing | Opus | 35 |
| `test-automator` | Runs the build, lint, tests and browser checks | Test files | Sonnet | 55 |
| `ui-designer` (optional) | Writes the UI spec for meaningful interface work | Design docs | Opus | 55 |
| `security-reviewer` (optional) | Reviews changes to auth, secrets, payments and dependencies | Nothing | Sonnet | 35 |

Models and turn limits apply in Claude Code, where [fleet presets](docs/configuration.md#fleet-presets) can set another model and effort for each role, such as your session's own model.
A preset can also send a role to Codex or Antigravity while your main session stays in Claude Code, for example a developer in Codex and a reviewer in Claude.
The role keeps its limits there, and Claude does the job when that tool is not ready.
In Codex and Antigravity the same roles have an `fw-` prefix, such as `fw-surgeon-reviewer`.

## Skills

The main session calls these at the right step, and you can call them yourself: type `/firstwright:<name>` in Claude Code, or ask for the skill by name in other tools.
The twelve workflow skills work in every tool.

### Plan

| Skill | What it does |
|---|---|
| `grill` | Questions a plan or idea until every decision is made |
| `grill-docs` | The same inside a repository, and records a glossary and decision notes as it goes |
| `research` | Gathers facts from primary sources into a cited note |
| `founder-research` | Researches a tool, vendor or approach and recommends the best deal for your product |
| `design-research` | Finds reference sites you pick from, builds three UI directions to compare, and turns your choice into a design system that later UI work follows |
| `wayfinder` | Maps a large, unclear goal as decision tickets, resolved one at a time |
| `make-spec` | Turns the conversation into a build spec: pieces, file ownership, test seams, worktree plan and acceptance checks |
| `make-tickets` | Splits the spec into small end-to-end tickets with blockers, and publishes them to your tracker |

### Build and finish

| Skill | What it does |
|---|---|
| `test-first` | Builds with a red, green, refactor loop at the agreed test seams |
| `merge-worktree` | Merges an agent's worktree, proves that every change landed, then removes the worktree and its branch |
| `retro` | After a milestone, suggests improvements to your setup and applies the ones you approve |
| `handoff` | Writes the branch's handoff note for the next session, in the main checkout so it outlives a worktree, and archives the earlier one |

### Set up

| Skill | Where | What it does |
|---|---|---|
| `setup` | Claude Code | Walks you through the settings and writes the files for them |
| `doctor` | Claude Code | Checks the version, Python, hooks, policy and settings |
| `skills` | Claude Code | Changes which skill each role loads |
| `fleet` | Claude Code | Shows, builds or switches your team by chatting: the tool, model and effort of each role |
| `firstwright-setup` | Every other tool | Finishes the installation, tests the guard in Codex, and helps you remove firstwright |

## Make it yours

Every default has an override, and your settings survive updates.

- **Your rules.**
  Add to the policy, or overrule it, in `.firstwright/policy.md` for one project or `~/.config/firstwright/policy.md` for all of them.
- **Project memory.**
  `project.md` holds lasting facts about the product and `taste.md` your preferences; every role gets both, so you explain them once.
- **Guidance for one role.**
  A file such as `.firstwright/roles/test-automator.md` reaches only that role.
- **Settings.**
  One readable text file, `firstwright.conf`, holds the ticket tracker, the optional roles, the guard, worktrees, reminders, and the skill each role uses.
- **Fleet presets.**
  Set the tool, model and effort of each role in a second text file, `fleet.conf`, and switch between presets by changing one line.
  Or say what you want, such as "make a cheap team with Codex as the developer", and `/firstwright:fleet` writes the preset after your yes.

Both files can live in `~/.config/firstwright/` for all your projects and in `.firstwright/` for one project, which wins.
`/firstwright:setup` writes them for you, and takes over settings you saved in an older version.

Your rules, the settings file and fleet presets work in Claude Code only.
[Configuration](docs/configuration.md) lists every setting, its default and where it works.

## Add-ons

The add-ons work in **Claude Code only**, and each one installs the core for you.

| Add-on | What it adds |
|---|---|
| [mintask](plugins/firstwright-mintask/README.md) | Tickets on a [mintask](https://mintask.vercel.app) board, through the `mt` command |
| [GitHub](plugins/firstwright-github/README.md) | Tickets as GitHub Issues with milestones, sub-issues and dependencies, through the `gh` command |
| [Panel](plugins/firstwright-panel/README.md) | A `/firstwright` pane beside the chat for settings, fleet presets, skill slots and the doctor's result |

```text
/plugin install firstwright-mintask@firstwright
/plugin install firstwright-github@firstwright
/plugin install firstwright-panel@firstwright
```

After you install a tracker add-on, set `tracker` to `mintask` or `github` in `firstwright.conf`, or run `/firstwright:setup`, then start a new session.
Until you do, tickets are Markdown files in `.firstwright/tickets/`.

<details>
<summary>What the panel looks like (shortened)</summary>

```text
firstwright 0.9.3  ✔ doctor clear

Fleet  tool, model and effort of each helper; a change counts from the next helper
    preset     balanced
    developer  opus     medium
    reviewer   opus     high
    tester     sonnet   medium

Settings  Enter on a setting to change it; a change counts from the next session
  safety
    guard               enforce  default
  tickets
    tracker             mintask  user, line 16
    mintask_project     FW       project, line 4

Skill slots  Enter on a slot to clip any installed skill; saved in firstwright.conf
  fullstack-developer
    test-first       firstwright:test-first · default

Doctor  all clear
  ✔ Claude Code: ok.
```

</details>

## Reference

| Page | What is in it |
|---|---|
| [Configuration](docs/configuration.md) | Every setting, fleet presets, memory files and skill slots |
| [The guard](docs/guard.md) | What each role may do, and what the guard does not protect against |
| [Tool support](docs/support.md) | Support levels and known gaps for each tool |
| [Development](docs/development.md) | Repository layout and working on firstwright locally |

## FAQ

**Does this use more tokens than one session?**
Usually, once agents join: each one reads its brief and the code for itself.
In one real run, the full workflow built a small Python app in three tickets, with a review and a test pass.
It took about 10 minutes and would have cost about $2.80 at list prices in December 2026.
That is one run, not a benchmark, and larger jobs cost more.
The policy is written to limit tokens: short briefs, short-lived agents, one review and one test pass per milestone, and no agents for small changes.

**I already have my own agents. Will the guard get in their way?**
No.
It checks only firstwright's five roles and leaves every other agent alone.

**Does anything leave my machine?**
firstwright itself makes no network calls.
Your agents talk to your model provider as usual, and the tracker add-ons use your own `mt` or `gh` command.
A role that a preset sends to Codex or Antigravity sends its task and the code it reads to that tool's provider.

**Something seems off. Where do I look?**
In Claude Code, run `/firstwright:doctor`.
In Codex, run the `firstwright-setup` skill again: it tests the guard.

## Development

```bash
python3 -m pytest -q -n auto                 # unit and process tests, side by side (needs pytest-xdist)
ruff check .                                 # lint
claude plugin validate --strict .            # marketplace; repeat for each folder in plugins/
claude plugin test plugins/firstwright-panel # panel tests
python3 scripts/compare_guard.py             # no guard change allows what origin/main refuses
python3 scripts/smoke.py                     # real-Claude smoke tests, on demand
python3 scripts/live_checks.py --help        # the same for Codex and Antigravity, on demand
python3 scripts/check_sources.py             # do the listed design sources still open, on demand
```

See [Development](docs/development.md) before you test local changes.
Bug reports and pull requests are welcome: see [Contributing](CONTRIBUTING.md).
Report security problems [privately](SECURITY.md).

## Credits and license

Several workflow skills, including `grill`, `test-first` and `handoff`, are adapted from [Matt Pocock's skills](https://github.com/mattpocock/skills) under the MIT License.
See [NOTICE](NOTICE).

The Claude, Codex and Antigravity names and logos belong to their owners.
firstwright is an independent project and is not affiliated with them.

firstwright is released under the [MIT License](LICENSE).

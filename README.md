<div align="center">

# firstwright

### Turn one Claude Code session into a small, disciplined engineering team.

**You plan with the main session. Specialist agents build, review and test. A guard keeps each one in its lane.**

[![CI](https://github.com/krishgx/firstwright/actions/workflows/ci.yml/badge.svg)](https://github.com/krishgx/firstwright/actions/workflows/ci.yml)
[![MIT license](https://img.shields.io/badge/license-MIT-f4c430?style=flat-square)](LICENSE)
[![Claude Code 2.1.334+](https://img.shields.io/badge/Claude%20Code-2.1.334%2B-d97757?style=flat-square)](https://docs.claude.com/en/docs/claude-code)
[![Python stdlib only](https://img.shields.io/badge/python-stdlib%20only-3776ab?style=flat-square&logo=python&logoColor=white)](#requirements)

[Quick start](#quick-start) · [How it works](#how-it-works) · [The team](#the-team) · [Skills](#workflow-skills) · [Options](#options) · [Support matrix](#support-matrix) · [Make it yours](#make-it-yours) · [FAQ](#faq)

<code>/plugin marketplace add krishgx/firstwright</code>

</div>

<br />

<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/workflow-dark.svg" />
    <img alt="firstwright workflow: plan with grill, spec and tickets; the main session orchestrates developer, reviewer, tester, designer and security agents through build, review and fix; a guard checks every agent action against its role." src="docs/assets/workflow.svg" width="1200" />
  </picture>
</div>

---

Ask a single Claude session to build a real feature and it plans, codes, reviews its own work and declares victory, all in one ever-growing context.
firstwright splits that job the way a good team does.

The main session becomes the **orchestrator**.
It grills you until the decisions are clear, writes a short spec, splits it into tickets, and briefs **specialist agents** that each do one thing: a developer that builds test-first, a reviewer that reads the diff and gives a ship verdict, a tester that runs the build, lint, tests and browser checks.
A designer and a security reviewer join only when the work calls for them.

Every agent gets a small, self-contained brief and a short life, so contexts stay small and token costs stay sane.
A **guard** hook checks every shell command and file edit an agent makes against its role before it runs: the reviewer cannot edit code, the tester can only touch test files, and no agent can commit, push or deploy.
Those calls stay with you and the orchestrator.

firstwright is a set of Claude Code plugins, and its core also installs in Codex, Antigravity and other tools.
There is no server, no account and no network call of its own: just a policy, five agents, sixteen skills and a few small Python scripts that use only the standard library.

## Quick start

### Install

**Claude Code**

```text
/plugin marketplace add krishgx/firstwright
/plugin install firstwright@firstwright
/firstwright:setup
```

Restart Claude Code before the third line.
Setup explains each option, saves your choices and runs the doctor to confirm every hook fired.

**OpenAI Codex**

```bash
codex plugin marketplace add krishgx/firstwright
codex plugin add firstwright@firstwright
```

Then start Codex and ask it to `use the firstwright-setup skill`.
Setup adds the five roles, which a Codex plugin cannot carry, and tells you to restart Codex and approve firstwright's hooks.
**Until you approve the hooks, the roles have no limits.**
Run setup once more after that: it says "Ready" only when the guard has blocked a real test.

**Google Antigravity**

```bash
agy plugin install https://github.com/krishgx/firstwright
```

Start a new session, and the roles, the guard and the policy are there.

**Any other tool**

```bash
npx skills add krishgx/firstwright
```

Then ask your agent to `use the firstwright-setup skill`.
It asks before it adds the policy to your project's `AGENTS.md`.
You get the full workflow and skills, but these tools have no role guard, so the limits on each role are instructions only.

If you installed firstwright in Codex or Antigravity with the scripts before, run setup after installing the plugin.
It finds what the scripts left behind and offers to remove it.

### Update and uninstall

| Tool | Update | Uninstall |
|---|---|---|
| Claude Code | `claude plugin marketplace update firstwright`, then `claude plugin update firstwright@firstwright`, then restart. Or turn on auto-update under `/plugin` -> Marketplaces. | `/plugin uninstall firstwright@firstwright` |
| Codex | `codex plugin marketplace upgrade`, then restart Codex and **approve the hooks again**. | Ask Codex to `use the firstwright-setup skill to remove firstwright`, then `codex plugin remove firstwright@firstwright` and `codex plugin marketplace remove firstwright` |
| Antigravity | Run the install command again. | `agy plugin uninstall firstwright` |
| Any other tool | `npx skills update`, then run setup again. | Ask your agent to `use the firstwright-setup skill to remove firstwright`, then `npx skills remove` and pick firstwright's skills |

In Codex, an update that changes firstwright's files switches its hooks off until you approve them again, and the roles have no limits until then.
Codex shows "Hooks need review" at the next start.
After you approve, the roles update themselves; a role you edited is kept, and you are told that a new version exists.
When you uninstall in Codex, let setup remove the roles first, because without the plugin they run with no guard.
If the plugin is already gone, delete the `fw-*.toml` files in `~/.codex/agents` (or `$CODEX_HOME/agents`).

### Add-ons (optional, Claude Code only)

```text
/plugin install firstwright-mintask@firstwright   # track tickets on a mintask board
/plugin install firstwright-github@firstwright    # track tickets in GitHub Issues via gh
/plugin install firstwright-panel@firstwright     # a /firstwright pane for options, workflow defaults, skill slots, and doctor
```

Each add-on installs the core for you.

### Try it

Open a project and describe what you want, the way you would to a lead engineer:

```text
Add CSV export to the reports page. Grill me first if anything is unclear.
```

The orchestrator scales the process to the job.
A small fix (about 30 lines in one or two files) is done inline with no agents.
A medium change gets a short spec, tickets, a developer, a reviewer and a tester.
A large or multi-session piece of work gets the full flow, with a handoff note so the next session picks up where this one stopped.

## How it works

1. **The policy loads at session start.**
   A SessionStart hook injects the orchestration policy, the role table built from your options, and your own policy addenda.
   It is kept under a fixed character budget, so it never crowds out your work.
2. **You plan together.**
   `grill` or `grill-docs` settles open decisions, `make-spec` writes the build spec with test seams and acceptance checks, and `make-tickets` publishes it as one milestone of tracer-bullet tickets with blocking edges.
3. **Agents build in frontier order.**
   Each ticket starts as soon as its blockers are in review or done.
   The orchestrator plans parallel git worktrees (either automatically or after asking you, depending on your `worktrees` preference), and `merge-worktree` proves every change landed before it removes one.
4. **Review and test run once per milestone, on the combined diff.**
   Findings go to one fresh developer as a single list, with at most two fix rounds before anything left over is reported with evidence.
5. **You get a plain report and the final say.**
   The report names which agents ran, every check with its result and the review verdict.
   After you approve (with branch-aware commit, push, PR and merge options), the orchestrator checks the backlog, offers a `retro` to improve the setup, and writes `.firstwright/handoff.md`.

Throughout, the orchestrator never commits, pushes, opens a PR, merges, deploys or runs a destructive command without asking you first.

## The team

| Agent | Model | Does | Can edit | Turn cap |
|---|---|---|---|---|
| `fullstack-developer` | Opus | Implements briefs and fixes, test-first | Code; no git or deploy | 55 |
| `surgeon-reviewer` | Opus | Reviews the diff, including security basics; gives a ship verdict | Nothing | 35 |
| `test-automator` | Sonnet | Build, typecheck, lint, full suite, browser checks | Test files only | 55 |
| `ui-designer` (optional) | Opus | UI spec and design direction for meaningful UI work | Design docs only | 55 |
| `security-reviewer` (optional) | Sonnet | A separate pass for auth, sessions, secrets, payments and dependency changes | Nothing | 35 |

Set `model` to `session` and every agent uses your main session's model instead.

## Workflow skills

Every skill runs as `/firstwright:<name>`, or the orchestrator calls it at the right step.

| Skill | What it does |
|---|---|
| `grill` | Stress-tests a plan or idea with relentless questions until every decision is made. |
| `grill-docs` | The in-repo version: also records a glossary and decision notes as it goes. |
| `research` | Gathers plain facts from primary sources into a cited note. |
| `founder-research` | Researches a tool, vendor or approach like a founding engineer and recommends the best deal. |
| `wayfinder` | Maps a foggy, multi-session goal as decision tickets resolved one at a time. |
| `make-spec` | Turns the conversation into a build spec: pieces, file ownership, test seams, worktree plan, acceptance checks. |
| `make-tickets` | Splits the spec into tracer-bullet tickets with blocking edges and publishes them to your tracker. |
| `test-first` | Red, green, refactor at the spec's agreed test seams. |
| `merge-worktree` | Merges an agent's worktree, proves every file matches, then removes the worktree and its branch. |
| `retro` | After a milestone, improves the setup (addenda, skill slots, instruction files, checks) for next time. |
| `handoff` | Writes `.firstwright/handoff.md` so a fresh session picks up cleanly (archiving prior copies). |
| `setup`, `doctor` | Walk through the options; check that every piece is installed and every hook fires. |
| `skills` | Change agent skill slots (visual clipping also in `/firstwright` panel). |

## Options

Change options with `/plugin configure firstwright@firstwright` (or `/plugin`, Installed, firstwright, Configure).
They also show in `/config`.

| Option | Default | Choices |
|---|---|---|
| `tracker` | `none` | `none` keeps one Markdown file per milestone in `.firstwright/tickets/`; `mintask` needs `firstwright-mintask`; `github` needs `firstwright-github`. |
| `designer` | `true` | Include the `ui-designer` agent. |
| `security_reviewer` | `true` | Include the `security-reviewer` agent. |
| `model` | `defaults` | `defaults`: each agent uses its own model. `session`: every agent uses the main session's model. |
| `guard` | `enforce` | `enforce` blocks out-of-role actions; `warn` reports them without blocking. |

Transcript retention uses Claude Code's native `cleanupPeriodDays` setting (configured in `/firstwright:setup`).
Workflow defaults (`worktrees: auto | ask`, `keep_main_clean`, `worktree_setup`) live in `.firstwright/config.json` (editable in `/firstwright:setup` or the `/firstwright` panel).

## Support matrix

Support levels: **Full** = blocks shell, edit, and write before they run, knows which role is acting, and loads policy each session; **Partial** = blocks actions with missing role identity or surface caveats; **Advisory** = workflow instructions (`AGENTS.md`) and skills (`.agents/skills/`) with no runtime blocker.

| Category | Target | Support level | Notes and known gaps |
|---|---|---|---|
| **Claude Code** | CLI, tmux, JetBrains, VS Code, Desktop local, Agent SDK (default) | **Full** | Reference runtime: hooks, `agent_type`, plugins, `AskUserQuestion`, and `/firstwright` panel. SDK hosts passing `settingSources: []` skip plugins. |
| | Web (`claude.ai/code`) and Cloud | **Full (manual upload)** | Add the marketplace at `claude.ai/customize/plugins`; user `SessionStart` hooks do not run. |
| | Headless (`claude -p`) and CI | **Full (watch)** | Works today without `--bare`; `--bare` skips all hooks. |
| | Desktop SSH and Desktop WSL | **Partial / None** | Desktop SSH sometimes omits plugin hooks; Desktop WSL does not load plugins. Use the CLI inside SSH/WSL2 instead. |
| **Other agent tools** | OpenAI Codex (`codex`) | **Full** | Live-verified on `codex-cli 0.179.0`. Install the plugin, then run setup. The guard is off until you approve the hooks, and again after an update. `write_stdin` skips hooks, so the guard blocks roles from opening interactive shells. |
| | Google Antigravity (`agy`) | **Full** | Live-verified on `agy 1.6.2`. Install the plugin. Per-role model tiers need the [script route](adapters/antigravity/README.md). Plugin hooks in the IDE are not verified. |
| | OpenCode (`opencode` v2+) | **Advisory** (Full-ready) | Live-verified `tool.execute.before` carries `agent` and fails closed; reads `AGENTS.md` and `.agents/skills/`. No TS adapter shipped yet. |
| | Grok Build (`grok`), Copilot CLI | **Advisory** | Live spikes recorded in `notes/research/harness-support.md`. Both read `AGENTS.md` and `.agents/skills/`; no runtime adapter shipped yet. |
| | Gemini CLI, Windsurf, Cline, Roo Code, Kiro, Aider, Goose, others | **Advisory** | `npx skills add krishgx/firstwright`, then the setup skill. Gemini CLI and Aider read `AGENTS.md` only after a setting; setup tells you which. |
| **Operating systems** | macOS (incl. stock Python 3.9), Linux, WSL2 | **Full** | Native Windows shells are unsupported (use WSL2). |
| **Trackers** | `none` (Markdown), `mintask`, `github` (`gh`) | **Full** | `mintask` and `github` are add-ons for Claude Code only; every other tool uses `none`. All implement the 6-op `trackers/contract.md` and plug into script-driven `tracker_sync.py`. |

## Make it yours

firstwright is opinionated, but every opinion has an override that survives plugin updates.

- **Policy addenda.**
  Add your own rules in `~/.config/firstwright/policy.md` (all projects) or `.firstwright/policy.md` (one project).
  The project file wins over the user file, and both win over the built-in policy where they conflict.
- **Skill slots.**
  Agents load swappable skills: the developer's `test-first` and `motion`, the tester's `browser-testing`, the designer's `design`.
  `/firstwright:skills` (or the `/firstwright` panel) clips any installed skill to a slot, at user or project level.
- **Project memory, role addenda, and learned taste.**
  Keep stable product context, architecture, hard invariants, and key doc pointers in `.firstwright/project.md` (<= 2,000 chars) and settled preferences in `taste.md` (<= 1,500 chars); both auto-load into the orchestrator and every subagent. Add role-specific guidance in `.firstwright/roles/<role>.md` or `~/.config/firstwright/roles/<role>.md`, and deterministic workflow switches in `.firstwright/config.json`.

## Add-ons

### firstwright-mintask

Tracks tickets on a [mintask](https://mintask.vercel.app) board through the `mt` CLI.
Set `tracker` to `mintask`; the first publish asks once for the board's project key and saves it in the project's `.firstwright/config.json`.
See [its README](plugins/firstwright-mintask/README.md).

### firstwright-github

Tracks tickets in GitHub Issues through the `gh` CLI (GitHub Milestones, sub-issues via `--parent`, dependencies via `--add-blocked-by`, hidden `<!-- fw-ref: ... -->` markers, comments, and `fw:*` status labels + open/closed state).
Set `tracker` to `github`; it uses the current repository's GitHub remote by default or an explicit `owner/repo` in `.firstwright/config.json`.
See [its README](plugins/firstwright-github/README.md).

### firstwright-panel

Registers `/firstwright` and opens a pane beside the chat with plugin options, editable workflow defaults (`worktrees`, `keep_main_clean`), each agent's skill slots, and the doctor result.
The pane holds no logic of its own: every value comes from the core's scripts.

```text
firstwright 0.6.0
Options  also in /config
  tracker: mintask
  designer: true (default)
  guard: enforce (default)
Skill slots  Enter on a slot to change it at user or project level
  fullstack-developer
    test-first       firstwright:test-first
    motion           builtin · default
  ui-designer
    design           impeccable:impeccable
Doctor
  ✔ Claude Code: 2.1.337, minimum 2.1.334: ok.
  ✔ Python for hooks: `python3`, Python 3.12.6: ok.
```

See [its README](plugins/firstwright-panel/README.md).

## Requirements

- macOS, Linux, or Windows via WSL2 (native Windows shells are not supported).
- Claude Code 2.1.334 or newer, or one of the other tools in the [support matrix](#support-matrix).
- Python 3.9 or newer as `python3` (stock macOS Python 3.9 works; hooks use only the standard library).
- git, for worktrees and diff review.
- For the mintask add-on: the mintask CLI, installed and logged in.

In Claude Code, run `/firstwright:doctor` at any time to check all of it.

## FAQ

<details>
<summary><strong>Is the guard a sandbox?</strong></summary>

No.
firstwright trusts the repository you run it in.
The guard is an honest-mistake seatbelt that stops out-of-role actions and common slips, such as a reviewer "quickly fixing" a bug or a developer committing on its own.
No agent may change firstwright's own configuration or Claude Code's: the Claude config folder (`~/.claude/` or `CLAUDE_CONFIG_DIR`), `~/.claude.json`, and the project's `.claude/` and `.mcp.json`, while agent worktrees stay writable.
For untrusted repositories or protection against adversarial prompt injection, use Claude Code's native `/sandbox` and permission controls.

</details>

<details>
<summary><strong>Does this use more tokens than one session?</strong></summary>

It is built to use fewer per unit of finished work.
Tokens grow with turns times context size, so the policy keeps every context small: short self-contained briefs, short-lived agents, one review and one test pass per milestone, and no agents at all for small changes.

</details>

<details>
<summary><strong>Does anything leave my machine?</strong></summary>

firstwright itself makes no network calls.
Your agents talk to your model provider as usual, and the mintask add-on talks to mintask through your own `mt` CLI.

</details>

<details>
<summary><strong>I already have my own agents or a hand-built setup.</strong></summary>

Agents firstwright does not own are never touched by the guard.
If you ever need the legacy `agentfw` migration script, it is archived at git tag `v0.3.6`.

</details>

<details>
<summary><strong>How do I uninstall?</strong></summary>

See [Update and uninstall](#update-and-uninstall) for each tool, and remove any add-ons the same way.
Your addenda in `~/.config/firstwright/` and any `.firstwright/` project folders stay until you delete them.

</details>

## Development

```bash
python3 -m pytest -q -n auto                 # unit and process tests, side by side (needs pytest-xdist)
ruff check .                                 # lint
claude plugin validate --strict .            # marketplace; repeat for each folder in plugins/
claude plugin test plugins/firstwright-panel # panel tests
python3 scripts/compare_guard.py             # no guard change allows what origin/main refuses
python3 scripts/smoke.py                     # real-Claude smoke tests, on demand
python3 scripts/live_checks.py --help        # the same for Codex and Antigravity, on demand
```

The guard comparison covers `guard_core.py`, not the adapters.
If it fails, fix the guard so that it refuses the printed cases again, or, when a case is allowed on purpose, list it with a reason in `scripts/guard_intended.json` (`--help` shows the format).
A new rule in the guard needs a case in `scripts/guard_cases.py`.

For quick local tries without installing, start Claude Code with `--plugin-dir plugins/firstwright`.
If you install a local folder as a Claude Code marketplace, Claude runs that marketplace in place from whatever branch and working tree are checked out there.
Keep a separate clone for your installed day-to-day marketplace so editing this repository does not break your live Claude sessions.
Bump `version` in a plugin's `plugin.json` for every change users should get; Claude Code only updates on a new version.

| Folder | Holds |
|---|---|
| `plugins/firstwright` | The core: policy, agents, skills, hooks and scripts. |
| `plugins/firstwright-mintask` | The mintask tracker add-on. |
| `plugins/firstwright-github` | The GitHub Issues tracker add-on (`gh`). |
| `plugins/firstwright-panel` | The `/firstwright` pane. |
| `adapters/codex` | The OpenAI Codex Full runtime adapter. |
| `adapters/antigravity` | The Google Antigravity Full runtime adapter. |
| `tests`, `scripts`, `tools` | The test suite, the smoke runner and a terminal driver for panel screenshots. |

Bug reports and pull requests are welcome: [open an issue](https://github.com/krishgx/firstwright/issues).

## Credits

Several workflow skills (including `grill`, `test-first` and `handoff`) are adapted from [Matt Pocock's skills](https://github.com/mattpocock/skills), used under the MIT License.
See [NOTICE](NOTICE).

## License

[MIT](LICENSE)

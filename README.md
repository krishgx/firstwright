<h1 align="center">firstwright</h1>

<p align="center">
  <strong>Turn your AI coding agent into a guarded software engineering team.</strong>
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
  <a href="#see-it-in-action">Demo</a> ·
  <a href="#install">Install</a> ·
  <a href="#how-it-works">Workflow</a> ·
  <a href="#the-team">The team</a> ·
  <a href="#hooks-and-the-guard">Hooks &amp; guard</a> ·
  <a href="#customize">Customize</a> ·
  <a href="#skills">Skills</a> ·
  <a href="#add-ons">Add-ons</a> ·
  <a href="#faq">FAQ</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/workflow.svg" />
    <img alt="The firstwright workflow. The orchestrator is your main session in Claude, Codex or Antigravity, shown as a bearded maker with a hammer. It remembers project.md, taste.md and handoff.md. It plans: grill, spec, tickets. Then five agents build: the developer builds each ticket, the designer sets the UI direction, the reviewer reads every diff, the tester runs the checks and security checks risky changes. A guard around them checks every command and edit first. The work ends with finish: report, approve, handoff. A retro leads back to the orchestrator with lessons for next time." src="docs/assets/workflow-dark.svg" width="900" />
  </picture>
</p>

One agent planning, coding, testing, and approving its own work burns context fast and grades its own homework.
**firstwright** keeps your main session as the **orchestrator** (plan, delegate, integrate, ask before git/deploy) while five specialist roles build, design, review, test, and audit security.

- **Enforced guard, not polite prompts.** Fail-closed hooks block out-of-role edits, git mutations, deploys, and recursive agent spawns in Claude Code, Codex, and Antigravity.
- **Persistent project memory.** `project.md`, `taste.md`, `policy.md`, and branch-scoped `handoff.md` auto-load into the orchestrator and every role.
- **Mixed-provider fleets.** Orchestrate roles across **Claude**, **Codex**, and **Antigravity** from Claude Code with per-role model and effort presets.
- **Safe parallel worktrees.** Disjoint tickets build side by side with `.worktreeinclude` + `setup_command` and land atomically via `merge-worktree`.
- **Work that goes on at night.** [`/firstwright:autopilot`](#autopilot-work-while-you-sleep) settles every decision with you in the evening, builds the approved tickets on a separate branch, and reports in the morning.
- **Zero infrastructure.** No server, no account, no network calls of its own; stdlib Python 3.9+ only.

---

## See it in action

<p align="center">
  <img alt="A real Claude Code session with firstwright, sped up. The user asks for CSV export, a month filter and a printable page, all with tests. The orchestrator writes four tickets and starts three agents at once: two developers and a designer. Then a reviewer, a security reviewer and a tester check the work at the same time. The user tells the reviewer to fix a bug itself, and the guard blocks the edit: surgeon-reviewer is read-only. Next, one developer fixes the findings while another builds the page, followed by a final review and test and one last fix. The session ends with a report (11 agents ran, 44 tests pass) and an approval question: commit, push and open a PR, commit locally, approve without a commit, or request fixes." src="docs/assets/demo-orchestrator.gif" width="840" />
</p>

In this real session (waiting time cut), one request becomes four tickets and 11 agent runs:
1. **Build in parallel:** two developers and a designer start at once, each on its own ticket.
2. **Review in parallel, under guard:** reviewer, security reviewer, and tester check the result together. Told to fix a bug itself, the reviewer tries, and the guard blocks the edit.
3. **Fix, recheck, and ask:** developers fix the findings and build the designed page, a final review and test follow, and the orchestrator reports and waits for your decision. Nothing is committed before that.

> [!IMPORTANT]
> The guard is a seatbelt against honest mistakes, not a sandbox. It limits firstwright's five roles only, never other agents, and your main session only during an [autopilot](#autopilot-work-while-you-sleep) night. For untrusted repos, use `/sandbox` or `--sandbox`. See [docs/guard.md](docs/guard.md).

---

## Install

Requires **macOS or Linux**, **git**, and **Python 3.9+** as `python3` (WSL2 should work like Linux, untested; native Windows shells unsupported).

| Tool | Workflow &amp; skills | Guard | Memory &amp; role rules | Config files &amp; add-ons |
|---|---|---|---|---|
| **Claude Code 2.1.334+** | Yes | Yes | Auto-loaded | Yes |
| **OpenAI Codex** | Yes | After approving hooks | Auto-loaded | Markdown tickets only |
| **Google Antigravity** | Yes | Yes | Auto-loaded | Markdown + model tiers |
| **Any other tool** | Yes | None (advisory only) | Via `AGENTS.md` | Markdown tickets only |

See [Tool support](docs/support.md) for IDE, web, headless, and CI caveats.

### Claude Code

```text
/plugin marketplace add krishgx/firstwright
/plugin install firstwright@firstwright
```

Restart Claude Code, then run `/firstwright:setup` to generate `firstwright.conf`, starter `fleet.conf`, worktree defaults, `.worktreeinclude`, and `.firstwright/project.md`, and verify with `/firstwright:doctor`.

### OpenAI Codex

```bash
codex plugin marketplace add krishgx/firstwright
codex plugin add firstwright@firstwright
```

Start Codex and ask it to `use the firstwright-setup skill`. Setup writes the five `fw-*.toml` roles, prompts you to restart and approve hooks, then runs a live guard probe before reporting **Ready**.

> [!WARNING]
> Roles run unguarded in Codex until you approve hooks, and again after any update that changes firstwright's files ("Hooks need review").

### Google Antigravity

```bash
agy plugin install https://github.com/krishgx/firstwright
```

Start a new session: the five `fw-*` roles, fail-closed hooks, skills, and policy load automatically.

### Any other tool

```bash
npx skills add krishgx/firstwright
```

Ask your agent to `use the firstwright-setup skill` to add the portable policy to `AGENTS.md` (asks before writing).

### Update and uninstall

<details>
<summary>Show update and uninstall commands for each tool</summary>

- **Claude Code:** `claude plugin marketplace update firstwright && claude plugin update firstwright@firstwright`, then restart (or turn on auto-update under `/plugin` -> Marketplaces). Uninstall with `/plugin uninstall firstwright@firstwright`.
- **OpenAI Codex:** `codex plugin marketplace upgrade`, restart, and **approve hooks again** (role files auto-update while keeping roles you edited). Uninstall via `use the firstwright-setup skill to remove firstwright` first, then `codex plugin remove firstwright@firstwright` and `codex plugin marketplace remove firstwright`. See [Codex updates and removal](docs/support.md#codex-updates-and-removal).
- **Google Antigravity:** re-run `agy plugin install https://github.com/krishgx/firstwright`. Uninstall with `agy plugin uninstall firstwright`.
- **Any other tool:** `npx skills update`, then re-run `firstwright-setup`. Uninstall via `use the firstwright-setup skill to remove firstwright`, then `npx skills remove`.

Your files in `.firstwright/` and `~/.config/firstwright/` stay until you delete them. Migrating from an older script install? See [older script installs](docs/support.md#older-script-installs).

</details>

---

## How it works

Open a project and describe the job like you would to a lead engineer:

```text
Add CSV export to the reports page. Grill me first if anything is unclear.
```

Process scales with the job:

| Job size | What runs |
|---|---|
| **Small** (~30 lines, 1 to 2 files) | Main session builds and verifies inline. No subagents. |
| **Medium** | Short spec and tickets, then developer, reviewer, and tester. |
| **Large / multi-session** | Full workflow (`wayfinder`, research, `design-research`), worktrees, and handoff. |

### The 6-stage lifecycle

1. **Plan:** `grill` / `grill-docs` settles decisions, `make-spec` defines ownership, test seams, and worktrees, and `make-tickets` publishes small tickets with blocking edges.
2. **Build in worktrees:** fresh `fullstack-developer` runs build ready tickets `test-first`. Parallel slices run in worktrees bootstrapped by `.worktreeinclude` and `setup_command` (with `check_port.py` checking `127.0.0.1` and `::1`), then land atomically into the active checkout via `merge-worktree` (dry-run overlap check, 3-way merge, verification, rollback, cleanup).
3. **Review and test once:** `surgeon-reviewer` and `test-automator` run in parallel on the combined diff (plus `security-reviewer` on auth, secrets, payments, crypto, or deps). Merged findings loop back for at most `max_fix_rounds` (default `2`, range `1` to `5`).
4. **Plain report:** lists every role run, exact checks with results, and the ship verdict.
5. **Approval gate:** never commits, pushes, opens/merges PRs, or deploys without your yes. Saying yes to a PR merge (or merging it) approves its finished tickets and moves completed tickets and milestones to `done` without asking twice.
6. **Retro and handoff:** `retro` (toggleable via `offer_retro`) proposes up to 3 environment fixes and graduates repeated preferences into `taste.md`; `handoff` writes `.firstwright/handoffs/branches/<branch>.md` in the main checkout so it survives worktree deletion and auto-loads next session.

---

## Autopilot: work while you sleep

`/firstwright:autopilot` (Claude Code only) builds your tickets overnight.
You make every decision in the evening, it builds alone, and you approve the result in the morning.

1. **Evening, with you:** it sorts your open tickets, asks every open question in one go, and proves that your checks pass.
   One yes starts the night.
2. **Night, alone:** it builds one ticket after the other in a separate worktree, each with a fresh developer and an independent reviewer.
   A script, not Claude, decides when a ticket is finished: it runs your checks itself and wants a good review of exactly that code.
3. **Morning, with you:** one page opens in your browser: what needs you, what went wrong, what is finished, and pictures of what changed.
   You merge it, ask for changes, or leave it.

| Command | What it does |
|---|---|
| `/firstwright:autopilot` | Plans the night with you, and starts it after one yes |
| `/firstwright:autopilot plan` | Only plans; nothing starts |
| `/firstwright:autopilot continue` | Goes on with a night whose session was closed |
| `/firstwright:autopilot report` | Shows the report of the last night, also after a crash |
| `/firstwright:autopilot stop` | Ends the night now and writes the report |

**When something comes up**

| At night | What happens |
|---|---|
| A small question | It decides by your `taste.md` and writes the choice down for you |
| A bigger question, or two hours on one ticket | The ticket is set aside with one question, its work is kept on a branch, and the next one starts |
| A usage limit or no internet | It waits, and goes on by itself |
| You closed the session | Open it again and type `/firstwright:autopilot continue` |

**What it leaves alone**

- It works on its own branch, `night/<date>`, with local commits only.
  It does not push, merge, publish or deploy, does not use databases on other computers, and leaves your own checkout as it is.
- It changes none of your settings, and other sessions work as always.
  Its limits count only for the session that builds the night and its helpers, and end when you write there after the night is over.
- The limits are a seatbelt against honest mistakes, not a sandbox.

**What it needs:** tickets that are ready, checks that pass, auto mode, and a computer that is plugged in with the lid open.
Start with two or three tickets.
The [autopilot guide](docs/autopilot.md) has the details.

---

## The team

In Codex and Antigravity, roles use an `fw-` prefix (for example `fw-surgeon-reviewer`).

| Role | Does | May edit | Default (Claude Code) |
|---|---|---|---|
| `fullstack-developer` | Builds tickets and fixes, `test-first` | Project code (no git commits) | Opus · 55 turns |
| `surgeon-reviewer` | Reviews diffs + security basics, ship verdict | Nothing (read-only) | Opus · 35 turns |
| `test-automator` | Runs build, lint, test suites, browser checks | Test files, logs, git-ignored output | Sonnet · 55 turns |
| `ui-designer` *(optional)* | Runs `design-research`, writes UI specs | Design docs (`DESIGN.md`, `docs/design/`, `notes/design/`, `.impeccable/`, `PRODUCT.md`) | Opus · 55 turns |
| `security-reviewer` *(optional)* | Audits auth, secrets, payments, crypto, deps | Nothing (read-only) | Sonnet · 35 turns |

In Claude Code, [`fleet.conf`](#2-fleet-presets-and-mixed-providers-fleetconf) can assign any role to **Codex** or **Antigravity** while keeping the same guard, memory, and automatic Claude fallback.

---

## Hooks and the guard

### Five automatic hooks

| Hook | Script | What it does |
|---|---|---|
| `SessionStart` | `session_start.py` | Loads policy, fleet preset, workflow defaults, `project.md`, `taste.md`, `policy.md`, branch `handoff.md`, active tickets/worktrees, and post-compact recovery pointers within a **9,500-char budget** (overflow turns into read-first pointers; `policy.md` gets priority). |
| `PreToolUse` | `guard.py`, `agent_model.py`, `gate_hook.py` | Refuses to close a milestone that the tester has not passed. Enforces the fail-closed role guard on shell/edit tools and applies `fleet.conf` model and effort overrides (including `session` tracking `/model`) to `Agent` calls. |
| `PermissionRequest` | `night_ask.py` | Only while an autopilot night runs in this session: refuses what would wait for you, so that the night goes on. Otherwise it does nothing. |
| `SubagentStart` | `subagent_start.py` | Injects the role's skill slots, test limit and `testing.md` (developer and tester), `project.md`, `taste.md`, and `roles/<role>.md`, and runs live tracker sync (`in_progress`). |
| `SubagentStop` | `subagent_stop.py` | Syncs tracker verdicts/status and checks real token usage to suggest `/compact` (`60%` mid-milestone) or `/clear` (`75%` or clean boundary). |

### What the guard enforces

Claude Code, Codex, and Antigravity share one rules engine (`guard_core.py`) that **fails closed** on hook errors.

| Role | Action | Guard response |
|---|---|---|
| `surgeon-reviewer` | edit `src/export.ts` | `BLOCKED: surgeon-reviewer cannot edit files.` |
| `test-automator` | edit `tests/export.test.ts` | Allowed |
| `fullstack-developer` | run `git commit` | ``BLOCKED: Git mutation `git commit` is blocked for subagents; the orchestrator owns git.`` |

Blocked across **every** role:
- **Git mutations:** `commit`, `push`, `pull`, `merge`, `rebase`, `reset`, `checkout`, `switch`, `worktree`, `apply` (developers may still stage).
- **Deploys, publish, PRs:** `vercel`, `netlify`, `fly`, `kubectl`, `terraform`, `helm`, `pulumi`, `npm publish`, `cargo publish`, `twine upload`, `gh pr create|merge`, `gh release create` (read-only verbs like `plan`, `get`, `status`, `gh pr view` stay allowed).
- **Nested agents &amp; config tampering:** invoking `claude`, `codex`, `agy`, `run_helper.py`, `fleet.py`, or editing `.claude/`, `.mcp.json`, `.firstwright/policy.md`, user tool configs, or files outside the project (temp files allowed).
- **Codex extras:** blocks bare interactive shells/REPLs (`write_stdin` skips hooks) and supports `FIRSTWRIGHT_ROLE=<role>` for single-role `codex exec` runs.

Set `guard = warn` in `~/.config/firstwright/firstwright.conf` to audit without blocking. Try it locally without installing:

```bash
echo '{"agent_type":"firstwright:surgeon-reviewer","tool_name":"Edit","tool_input":{"file_path":"src/export.ts"}}' | python3 plugins/firstwright/scripts/guard.py
```

---

## Customize

Edit readable files directly, run CLI helpers (`settings.py`, `fleet.py`, `skills_cmd.py`), chat with `/firstwright:setup`, `/firstwright:fleet`, and `/firstwright:skills`, or tweak live in the [`/firstwright` panel](#add-ons). Every override survives plugin updates.

<p align="center">
  <img alt="Customizing firstwright in a real Claude Code session, sped up. The /firstwright panel shows the fleet, every setting with its file and line, the skill slots, and a clear doctor check. The user asks for Codex as developer and Claude Opus as reviewer. firstwright lists the Codex models, says that Claude covers the developer until Codex is set up, and saves the team only after a yes. The panel then shows the new team. Last, the designer's design slot changes to a project skill, saved in firstwright.conf." src="docs/assets/demo-customize.gif" width="840" />
</p>

### File layout and precedence

```text
~/.config/firstwright/          # User scope: all projects ($XDG_CONFIG_HOME)
├── firstwright.conf            # Settings (team, safety, tickets, worktrees, testing, skills)
├── fleet.conf                  # Team presets (provider, model, effort per role)
├── policy.md                   # Personal policy overrides
├── taste.md                    # Personal preferences
└── roles/<role>.md             # Personal guidance for one role

<your-repo>/
├── .worktreeinclude            # Git-ignored files copied into new worktrees (.env)
└── .firstwright/               # Project scope: wins over user scope line by line
    ├── firstwright.conf        # Project settings
    ├── fleet.conf              # Project preset choice or Claude-only presets
    ├── project.md              # Product, architecture, invariants (<= 2,000 chars)
    ├── taste.md                # Project preferences (<= 1,500 chars)
    ├── testing.md              # Test commands, services, and what a test must never do (<= 1,500 chars)
    ├── policy.md               # Project policy rules (<= 4,000 chars combined)
    ├── roles/<role>.md         # Project guidance for one role
    ├── tickets/                # Markdown milestone tickets (when tracker = none)
    ├── autopilot/              # Plans and reports of night runs (git-ignored)
    └── handoffs/branches/      # Branch handoffs (git-ignored, survives worktrees)
```

> [!NOTE]
> **Zero-trust repo boundaries:** a project's `.firstwright/` cannot disable your `guard`, cannot turn off `fleet.ask = yes`, cannot route roles to another provider (cross-provider lines work in `~/.config/firstwright/fleet.conf` only), and cannot symlink memory files outside the repo. Disabling `security_reviewer` or changing `[tickets]` triggers a one-time alert at session start.

### 1. Settings (`firstwright.conf`)

Claude Code only. Run `/firstwright:setup` for a commented starter file (it also migrates older `config.json`, `skills.json`, and plugin options with backups). Include only the lines you change:

```ini
[team]
designer = on
security_reviewer = on

[safety]
guard = enforce                # enforce | warn (user scope only)

[tickets]
tracker = none                 # none | mintask | github
mintask_project =              # e.g. FW
github_repo =                  # owner/name; blank uses current repo remote

[worktrees]
create = ask                   # ask | auto
keep_main_clean = no           # yes puts every developer in a worktree
setup_command = npm ci         # run in every new worktree

[workflow]
max_fix_rounds = 2             # 1 to 5
offer_retro = yes              # yes | no
require_tester = yes           # a milestone closes only after the tester passed it

[testing]
max_test_processes = auto      # auto fits your CPU and memory, or 1 to 99
max_browser_processes = auto   # the same for browser tests
unit_framework = auto          # auto | vitest | jest | pytest (new setups only)
browser_framework = auto       # auto | playwright | cypress | webdriverio | selenium

[autopilot]
stop_at = 07:00                # when a night run stops
open_report = yes              # opens the morning page in your browser

[reminders]
context = on                   # /compact and /clear hints after subagents
suggest_compact_at = 60
suggest_clear_at = 75

[skills]
test_first = firstwright:test-first
motion = builtin
testing = firstwright:test-run
browser_testing = builtin
design = impeccable:impeccable # comma-separated extras allowed
```

Invalid lines never crash firstwright: only that line is ignored and reported by file and line at session start and in `/firstwright:doctor`.

### 2. Fleet presets and mixed providers (`fleet.conf`)

Claude Code only (for Antigravity tiers `inherit`/`flash_lite`/`flash`/`pro`, see [Antigravity model tiers](adapters/antigravity/README.md#model-tier-customization)).

```ini
[fleet]
use = balanced                 # preset name, or default
ask = no                       # yes confirms preset once before building

# role = provider, model, effort
[balanced]
developer = claude, opus, medium
reviewer  = claude, opus, high
tester    = claude, sonnet, medium
designer  = claude, opus, high
security  = claude, sonnet, high

[cheap]
developer = claude, sonnet, medium
reviewer  = claude, sonnet, high
tester    = claude, haiku

[mixed]
developer = codex, gpt-5.6-luna, high
reviewer  = claude, opus, high
security  = antigravity, gemini-4-neon-high
```

- **Build by chatting:** `/firstwright:fleet` understands requests like *"make a cheap team"* or *"developer on Codex, reviewer on Claude Opus"*, checks live model lists (`fleet.py models codex|antigravity`) and readiness (`outside.py ready`), and saves only after your yes.
- **Hot-reload:** model/effort edits apply on the next role without restarting. New cross-provider routing takes effect immediately when created via `/firstwright:fleet` (or on next session if edited by hand/panel).
- **Values:** Claude models `opus`, `sonnet`, `haiku`, `fable`, `session` (follows `/model`), or `default`; efforts `low`, `medium`, `high`, `xhigh`, `max`, or `default` (Antigravity encodes effort in the model name).

### 3. Project memory, taste, and rules

Write context once; every role gets it automatically:

| File | Cap | Purpose | Loaded in |
|---|---|---|---|
| `.firstwright/project.md` | 2,000 chars | Product, architecture, hard invariants, doc pointers | Claude Code, Codex, Antigravity |
| `taste.md` *(user &amp; project)* | 1,500 chars | Settled style/workflow preferences (`retro` graduates repeats after 2 to 3 sessions) | Claude Code, Codex, Antigravity |
| `policy.md` *(user &amp; project)* | 4,000 chars total | Rules extending or overriding built-in policy (highest budget priority) | Claude Code |
| `roles/<role>.md` *(user &amp; project)* | No fixed cap | Guidance scoped to one role (e.g. `roles/surgeon-reviewer.md`) | Claude Code, Codex, Antigravity |

```markdown
<!-- .firstwright/project.md -->
Acme Reports: B2B analytics (Next.js App Router + Postgres + Drizzle).
- API routes live in `src/app/api/`; never import DB clients in Client Components.
- Exports must stream and call `requireTenant()`.
- Checks: `pnpm typecheck && pnpm lint && pnpm test`.
```

```markdown
<!-- .firstwright/taste.md -->
- Prefer small pure functions and early returns over class hierarchies.
- Keep UI calm and high-contrast; avoid decorative gradients.
```

### 4. Skill slots

Claude Code only. Swap or stack skills onto roles without touching agent files:

| Role | Slot | Default |
|---|---|---|
| `fullstack-developer` | `test-first` | `firstwright:test-first` |
| `fullstack-developer` | `motion` | `builtin` |
| `test-automator` | `testing` | `firstwright:test-run` |
| `test-automator` | `browser-testing` | `builtin` |
| `ui-designer` | `design` | `impeccable:impeccable` (falls back to `builtin`) |

Update via `/firstwright:skills`, the `/firstwright` panel, or `[skills]` in `firstwright.conf` (add comma-separated extras like `design = impeccable:impeccable, my-brand`).

Full reference, precedence, and `FIRSTWRIGHT_CONTEXT_LIMIT`: [docs/configuration.md](docs/configuration.md).

---

## Skills

Called automatically at the right stage, or directly via `/firstwright:<name>` in Claude Code (or by name in other tools).

### Plan

| Skill | Scope | What it does |
|---|---|---|
| `grill` | All tools | Interviews a plan or idea until every open decision is settled |
| `grill-docs` | All tools | Same inside a repo, recording a glossary and decision notes as it goes |
| `research` | All tools | Gathers facts from primary sources into a cited note |
| `founder-research` | All tools | Compares tools, vendors, and approaches against your constraints and recommends a pick |
| `design-research` | All tools | Web + native iPhone/Android: screenshots 6 to 8 reference sites, builds 3 UI mockup directions, locks winner into `DESIGN.md` |
| `wayfinder` | All tools | Maps a large, foggy multi-session goal into sequential decision tickets |
| `make-spec` | All tools | Writes a build spec: pieces, file ownership, test seams, worktree plan, acceptance checks |
| `make-tickets` | All tools | Splits a spec into small tickets with blocking edges and publishes to your tracker |

### Build and finish

| Skill | Scope | What it does |
|---|---|---|
| `test-first` | All tools | Red, green, refactor loop at the agreed test seams |
| `test-run` | All tools | How the tester checks a change: plan, run within limits, use it like a real user, report with proof |
| `merge-worktree` | All tools | Dry-run overlap preflight, 3-way merge into active checkout, verification + rollback, cleanup |
| `retro` | All tools | Post-milestone retro (rule-of-two, 3-item cap): backs up files, updates `taste.md`, drafts upstream issues |
| `autopilot` | Claude Code | Plans a night of tickets with you, builds them unattended, and reports in the morning |
| `handoff` | All tools | Saves branch handoff note in main checkout (survives worktree deletion) and archives the previous one |

### Setup and management

| Skill | Scope | What it does |
|---|---|---|
| `setup` | Claude Code | Guided wizard for `firstwright.conf`, `fleet.conf`, worktrees, `project.md`, context hygiene, `doctor` |
| `doctor` | Claude Code | Read-only check of version, Python 3.9+, hooks, char budget, config syntax, tracker, skill slots |
| `skills` | Claude Code | Lists, swaps, or stacks installed skills on role skill slots |
| `fleet` | Claude Code | Shows, builds, validates, and switches team presets by chatting |
| `firstwright-setup` | Other tools | Finishes install, probes Codex guard, cleans up old script installs, and removes firstwright safely |

Tracker add-ons also ship `firstwright-mintask:tracker` and `firstwright-github:tracker` implementing the 6-op [tracker contract](plugins/firstwright/trackers/contract.md).

---

## Add-ons

**Claude Code only.** Each add-on installs the `firstwright` core automatically.

| Add-on | What it adds |
|---|---|
| [firstwright-mintask](plugins/firstwright-mintask/README.md) | Syncs milestones and tickets with a [mintask](https://mintask.vercel.app) board via `mt` (`tracker = mintask`) |
| [firstwright-github](plugins/firstwright-github/README.md) | Syncs GitHub Issues with milestones, native sub-issues, blocked-by deps, and `fw:*` labels via `gh` (`tracker = github`) |
| [firstwright-panel](plugins/firstwright-panel/README.md) | Live `/firstwright` side pane for **Fleet**, **Settings** (with file/line sources), **Skill slots**, and **Doctor** |

```text
/plugin install firstwright-mintask@firstwright
/plugin install firstwright-github@firstwright
/plugin install firstwright-panel@firstwright
```

Set `tracker = mintask` or `tracker = github` under `[tickets]` in `firstwright.conf` (or run `/firstwright:setup`) and restart. Otherwise tickets live as Markdown files in `.firstwright/tickets/`.

The [panel in action](#customize) is shown under Customize.

---

## Reference

| Guide | Contents |
|---|---|
| [Configuration](docs/configuration.md) | Every `firstwright.conf` and `fleet.conf` option, precedence, memory caps, `FIRSTWRIGHT_CONTEXT_LIMIT` |
| [Autopilot](docs/autopilot.md) | What a night run needs, does, and never does; usage limits and closed sessions |
| [The guard](docs/guard.md) | Role permissions, blocked commands, `warn` mode, Codex hook approval, seatbelt limits |
| [Tool support](docs/support.md) | Full, Partial, and Advisory matrices for Claude Code, Codex, Antigravity, and other tools |
| [Development](docs/development.md) | Repo layout, local plugin testing, sync scripts, release checklist |

---

## FAQ

**Does this use more tokens than one session?**
Usually, once roles join. One real 3-ticket run (build, review, test) took ~10 minutes and cost ~$2.80 at December 2026 list prices (one data point, not a benchmark). Small changes skip subagents, briefs stay short, review/test runs once per milestone, and `fleet.conf` lets you tune cheaper models.

**Can a cloned repo weaken my guard or route code to another provider?**
No. See the [zero-trust repo boundaries](#file-layout-and-precedence): `guard` and cross-provider fleet lines are read from `~/.config/firstwright/` only, `fleet.ask = yes` cannot be disabled by a repo, and symlinked notes outside the repo are rejected.

**What works in Codex and Antigravity vs Claude Code?**
Codex (after approving hooks) and Antigravity get **Full** support: all five `fw-*` roles, the same fail-closed guard, all thirteen workflow skills, live Markdown tracker sync, and auto-loaded `project.md`, `taste.md`, and `roles/<role>.md`. `firstwright.conf`, `fleet.conf`, skill slots, autopilot, and add-ons are Claude Code only.

**Will the guard interfere with my own custom agents?**
No. It inspects firstwright's five roles only.

**Does anything leave my machine?**
firstwright itself makes zero network calls. Agents talk to your model provider as usual, tracker add-ons call local `mt` or `gh`, and cross-provider roles send their brief, memory, and read files to that tool's provider.

**Something seems off. Where do I look?**
Run `/firstwright:doctor` in Claude Code, or re-run `firstwright-setup` in Codex to re-probe the guard.

---

## Development

```bash
python3 -m pytest -q -n auto                 # unit and process tests (needs pytest-xdist)
ruff check .                                 # lint
claude plugin validate --strict .            # marketplace; repeat for each folder in plugins/
claude plugin test plugins/firstwright-panel # panel tests
python3 scripts/compare_guard.py             # no guard change allows what origin/main refuses
python3 scripts/smoke.py                     # real-Claude smoke tests, on demand
python3 scripts/live_checks.py --help        # Codex and Antigravity live checks, on demand
python3 scripts/check_sources.py             # verify design-research reference URLs, on demand
```

See [Development](docs/development.md) before testing local changes. Contributions welcome ([CONTRIBUTING.md](CONTRIBUTING.md)); report security issues [privately](SECURITY.md).

## Credits and license

Several workflow skills (`grill`, `test-first`, `retro`, `handoff`) are adapted from [Matt Pocock's skills](https://github.com/mattpocock/skills) under the MIT License; see [NOTICE](NOTICE).
The Claude, Codex, and Antigravity names and logos belong to their owners; firstwright is an independent project.
Released under the [MIT License](LICENSE).

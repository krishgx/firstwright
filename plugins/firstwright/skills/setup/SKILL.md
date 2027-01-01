---
name: setup
description: "For Claude Code only: walk the user through firstwright's setup using structured choices: Python 3.9+, settings in firstwright.conf (tracker, optional roles, guard, worktrees, tests), moving older settings there, fleet presets in fleet.conf, .worktreeinclude for .env files, Claude Code cleanupPeriodDays and context settings, skill slots, and doctor verification. Use when the user runs /firstwright:setup, has just installed or updated the firstwright plugin in Claude Code, or asks how to configure it there. In any other tool, use firstwright-setup instead."
---

# firstwright setup

Guide the user through the steps below using `AskUserQuestion` (2 to 4 crisp options, recommended first) at every choice point.
Never edit Claude Code's own settings files silently; give exact copyable snippets for them.
Save firstwright settings only after confirmation, with the scripts below.

## 1. Platform and Python 3.9+

firstwright supports macOS and Linux (WSL2 should work like Linux, but is untested), and runs hooks directly via `python3` (Python 3.9 or newer, stdlib only; stock macOS Python 3.9 works).
Native Windows shells are not supported; recommend WSL2 on Windows.
The doctor (step 6) confirms `python3` is available and >= 3.9.

## 2. Settings (`firstwright.conf`) and fleet presets (`fleet.conf`)

All settings live in `~/.config/firstwright/firstwright.conf` (scope `user`, all projects) and `.firstwright/firstwright.conf` (scope `project`, wins line by line).
First offer to write the user file. It explains every setting, and takes over what the older places hold (plugin options, `config.json`, `skills.json`):

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/settings.py" init --scope user|project --data-dir "${CLAUDE_PLUGIN_DATA}"
```

Offer `--scope project` too when the project has a `.firstwright/config.json` or `.firstwright/skills.json`.
Tell the user what it prints: the files it wrote, what it moved, and the backups.
Then run the same script with `show --data-dir "${CLAUDE_PLUGIN_DATA}"`, sum up the values, and ask which to change.
Save each choice, here and in step 3, with:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/settings.py" set SECTION.KEY VALUE --scope user|project
```

- **`tickets.tracker`**: `none` (Markdown files in `.firstwright/tickets/`), `mintask` or `github`.
  - `mintask` needs `/plugin install firstwright-mintask@firstwright` and a login with the `mt` CLI; its tracker skill asks once for the board's project key.
  - `github` needs `/plugin install firstwright-github@firstwright` and `gh auth login`; it uses the repo's GitHub remote unless `tickets.github_repo` is set.
- **`team.designer`** and **`team.security_reviewer`**: `on` or `off`.
- **`safety.guard`**: `enforce` (blocks out-of-role actions) or `warn` (only reports them); scope `user` only.
- **`autopilot.stop_at`**: when a night run of `/firstwright:autopilot`, which builds approved tickets unattended, stops: `07:00` (default), `06:00`, `08:00` or another time. The user can still choose another time each evening.
- **`testing.max_test_processes`** and **`testing.max_browser_processes`**: how many test processes one test run may use.
  `show` prints the CPU cores, the memory and the numbers that `auto` means on this computer; tell the user these, then offer `auto` (Recommended) or a fixed number.
- **`testing.unit_framework`** (`vitest`, `jest`, `pytest`) and **`testing.browser_framework`** (`playwright`, `cypress`, `webdriverio`, `selenium`): what helpers suggest for a project that has no such tests yet; `auto` (Recommended) lets the helper suggest one.
  A project that has tests keeps its own framework either way.

Offer a starter `fleet.conf`, which sets the model and effort of each helper in presets: for all projects (Recommended), for this project only, or `Skip`.

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/fleet.py" init --scope user|project
```

It never overwrites an existing file; `show` checks one.
Tell the user the path it prints, and that a change counts from the next helper that starts.
To make or change a team, also with Codex or Antigravity, use `firstwright:fleet`.

Also mention marketplace auto-update under `/plugin` -> Marketplaces -> firstwright.

## 3. Worktrees, `.worktreeinclude` and project memory

1. **`worktrees.create`**: the orchestrator always plans the worktrees; ask whether the user prefers:
   - `auto` (Recommended): create planned worktrees without pausing each time.
   - `ask`: show the brief worktree plan and confirm once first.
2. **`worktrees.keep_main_clean`**:
   - `no` (Recommended): let a clean main checkout run one slice while extra parallel slices use worktrees (unrelated dirty files still trigger worktree isolation, so agent edits never mix with WIP).
   - `yes`: keep the main checkout untouched and run every developer in a worktree.
3. **`.worktreeinclude`**: if the repo root has `.env`, `.env.local`, or similar git-ignored env files and no `.worktreeinclude`, offer to create one that lists them, so `worktree_setup.py` copies them into new worktrees.
4. **`worktrees.setup_command`** (scope `project`): inspect lockfiles/manifests (`pnpm-lock.yaml`, `package-lock.json`, `yarn.lock`, `bun.lock*`, `uv.lock`, `pyproject.toml`) and offer a command that installs dependencies in each new worktree (for example `pnpm install --frozen-lockfile --offline`, `uv sync --frozen`, or `Skip`). Quote it as one value.
5. **Project memory (`.firstwright/project.md`, <= 2,000 chars)**: if it is missing, offer to scan the repo's README, manifests, and key docs and draft a concise one (product & target users, architecture/apps, hard project invariants, and pointers to glossary/ADRs/policy docs) that auto-loads into both the orchestrator and every subagent. Save only after user approval.
6. **Test facts (`.firstwright/testing.md`, <= 1,500 chars)**: if it is missing and the project has tests, offer to draft it from the manifest, CI files and instructions, with the sections that the `firstwright:test-run` skill names: commands, services, what a test must never do here, where test data comes from, known slow or flaky tests. It loads for the developer and the tester. No passwords or keys. Save only after user approval.
7. **`[workflow]`**: do not ask; mention once that `workflow.max_fix_rounds` (default 2), `workflow.offer_retro` (default yes) and `workflow.require_tester` (default yes: a milestone closes only after the tester passed its final code) can be changed here too.

## 4. Claude Code cleanup and context hygiene

Use `AskUserQuestion` to guide three optional Claude Code native settings (provide exact settings JSON / env vars so the user can apply or approve them):

1. **Native transcript cleanup (`cleanupPeriodDays`)**: Claude Code natively deletes old session and subagent transcripts after `cleanupPeriodDays` (default 30 days). Offer common choices: `30 days (default)`, `14 days`, `7 days`, or `Skip`.
2. **Auto-compact threshold (`CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`)**: recommend setting `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE=75` (or `80`) so compaction happens cleanly before context gets cramped.
3. **Optional `statusLine` context %**: mention that enabling a Claude Code `statusLine` showing `context_window.used_percentage` makes `/compact` (60%-75% mid-milestone) vs `/clear` (75%+ or milestone boundary) decisions instant.

## 5. Skill slots

Point the user to `/firstwright:skills` (or `/firstwright` if `firstwright-panel` is installed) to view and clip skills onto agent slots (`test-first` slot, `motion` slot, `testing` slot, `browser-testing` slot, `design` slot).

## 6. Verify with doctor

Finish by running `firstwright:doctor` and summarizing any warning in plain words.
Tell the user to start a new session, so that every change counts.

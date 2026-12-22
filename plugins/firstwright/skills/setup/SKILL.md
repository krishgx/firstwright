---
name: setup
description: "For Claude Code only: walk the user through firstwright's setup using structured choices: Python 3.9+, plugin options, workflow defaults (worktrees auto/ask, keep_main_clean), .worktreeinclude for .env files, Claude Code cleanupPeriodDays and context settings, skill slots, and doctor verification. Use when the user runs /firstwright:setup, has just installed or updated the firstwright plugin in Claude Code, or asks how to configure it there. In any other tool, use firstwright-setup instead."
---

# firstwright setup

Guide the user through the steps below using `AskUserQuestion` (2 to 4 crisp options, recommended first) at every choice point.
Never edit Claude Code's own settings files silently; save firstwright workflow defaults only in `.firstwright/config.json` or `~/.config/firstwright/config.json` after confirmation, and give exact copyable snippets for Claude Code settings.

## 1. Platform and Python 3.9+

firstwright supports macOS, Linux, and Windows via WSL2, and runs hooks directly via `python3` (Python 3.9 or newer, stdlib only; stock macOS Python 3.9 works).
Native Windows shells are not supported; recommend WSL2 on Windows.
The doctor (step 6) confirms `python3` is available and >= 3.9.

## 2. Plugin options

Summarize the core plugin options and their defaults:

| Option | What it does | Default |
|---|---|---|
| `tracker` | Where tickets live: `none` writes Markdown files in `.firstwright/tickets/`; `mintask` tracks tickets on a mintask board via `firstwright-mintask`; `github` tracks tickets in GitHub Issues via `firstwright-github` (`gh`). | `none` |
| `designer` | Enables `firstwright:ui-designer` for meaningful UI work. | on |
| `security_reviewer` | Enables `firstwright:security-reviewer` for auth, secrets, payments, permissions, and dependency changes. | on |
| `model` | `defaults` (per-agent model) or `session` (every agent uses your main session model). | `defaults` |
| `guard` | `enforce` (blocks out-of-role actions) or `warn` (logs without blocking). | `enforce` |

- Change plugin options via `/plugin configure firstwright@firstwright` (or `/plugin` -> Installed -> firstwright -> Configure; also visible in `/config`), then restart Claude Code.
- If the user picks `mintask`, remind them to install `/plugin install firstwright-mintask@firstwright` and log in with the `mt` CLI (the `firstwright-mintask:tracker` skill asks once for the board project key on first publish).
- If the user picks `github`, remind them to install `/plugin install firstwright-github@firstwright` and log in with `gh auth login` (uses the current repo's GitHub remote by default, or pin `owner/repo` via `tracker_github.py set-repo`).
- Also remind them to turn on marketplace auto-update under `/plugin` -> Marketplaces -> firstwright if they want automatic updates.

## 3. Workflow defaults and `.worktreeinclude`

Use `AskUserQuestion` to set workflow defaults (saved to `.firstwright/config.json` for this repo or `~/.config/firstwright/config.json` globally):

1. **Worktree handling (`worktrees`)**: explain that the main orchestrator always plans worktrees and work distribution; ask whether the user prefers:
   - `auto` (Recommended): create planned worktrees automatically without pausing each time.
   - `ask`: show the brief worktree plan and confirm once before creating worktrees.
2. **Main checkout isolation (`keep_main_clean`)**:
   - `false` (Recommended): let a clean main checkout run one slice while extra parallel slices use worktrees (unrelated dirty files in the checkout still trigger worktree isolation so agent edits never mix with WIP).
   - `true`: keep the main checkout untouched and run every developer in a worktree.
3. **`.worktreeinclude` & `worktree_setup` bootstrap**:
   - Inspect the repo root for `.env`, `.env.local`, or similar git-ignored env files. If any exist and `.worktreeinclude` is missing, offer via `AskUserQuestion` to create `.worktreeinclude` listing those files so `worktree_setup.py` copies them into new worktrees.
   - Inspect lockfiles/manifests (`pnpm-lock.yaml`, `package-lock.json`, `yarn.lock`, `bun.lock*`, `uv.lock`, `pyproject.toml`) and offer via `AskUserQuestion` to save a `worktree_setup` bootstrap command in `.firstwright/config.json` (for example `pnpm install --frozen-lockfile --offline`, `uv sync --frozen`, or `Skip`) so new worktrees have dependencies ready before developers run checks.
4. **Project memory (`.firstwright/project.md`, <= 2,000 chars)**: if `.firstwright/project.md` is missing, offer via `AskUserQuestion` to scan the repo's README, manifests, and key docs and draft a concise `.firstwright/project.md` (product & target users, architecture/apps, hard project invariants, and pointers to glossary/ADRs/policy docs) that auto-loads into both the orchestrator and every subagent. Save only after user approval.

## 4. Claude Code cleanup and context hygiene

Use `AskUserQuestion` to guide three optional Claude Code native settings (provide exact settings JSON / env vars so the user can apply or approve them):

1. **Native transcript cleanup (`cleanupPeriodDays`)**: Claude Code natively deletes old session and subagent transcripts after `cleanupPeriodDays` (default 30 days). Offer common choices: `30 days (default)`, `14 days`, `7 days`, or `Skip`.
2. **Auto-compact threshold (`CLAUDE_AUTOCOMPACT_PCT_OVERRIDE`)**: recommend setting `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE=75` (or `80`) so compaction happens cleanly before context gets cramped.
3. **Optional `statusLine` context %**: mention that enabling a Claude Code `statusLine` showing `context_window.used_percentage` makes `/compact` (60%-75% mid-milestone) vs `/clear` (75%+ or milestone boundary) decisions instant.

## 5. Skill slots

Point the user to `/firstwright:skills` (or `/firstwright` if `firstwright-panel` is installed) to view and clip skills onto agent slots (`test-first` slot, `motion` slot, `browser-testing` slot, `design` slot).

## 6. Verify with doctor

Finish by running `firstwright:doctor` and summarizing any warning in plain words.

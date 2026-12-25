---
name: tracker
description: "For Claude Code only: run the firstwright tracker contract on GitHub Issues through the gh CLI. Use when firstwright:make-tickets or the orchestrator needs to create a milestone, list the ready frontier, list the backlog, move a ticket, add a note, or link a pull request and the firstwright tracker option is github."
---

# GitHub Issues tracker

This skill is the GitHub Issues adapter for the firstwright tracker contract (the core plugin's `trackers/contract.md`).
It is the only place that names `gh` commands; everything else talks in contract operations.

Run every operation through the script, from the project folder:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tracker_github.py" <command> [--json]
```

Never call `gh issue` directly for these tracker operations.
The script maps the contract onto GitHub Issues cleanly:
- **Milestones & sub-issues**: creates a GitHub Milestone for the milestone ref plus one parent issue, and attaches slice issues with `gh issue edit --parent`.
- **Dependencies**: wires `blocked_by` with `gh issue edit --add-blocked-by`.
- **Refs**: embeds hidden `<!-- fw-ref: REF -->` and `<!-- fw-meta: {...} -->` markers in each issue body.
- **Status**: uses `fw:backlog`, `fw:todo`, `fw:in_progress`, `fw:in_review`, `fw:done` labels plus open/closed issue state (`done` closes; moving away from `done` reopens).
- **Notes & PR links**: stores dated notes as issue comments and updates the metadata + comment on `link-pr`.

## Repository target

By default the script uses the current git repository's GitHub remote (via `gh`).
To pin a specific `OWNER/REPO` (saved as `github_repo` under `[tickets]` in the project's `.firstwright/firstwright.conf`):

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tracker_github.py" set-repo OWNER/REPO
```

The project's `.firstwright/firstwright.conf` wins over the user's `~/.config/firstwright/firstwright.conf`.
In each of these folders, the older `github.repo` in `config.json` counts when the conf file does not set the repository.

## Operations

| Contract operation | Script command | What it runs on GitHub |
|---|---|---|
| Create a milestone (dry run) | `create FILE --dry-run` | Validates JSON and checks existing `<!-- fw-ref: ... -->` issues without mutating |
| Create a milestone | `create FILE` | Ensures labels + GitHub Milestone, creates parent & slice issues, wires `--parent` and `--add-blocked-by` |
| List the ready frontier | `ready [--milestone M]` | Lists open `todo` slice issues whose blockers are all `in_review` or `done` |
| List the backlog | `backlog [--milestone M]` | Lists issues with `fw:backlog` status |
| Move a ticket | `move REF STATUS` | Swaps `fw:*` status label and closes (`done`) or reopens (open statuses) |
| Add a note | `note REF "TEXT"` | Adds an issue comment with `gh issue comment` |
| Link a pull request | `link-pr REF URL` | Records `pr_url` in issue metadata and posts a link comment |
| Show one ticket (read-only) | `show REF` | Returns the contract ticket object and dated notes |

## Errors

When `gh` is missing, logged out, or failing, the script prints `error: ...` with `gh`'s message, exits 1, and changes nothing.
For auth errors, tell the user to run `gh auth login`.
Never retry a failed create without a fresh dry run.

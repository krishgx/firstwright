---
name: tracker
description: "For Claude Code only: run the firstwright tracker contract on a mintask board through the mt CLI. Use when firstwright:make-tickets or the orchestrator needs to create a milestone, list the ready frontier, move a ticket, add a note or link a pull request and the firstwright tracker option is mintask."
---

# mintask tracker

This skill is the mintask adapter for the firstwright tracker contract (the core plugin's `trackers/contract.md`).
It is the only place that names `mt` commands; everything else talks in contract operations.

Run every operation through the script, from the project folder:

```
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tracker_mintask.py" <command> [--json]
```

Never call `mt` directly for these operations.
The script adds what mintask lacks: it refuses existing refs on create, sends tickets without a status as `todo`, addresses tickets as `<KEY>:<ref>`, and maps replies back to refs and dated note strings.

## Before the first operation: the project key

The board's project key is `mintask_project` under `[tickets]` in `firstwright.conf`; the project's `.firstwright/firstwright.conf` wins over the user's `~/.config/firstwright/firstwright.conf`.
In each of these folders, the older `mintask.project` in `config.json` counts when the conf file does not set the key.

1. Run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tracker_mintask.py" project`.
2. If it says no key is set, ask the user once for their mintask project key (like `FW`).
3. Save it with `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tracker_mintask.py" set-project KEY`, which writes it to the project's `.firstwright/firstwright.conf`.

## Operations

| Contract operation | Script command | What it runs on mintask |
|---|---|---|
| Create a milestone (dry run) | `create FILE --dry-run` | `mt import FILE --dry-run --json` |
| Create a milestone | `create FILE` | `mt import FILE --dry-run --json`, then `mt import FILE --json` |
| List the ready frontier | `ready [--milestone M]` | `mt ready --project KEY [--milestone M] --json` |
| List the backlog | `backlog [--milestone M]` | `mt list --project KEY --json` (filtered to `backlog`) |
| Move a ticket | `move REF STATUS` | `mt move KEY:REF STATUS --json` |
| Add a note | `note REF "TEXT"` | `mt note KEY:REF TEXT --json` |
| Link a pull request | `link-pr REF URL` | `mt link KEY:REF --pr URL --json` |
| Show one ticket (read-only) | `show REF` | `mt show KEY:REF --json` |

- `FILE` is the contract's import JSON (or `-` for stdin); its `project` may be left out, and if given it must match the saved key.
- A ticket made on the board itself has no ref: the lists show its board key (like `FW-96`), and every command takes that key as `REF`.
  `create` refuses new refs that look like one.
- `create` refuses when any ref already exists on the board, because `mt import` would overwrite it; pick a new milestone id and try again.
- Add `--json` to any command for the contract's ticket shape: refs (not mintask keys) in `parent` and `blocked_by`, and `notes` as `YYYY-MM-DD: text` strings.

## Errors

When `mt` is missing, logged out or failing, the script prints `error: ...` with mt's own message, exits 1 and changes nothing.
Tell the user the message; for a login problem they run `mt login` themselves.
Never retry a failed create without a fresh dry run.

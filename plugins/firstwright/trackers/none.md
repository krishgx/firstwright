# The none tracker

The `none` tracker needs no tool or account.
It keeps one Markdown file per milestone in the project, at `.firstwright/tickets/<milestone>.md`.
The files are meant to be read and edited by hand, and the script reads every hand edit back.

## Commands

Run the script with `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tracker_none.py"`, from the project folder.
Add `--json` to any command for JSON output in the shape of `contract.md`.

| Operation | Command |
| --- | --- |
| Create a milestone | `create FILE` (or `create -` to read the import JSON from stdin); add `--dry-run` to check without writing |
| List the ready frontier | `ready`, or `ready --milestone M3` |
| List the backlog | `backlog`, or `backlog --milestone M3` |
| Move a ticket | `move M3-2 in_progress` |
| Add a note | `note M3-2 "Picked the cache design."` |
| Link a pull request | `link-pr M3-2 https://github.com/owner/repo/pull/7` |
| Show one ticket | `show M3-2` |

Errors go to stderr as `error: ...` with exit code 1, and nothing is written.

## File format

```markdown
<!-- firstwright tickets (none tracker). Edit freely: keep each ticket's heading and its '- Field: value' lines. -->

# M3: Offline mode

- Kind: milestone
- Status: todo
- Order: 0
- Due: 2026-12-19
- Brief: notes/plans/offline-spec.md

Goal: tickets work without a connection.

## M3-1: Cache tickets locally

- Kind: task
- Parent: M3
- Status: in_review
- Priority: high
- Order: 1
- Blocked by: none
- PR: https://github.com/owner/repo/pull/7

Tickets load from a local cache when offline.

**Done when:**
- [ ] The board opens with the network off.

**Notes**

- 2026-12-06: Picked the cache design.

## M3-2: Sync queue

- Kind: task
- Parent: M3
- Status: todo
- Order: 2
- Blocked by: M3-1

Edits made offline sync when the connection returns.
```

Rules the script relies on:

- A ticket starts with a heading `# REF: Title` (milestone ticket) or `## REF: Title` (slice), followed by its field lines.
- Field lines are `- Field: value`, one per line, with no blank line between them.
  The fields are Kind, Parent, Status, Priority, Order, Due, Brief, Blocked by and PR; names are not case-sensitive and a missing field means none.
- `Blocked by` lists refs separated by commas, or `none`.
  It is what `ready` reads to work out the frontier.
- The milestone comes from the file name, so moving a ticket to another milestone means moving its section to that file.
- Everything after the field lines is the body, up to a final `**Notes**` line followed only by `- ` note items.
- Text before the first ticket heading is preserved on write.
- Every ref must be unique across all milestone files.

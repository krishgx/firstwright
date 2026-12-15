# Tracker contract

`firstwright:make-tickets` and the orchestrator talk to a ticket tracker only through the six operations below.
Each tracker is an adapter that implements them.
The `none` tracker ships with firstwright (see `none.md`); other trackers come from add-on plugins.

## Ticket shape

A ticket is a JSON object with exactly these keys, the same shape `mt import` takes, so an adapter for mintask is a thin mapping.
Missing keys mean "none".

| Key | Type | Meaning |
| --- | --- | --- |
| `ref` | string | Stable id chosen by `firstwright:make-tickets`, like `M3` for a milestone and `M3-1` for its slices. Letters, digits, `.`, `_` and `-` only. Unique across the project. |
| `kind` | `milestone`, `task` or `bug` | One milestone ticket per milestone; slices are tasks, or bugs when they fix broken behaviour. Default `task`. |
| `title` | string | One line. |
| `milestone` | string | The milestone ref, like `M3`. Same for the milestone ticket and all its slices. |
| `parent` | string or none | The milestone ref for slices; none for the milestone ticket. |
| `sort_order` | integer or none | `0` for the milestone ticket, the slice number for slices. |
| `status` | `backlog`, `todo`, `in_progress`, `in_review` or `done` | Default `todo`. |
| `priority` | `high`, `medium`, `low` or none | Slices only. |
| `due_date` | `YYYY-MM-DD` or none | The milestone ticket and `todo` slices. |
| `brief_path` | string or none | Path of the spec or plan the ticket comes from. |
| `blocked_by` | list of refs | Tickets that must be in review or done before this one can start. Empty when nothing blocks it. |
| `body` | Markdown string | What to build, then "Done when" checks and how to verify. Blockers go in `blocked_by`, never in the body. |
| `pr_url` | string or none | Linked pull request. |

Read operations return each ticket in this shape plus `notes`, a list of note strings in the order they were added.

## Operations

Every operation reports failure clearly (unknown ref, unknown status, duplicate ref, invalid field) and changes nothing when it fails.

### 1. Create a milestone

- Input: an import object `{"project": "<optional>", "tickets": [<ticket>, ...]}` holding one milestone ticket and its slices, all with the same `milestone`.
  Every `blocked_by` ref must name a ticket in the import or one that already exists.
- Output: the milestone ref, where it was stored, and the list of created refs.
- Refuses any ref that already exists, so a create never overwrites someone's ticket.
- A dry run checks everything and reports what it would create without storing anything.

### 2. List the ready frontier

- Input: optionally a milestone ref to limit the list.
- Output: the `todo` tickets (not milestone tickets) whose every blocker is in `in_review` or `done`, ordered by milestone and then `sort_order`.
- Tickets in `backlog`, `in_progress`, `in_review` or `done` are never on the frontier.

### 3. List the backlog

- Input: optionally a milestone ref to limit the list.
- Output: tickets whose status is `backlog`, ordered by milestone, `sort_order` and ref.
- Read-only; run automatically at End of Milestone to surface relevant backlog items for the next milestone.

### 4. Move a ticket

- Input: a ref and a status from the list above.
- Output: the updated ticket.

### 5. Add a note

- Input: a ref and one line of text.
- Output: the updated ticket; the note is stored with today's date.

### 6. Link a pull request

- Input: a ref and the pull request URL.
- Output: the updated ticket with `pr_url` set.

## Writing an adapter

An adapter maps the six operations onto its tracker's own commands or API and keeps the ticket shape above.
It tells `firstwright:make-tickets` how to run each operation, and it may add read-only helpers (the `none` tracker adds `show`).

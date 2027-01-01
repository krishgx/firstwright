---
name: make-tickets
description: Break a plan, spec, or the current conversation into tracer-bullet tickets with blocking edges, then publish them to the project's ticket tracker as one milestone with its slices underneath. Use after firstwright:make-spec, or when the user asks to turn a plan into tickets.
---

> Steps 1 to 4 are adapted from Matt Pocock's `to-tickets` skill (MIT licence, see `LICENSE-to-tickets`).
> Step 5 publishes through the firstwright tracker contract instead of local issue files or GitHub issues.

# Make tickets

Break a plan, spec, or conversation into a set of **tickets**: tracer-bullet vertical slices, each declaring the tickets that **block** it.
Then publish them to the project's tracker as one milestone ticket with its slices underneath.

## The tracker

**The active tracker is the one that the `tracker:` line of this command names:**

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/settings.py" show --data-dir "${CLAUDE_PLUGIN_DATA}"
```

Run it once, before step 1, and use that tracker for every step below.
If the command fails, the tracker is `none`.

Talk to the tracker only through the six operations in `${CLAUDE_PLUGIN_ROOT}/trackers/contract.md`: create a milestone, list the ready frontier, list the backlog, move a ticket, add a note, link a pull request.
Read that file before step 5 for the exact ticket shape.

- **`none`**: run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tracker_none.py" <command>` from the project folder.
  It keeps one Markdown file per milestone in `.firstwright/tickets/`; `${CLAUDE_PLUGIN_ROOT}/trackers/none.md` lists its commands and file format.
- **Any other tracker** (like `mintask`) comes from an add-on plugin.
  Before step 1, load the skill `firstwright-<tracker>:tracker` by name (for `mintask`, `firstwright-mintask:tracker`) and run every operation the way it says; it names the add-on's own commands.
  Never look for the add-on's files by path.
  If that skill cannot be loaded, tell the user in one line that the add-on is missing and use `none`.

## Process

### 1. Gather context

When a `firstwright:make-spec` spec exists (in `notes/plans/`), read it first.
Build the tickets from its pieces and file ownership, its acceptance checks and the blockers each piece names.

Otherwise work from whatever is already in the conversation.
If the user passes a reference (a spec path, an issue number or URL), fetch it and read its full body and comments.

### 2. Explore the codebase (optional)

If you have not already explored the codebase, do so to understand the current state of the code.
Ticket titles and descriptions should use the project's domain glossary vocabulary and respect the decision records in the area you are touching.

Look for opportunities to prefactor the code to make the implementation easier: "Make the change easy, then make the easy change."

### 3. Draft vertical slices

Break the work into **tracer bullet** tickets.

<vertical-slice-rules>

- Each slice cuts a narrow but COMPLETE path through every layer (schema, API, UI, tests): vertical, NOT a horizontal slice of one layer.
- A completed slice is demoable or verifiable on its own.
- Each slice is sized to fit in a single fresh context window.
- Any prefactoring is done first.
- A web project without saved browser tests: the first milestone with screens gets a slice that sets them up.

</vertical-slice-rules>

Give each ticket its **blocking edges**: the other tickets that must complete before it can start.
A ticket with no blockers can start immediately.

**Wide refactors are the exception to vertical slicing.**
A wide refactor is one mechanical change (rename a column, retype a shared symbol) whose blast radius fans across the whole codebase, so a single edit breaks thousands of call sites at once and no vertical slice can land green.
Do not force it into a tracer bullet; sequence it as **expand and contract**.
First expand: add the new form beside the old so nothing breaks.
Then migrate the call sites over in batches sized by blast radius (per package, per directory), each batch its own ticket blocked by the expand, keeping CI green batch to batch because the old form still exists.
Finally contract: delete the old form once no caller remains, in a ticket blocked by every migrate batch.
When even the batches cannot stay green alone, keep the sequence but let them share an integration branch that all block a final integrate-and-verify ticket; green is promised only there.

### 4. Quiz the user

Present the proposed breakdown as a numbered list.
For each ticket, show:

- **Title**: short descriptive name.
- **Blocked by**: which other tickets (if any) must complete first.
- **What it delivers**: the end-to-end behaviour this ticket makes work.

Ask the user:

- Does the granularity feel right (too coarse or too fine)?
- Are the blocking edges correct: does each ticket only depend on tickets that genuinely gate it?
- Should any tickets be merged or split further?

Iterate until the user approves the breakdown.

### 5. Publish to the tracker

Publish only after the user has approved the breakdown in step 4.

#### 5a. Pick an unused milestone id

Use the next free `M<number>`, for example `M3` when `M2` is the highest in use.
With `none`, the milestones in use are the file names in `.firstwright/tickets/`.
If the plan already names its milestone and that id is not taken, use it.
Every `ref` must be new: the create operation refuses a ref that already exists.

#### 5b. Ask for the deadline

Ask the user one question: when should this work be finished?

1. Get today's real date with `date +%F`. Never guess the date.
2. Offer these options, each showing its actual date:
   - **Today** (`YYYY-MM-DD`)
   - **In 1 week** (today plus 7 days)
   - **In 2 weeks** (today plus 14 days)
   - **No deadline**
   - Any other date the user types.
   If the plan already states an overall deadline, offer that date first and mark it as recommended.
3. Ask with the `AskUserQuestion` tool when it is available, as a single-choice question; its "Other" answer covers a typed date.
   Without that tool, ask in chat as a numbered list and wait for the answer.
4. Turn a typed answer like "Dec 20" or "next Monday" into `YYYY-MM-DD`.
   If it is not a real calendar date, or is before today, ask again.

Apply the answer:

- The milestone ticket and every `todo` slice get the deadline as their `due_date`.
- `backlog` slices get no due date, because they are not part of this round.
- A date the plan gives for a specific ticket wins over the deadline for that ticket.
  If such a date falls after the deadline, point it out to the user in the preview.
- **No deadline** means no ticket gets a due date, unless the plan gives one.

#### 5c. Map each ticket to the contract's ticket shape

Create one **milestone ticket** for the whole plan, then one ticket per approved slice under it.

| Field | Milestone ticket | Slice ticket |
| --- | --- | --- |
| `ref` | `M3` | `M3-1`, `M3-2`, ... numbered in dependency order, blockers first |
| `kind` | `milestone` | `task`, or `bug` when the slice fixes broken behaviour |
| `title` | The plan's name | The approved ticket title |
| `milestone` | `M3` | `M3` |
| `parent` | none | `M3` |
| `sort_order` | `0`, so it lists before its slices | Same as the slice number |
| `status` | `todo` | `todo` for work in this plan, `backlog` for work the plan defers, marks optional, or puts out of scope |
| `priority` | none | `high` if other tickets are blocked by it or it sits on the critical path, `medium` by default, `low` for nice-to-haves |
| `due_date` | The deadline from 5b | The deadline from 5b for `todo` slices, none for `backlog` slices, or the plan's own date for that ticket |
| `brief_path` | Path of the plan or spec file, if there is one | Same path |
| `blocked_by` | none | Refs of the slices that gate it, like `["M3-1", "M3-2"]`; leave it out when nothing blocks it |
| `pr_url` | none | none |

Deferred work still becomes tickets, in `backlog`, so nothing from the plan is lost.

**Slice ticket body** (Markdown):

```markdown
The end-to-end behaviour this ticket makes work, from the user's perspective, in one or two sentences.

**Done when:**
- [ ] A check someone can prove with a test, a command or a demo step
- [ ] Another check

**Verify:** how to prove it works, such as the test command or the demo steps.

**Out of scope:** only when there is a real risk of the work creeping; otherwise leave this line out.
```

Rules for the body:

- Start with the "what to build" sentence itself, with no label, so it reads as the ticket's summary.
- Put blockers only in `blocked_by`, never as a "Blocked by" line in the body; the tracker's ready frontier reads them from there.
- Every "Done when" item must be observable and testable; rewrite vague items like "works well" into checks.
- Avoid specific file paths or code snippets, because they go stale fast.
  Exception: if a prototype produced a snippet that encodes a decision more precisely than prose can (state machine, reducer, schema, type shape), inline its decision-rich parts and note that it came from a prototype.

**Milestone ticket body**: when a spec exists, the spec's file path and a one-paragraph summary of it; otherwise the plan's goal in two or three sentences.
Then a Markdown list with one item per slice in build order, like `- M3-1: Cache tickets locally`.

#### 5d. Preview, then create

1. Write the import as JSON to a temporary file outside the repo (the session scratchpad or the system temp folder):
   `{"project": "<optional>", "tickets": [<milestone ticket>, <slice>, ...]}`.
   Build it with a JSON tool (for example `python3 -c` with `json.dumps`) so newlines and quotes in bodies are escaped correctly.
2. Run the create operation as a dry run.
   With `none`: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tracker_none.py" create FILE --dry-run`.
   With an add-on tracker: its create dry run, as its tracker skill says.
   If it refuses a ref as already existing, go back to 5a and pick a new milestone id.
3. Show the user the preview: the milestone id, the deadline, how many tickets go to `todo` and how many to `backlog`, and the list.
4. Run the create operation for real only after the user says yes.
   With `none`: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tracker_none.py" create FILE`.
   With an add-on tracker: its create operation, as its tracker skill says.
5. Tell the user where the tickets live (with `none`, the milestone file it printed; with an add-on, where it says it stored them) and which tickets are ready now, from the ready operation.

### 6. Work the frontier

Start any ticket whose blockers are all in review or done; the ready operation lists them.
For a purely linear chain that means top to bottom.

While the work runs, keep the tracker current through the contract:

- Move a ticket to `in_progress` when work starts, to `in_review` when it is ready for the user to check, and to `done` only after the user approves it.
- A yes to merging a pull request, or the user merging it, is that approval, also where the project's own instructions ask for one.
  Once the merge is confirmed, move the tickets it finished to `done` and report it; do not ask again.
  A ticket with work left, such as a deployment, stays open: say what is left.
- Without a merge, such as a local commit or a pull request left open, ask before you move tickets to `done`.
- Move the milestone ticket to `done` when all its slices are `done` and the tester passed the final code.
- Right before a milestone's branch is merged, run `test_gate.py check REF`: after the merge, a late fix can look like the work of others.
- Add a note at real milestones only, like a decision, a blocker or a finished part.
- Link the pull request when one is opened.

Do NOT close or modify any ticket the plan came from.

---
name: autopilot
description: "For Claude Code only: plan a night of work with the user and start it after one yes. It sorts the open tickets, asks every open decision at once, saves the plan and proves that the project's checks pass where the night will happen. Runs only when the user calls /firstwright:autopilot."
disable-model-invocation: true
argument-hint: "[plan | stop]"
hooks:
  PreToolUse:
    - hooks:
        - type: command
          command: python3 "${CLAUDE_PLUGIN_ROOT}/scripts/night_hook.py" || exit 2
          timeout: 10
---

# Autopilot: plan and start the night

- Without an argument: all steps below.
- `plan`: steps 1 to 5, then end.
- `stop`: run the command below, tell the user what it says, and end.
- Anything else, such as a report: say in one line that it does not exist yet, and end.

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/autopilot.py" stop --reason "the user asked for it"
```

Building at night is not there yet: a run can start and stop, but it builds nothing.
Change no code and nothing on the tracker's board, and start no ticket.

## 1. Read what could be built

Find the active tracker on the `tracker:` line of this command; if it fails, the tracker is `none`:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/settings.py" show --data-dir "${CLAUDE_PLUGIN_DATA}"
```

- **`none`**: run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tracker_none.py" ready`, then the same with `backlog`, from the project folder.
- **Any other tracker**: load the skill `firstwright-<tracker>:tracker` and list the ready frontier and the backlog the way it says.
  If it cannot be loaded, tell the user in one line that the add-on is missing and use `none`.

Then read the open handoff notes in the main checkout's `.firstwright/handoffs/branches/`, and the code that each candidate touches.
Done when you have a list of candidates, and for each one the files it touches and the command that would prove it.

## 2. Sort every candidate

- **Ready**: clear goal, provable by a command, no open question.
- **Needs a decision**: ready as soon as the user answers.
- **Not for the night**: logins, payments, secrets, live data, data migrations, a new look without a chosen design, an unclear goal, or nothing that a command can prove.

Done when every candidate is in one group with a reason of one sentence.

## 3. Ask everything in one round

Look ahead for every question that building each candidate would raise.
Answer from the code, `.firstwright/project.md` and `taste.md` what is answered there.
Ask the rest together with `AskUserQuestion`: at most 4 questions a call, and as many calls as needed in the same round.
Put the recommended option first, and make each question understandable on its own.

Ask in the same round:

- the stop time, with `stop_at` from step 1 as the suggestion;
- which new packages are allowed, only if a candidate needs one.

If the answers open new questions, ask one more round and no third.
Done when every ready ticket has no open question; what is still open goes to "needs a decision".

## 4. Save the plan and prove the project

Write the plan as JSON to the session scratchpad or the system temp folder:

```json
{
  "stop_at": "07:00",
  "checks": ["the project's test command", "its lint command"],
  "packages": [],
  "tickets": [{
    "ref": "M1-2", "title": "...", "goal": "...", "proof": ["what shows that it works"], "leave_alone": [],
    "answers": [{"question": "...", "answer": "..."}], "may_change": [], "needs": ["M1-1"]
  }],
  "later": [{"ref": "M1-3", "title": "...", "group": "decision", "reason": "..."}]
}
```

- List the tickets by priority; the script puts needed ones first.
- `checks` are the project's own commands, from its instructions, manifest or CI.
  Night commits do not run the project's commit hooks, so list here what those check.
- `may_change` names the existing tests, CI files and check settings that the ticket has to change, relative to the project.
  Adding new tests to an existing file needs no entry; changing or removing a test that is there does.
- `needs` names tickets of this plan only.
  A ticket that waits for unfinished work outside the plan goes to `later`.
- `group` is `decision` or `not_tonight`.

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/autopilot.py" save FILE
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/autopilot.py" check
```

If `save` refuses, nothing was saved: correct every mistake it lists and run it again.
Pass on its note about uncommitted changes.
`check` can take as long as the project's checks do, so give it a long timeout or run it in the background.
If a check fails, show its output and stop: the night cannot start on a broken project.
When it names `discard`, run `autopilot.py discard`, then `save` and `check` again; if `discard` refuses, tell the user what it found and stop.
Done when `check` exits with 0.

## 5. Show the plan

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/autopilot.py" show
```

Give the user the result as a short plain list: the tickets in order, the set-aside ones with their reasons, the stop time, the packages and the checks.
With the argument `plan`, say that nothing has started, and end here.

## 6. Ask for one yes

Ask once with `AskUserQuestion` whether the night may start, and name what the yes covers:

- the tickets of the list, in that order, and no others;
- the stop time;
- the new packages, or that there are none;
- local commits on the night branch only: nothing is pushed, merged or published.

Without a clear yes, say that the plan is saved and nothing has started, and end.

## 7. Start

1. Read `worktree.path` from `autopilot.py show --json`, and enter that folder with `EnterWorktree` and its `path`.
2. Run the start there, as a command of its own:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/autopilot.py" start
```

If it refuses, give the user every reason and end.
Never switch the permission mode yourself, and never write the run's files by hand.
If it starts, pass on its warnings.
Then tell the user in one line that building at night is not there yet, and end the run:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/autopilot.py" stop --reason "building at night is not there yet"
```

Done when `stop` says that the run is stopped.

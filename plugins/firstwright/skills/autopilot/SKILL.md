---
name: autopilot
description: "For Claude Code only: plan a night of work with the user, start it after one yes, and build the approved tickets alone until the morning. It sorts the open tickets, asks every open decision at once, and proves that the project's checks pass where the night will happen. Runs only when the user calls /firstwright:autopilot."
disable-model-invocation: true
argument-hint: "[plan | continue | report | stop]"
hooks:
  PreToolUse:
    - hooks:
        - type: command
          command: python3 "${CLAUDE_PLUGIN_ROOT}/scripts/night_hook.py" || exit 2
          timeout: 10
          onFailure: block
  Stop:
    - hooks:
        - type: command
          command: python3 "${CLAUDE_PLUGIN_ROOT}/scripts/night_hook.py"
          timeout: 60
  UserPromptSubmit:
    - hooks:
        - type: command
          command: python3 "${CLAUDE_PLUGIN_ROOT}/scripts/night_hook.py"
          timeout: 10
---

# Autopilot: plan the night, then build it alone

- Without an argument: all steps below.
- `plan`: steps 1 to 5, then end.
- `continue`: go on with a night whose session was closed. Only "Continue a night" below, and then step 8.
- `report`: only step 9.
- `stop`: run the command below, then go on with step 9.
- Anything else: name these five in one line, and end.

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/autopilot.py" stop --reason "the user asked for it"
```

Until the start in step 7, change no code and nothing on the tracker's board, and start no ticket.

## 1. Read what could be built

Find the active tracker on the `tracker:` line of this command; if it fails, the tracker is `none`:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/settings.py" show --data-dir "${CLAUDE_PLUGIN_DATA}"
```

- **`none`**: run `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/tracker_none.py" ready`, then the same with `backlog`, from the project folder.
- **Any other tracker**: load the skill `firstwright-<tracker>:tracker` and list the ready frontier and the backlog the way it says.
  If it cannot be loaded, tell the user in one line that the add-on is missing and use `none`.

Both lists leave out open tickets that still wait for another one.
Look at the other tickets of the same milestones too (`show REF`, or the ticket files with `none`): one that waits only for candidates of tonight is a candidate itself.

Read each candidate in full, with its notes: what the user decided there is decided, and is not asked again.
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
  "allowed_data": [],
  "tickets": [{
    "ref": "M1-2", "title": "...", "goal": "...", "proof": ["what shows that it works"], "leave_alone": [],
    "answers": [{"question": "...", "answer": "..."}], "may_change": [], "needs": ["M1-1"], "needs_tester": false
  }],
  "later": [{"ref": "M1-3", "title": "...", "group": "decision", "reason": "...", "question": "..."}]
}
```

- List the tickets by priority; the script puts needed ones first.
- `checks` are the project's own commands, from its instructions, manifest or CI.
  Night commits do not run the project's commit hooks, so list here what those check.
- `allowed_data` names settings that lead to data on another computer and that the user allows tonight, in the words of `check`, such as `DATABASE_URL in .env`.
  Leave it empty until `check` has named one and the user has answered.
- `may_change` names the existing tests, CI files and check settings that the ticket has to change, relative to the project.
  Adding new tests to an existing file needs no entry; changing or removing a test that is there does.
- `needs_tester` is `true` for a ticket that changes a screen or a main path, and for the last ticket of a milestone: then it also needs the tester's PASS.
  The last ticket of the night always does, unless `require_tester` is off.
- `needs` names tickets of this plan only.
  A ticket that waits for unfinished work outside the plan goes to `later`.
- `group` is `decision` or `not_tonight`.
  A `decision` also needs `question`: what the user has to decide, as one question that they can answer without reading code, such as "How should people hear about a due task?"

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/autopilot.py" save FILE
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/autopilot.py" check
```

If `save` refuses, nothing was saved: correct every mistake it lists and run it again.
Pass on its note about uncommitted changes.
When `check` notes a folder that is empty in the night worktree, move the tickets that need it to `later`, save again, and tell the user why.
`check` can take as long as the project's checks do, so give it a long timeout or run it in the background.
If it refuses because a setting leads to data on another computer, ask the user for each one: use a local one tonight, or is it only test data, or not used by the checks and tickets?
Never read or repeat the value, and never decide this yourself.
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
If it starts, call `CronCreate` with exactly the values it prints.
This heartbeat wakes the session after a usage limit; a hook stops it for free while the night is at work.
If `CronCreate` does not work, tell the user that a usage limit can end the night, and go on.
Then pass on the script's warnings, say in one line that the night has begun, and go on with step 8 in the same turn.

## 8. Build, one ticket at a time

The script knows the state of the night, so ask it for every next step, and do exactly what it says:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/autopilot.py" next
```

Repeat until it says that the run is over; then say what it tells you and end.
A hook gives you the same step when you end your turn too early.

- **Helpers**: only `firstwright:` ones, in the background, without `isolation`.
  A developer gets the ticket's file as the brief, with its full path.
- **Waiting**: before you end a turn to wait for a helper, start the timer with `run_in_background`, unless it still runs.
  It wakes you when a helper hangs or the time is up.

  ```bash
  python3 "${CLAUDE_PLUGIN_ROOT}/scripts/autopilot.py" timer
  ```

- **Review**: check the helper's diff yourself first, and look at screenshots of every view it changed, narrow and wide.
  From the start of a review until `finish`, change nothing: the review counts only for exactly the reviewed files.
  The same goes for the tester, when `next` asks for one.
- **Finish**: `autopilot.py finish REF --message "..." --summary "..." --as fix|new|care`, with the message in the project's commit style.
  The summary is the ticket's line on the morning page: what is better for the people who use it, such as "Strangers no longer see who is in a project".
  It runs all checks, so give it a timeout of 10 minutes, or run it in the background when they take longer.
  When it refuses, do what it says; never work around it.
- **Park**: `autopilot.py park REF --question "..."` with one question that the user can answer without reading code.
  Park when the plan is wrong, when a bigger decision is missing, or when a refused action is needed.
- **Undo** a change by editing the file; git commands that change something are refused.

A question that comes up at night:

| Kind | What to do |
|---|---|
| Answered in the ticket's file | Follow the answer |
| Technical detail | Decide, as by day |
| Small and easy to undo | Follow `taste.md` and the project's style, and run `autopilot.py note choice "..."` |
| Bigger, or the plan is wrong | Park the ticket |

The user reads the morning page half awake, so write each note as one short plain sentence, and put the reason into `--more`:

| Command | For |
|---|---|
| `note choice` | what you decided for them |
| `note todo ... --run "COMMAND"` | what they have to do by hand, such as a step on the live system |
| `note try` | what they should look at or try themselves |
| `note weak` | a finished ticket that is not good in every case that it names |
| `note untested` | what no check covered |
| `note found` | other useful work, which you do not build |
| `picture FILE --caption "..."` | the best screenshot of a changed view |
| `note summary "HEADLINE" --more "STORY"` | the whole night in a few plain sentences; `next` asks for it at the end |

Add `--top` to a choice or a finding that they would want to know today, at most three of each in a night.

A usage limit only makes a pause: the heartbeat wakes the session when it resets, and the script does not count that time for the ticket.
The limits of the night stay on after the run, until the user writes in this session.

### Continue a night

Closing the session switches off the limits of the night and ends its helpers and the timer, also when the user opens it again.
Calling this command brings the limits back.

1. Read `worktree.path` from `autopilot.py show --json`, and enter that folder with `EnterWorktree` and its `path`, unless you are in it.
2. Run this there, as a command of its own:

   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/scripts/autopilot.py" continue
   ```

If it refuses, give the user every reason and end.
If it continues, see that the heartbeat it prints is scheduled, and go on with step 8 in the same turn; no helper of before is still at work.

## 9. The morning

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/autopilot.py" report
```

It opens the morning page in the user's browser, and prints the short version for the chat.
Give the user that short version as it is, with the path of the page.
Read the long version yourself, at the path it names, and use it for their questions.
A run that is still on in another session goes on: end here.
When it broke off, offer to close it with `stop`.

Then ask with `AskUserQuestion` what happens with the finished work, and do only what the user picks:

- **Merge it**: leave the night worktree first.
  In the user's checkout, on the branch the user works on, run `git merge` with the night branch; it keeps one commit for each ticket.
  Uncommitted changes there or a conflict: stop, and show the user what is in the way.
  Changed ticket files of the tracker are the night's own notes and no obstacle; name them, so that the user can commit them.
  Then run the project's checks there.
- **Ask for changes**: build them as by day, on the night branch in its worktree.
- **Leave it**: the branch stays as it is.

Whatever the user picks, end in the user's checkout: when nothing is left to do in the night worktree, leave it with `ExitWorktree` and keep it, if this session is in it.
Then say in one line that this is done, and that the session is still in auto mode, which `shift+tab` switches.

Ask the open questions of the tickets that were set aside, and write the answers on the tickets, so that the next night can build them.
Their work stays on its branches.
With the tracker `github` the board was silent at night: offer to update it now.

After a merge, ask once whether the night worktree and its merged branch may be removed.
Never remove a branch of a ticket that was set aside, or a worktree with uncommitted work, without a yes that names it.

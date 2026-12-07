---
name: setup
description: Walk the user through firstwright's options (tracker, optional agents, agent models, guard mode, transcript cleanup), how they are saved, auto-updates and skill slots, then check the install with the doctor. Use when the user runs /firstwright:setup, has just installed or updated firstwright, or asks how to configure it.
---

# firstwright setup

Guide the user through the choices below, one short step at a time.
Never edit Claude Code settings files yourself; the user saves every choice through Claude Code's own screens.

## 0. Python

Every firstwright hook starts through a small launcher that runs the first Python 3.10 or newer it finds as `python3`, `python` or `py -3`, and remembers its choice until the PATH changes.
Without one, no policy or agent setup applies and the guard blocks every subagent's shell and file actions (the main session keeps working), so install Python 3.10 or newer if the doctor reports none.
macOS and Linux usually have it already.
On Windows, walk the user through this:
1. Install Git for Windows, since hooks run in its Git Bash (Claude Code's Bash tool needs it too).
2. Install Python 3.10 or newer from python.org; it provides `python` and the `py` launcher.
3. Restart Claude Code.

The doctor (step 5) names the Python the launcher picked and why it skipped any others.

## 1. Options

Explain each option in one or two plain lines, with its default:

| Option | What it does | Default |
|---|---|---|
| `tracker` | Where tickets are kept. `none` writes one Markdown file per milestone in `.firstwright/tickets/`. `mintask` keeps them on a mintask board and needs the `firstwright-mintask` add-on (see below). | `none` |
| `designer` | Includes the `firstwright:ui-designer` agent in the workflow. | on |
| `security_reviewer` | Includes the `firstwright:security-reviewer` agent for auth, secrets, payments and dependency changes. | on |
| `model` | `defaults`: each agent uses its own model. `session`: every agent uses the main session's model. | `defaults` |
| `guard` | `enforce`: blocks actions an agent's role does not allow. `warn`: reports them without blocking. | `enforce` |
| `cleanup` | Deletes finished firstwright agent transcripts older than `cleanup_days`, at most once a day at session start. Main sessions and other agents are never touched. | off |
| `cleanup_days` | Age in days after which cleanup deletes a finished agent transcript (at least 1). | 7 |

Ask which ones the user wants to change; the defaults suit most people.

**The `mintask` tracker.**
It needs the mintask CLI installed and logged in, plus the add-on plugin: `/plugin install firstwright-mintask@firstwright`, which also keeps the core installed.
The add-on brings the `firstwright-mintask:tracker` skill, which `firstwright:make-tickets` loads by name.
The first time tickets are published, it asks once for the board's project key and saves it as `mintask.project` in the project's `.firstwright/config.json`.
If `tracker` is `mintask` but the add-on is missing, session start and the doctor warn in one line and tickets fall back to `none`.

## 2. How options are saved

Options are plugin settings.
To change them, the user opens `/plugin`, goes to the installed plugins, picks firstwright and edits its options there.
The new values apply from the next session start, so suggest restarting Claude Code after changing them.

## 3. Updates

Claude Code updates official marketplaces automatically, but third-party marketplaces such as firstwright's start with auto-update off.
To turn it on, the user opens `/plugin`, goes to the marketplaces, picks the firstwright marketplace and enables auto-update.
Without it, the user updates by hand from the same screen.
After an update, firstwright shows a one-time notice at the next session start.

## 4. Skill slots

Some agents load a chosen skill for a slot, for example the designer's `design` slot.
Point the user to `/firstwright:skills` to see and change them.

## 5. Check the install

Finish by running the `firstwright:doctor` skill and summarizing its result.

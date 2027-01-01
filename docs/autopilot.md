# Autopilot

Claude Code only.
`/firstwright:autopilot` lets your work go on while you sleep.
In the evening it asks you everything it needs to know.
At night it builds only the tickets you approved, one after the other, without asking anything.
In the morning one page shows what needs you, what went wrong and what is finished.

| Command | What it does |
|---|---|
| `/firstwright:autopilot` | Plans the night with you, and starts it after one yes |
| `/firstwright:autopilot plan` | Only plans; nothing starts |
| `/firstwright:autopilot continue` | Goes on with a night whose session was closed |
| `/firstwright:autopilot report` | Shows the report of the last night, also after a crash |
| `/firstwright:autopilot stop` | Ends the night now and writes the report |

Only you can start it: Claude cannot call this command by itself.

## Before the first night

- **Tickets.**
  Autopilot builds tickets, so you need some that are ready.
  `firstwright:make-tickets` makes them from a plan.
- **Checks that pass.**
  A night starts only when the project's tests and other checks pass, because they are the proof that a ticket is done.
- **Auto mode.**
  Switch the session to auto mode with `shift+tab`.
  Autopilot never switches it for you, and it refuses to run in the mode that skips all permission checks.
- **A computer that stays on.**
  Plug it in and leave the lid open.
  On a Mac, autopilot prevents sleep until the stop time.
  On Linux, turn off sleep yourself.
- **A first try.**
  Start with a small night of two or three tickets, so that you see what the report looks like.

## The evening

1. Autopilot reads your open tickets and handoff notes, and the code they touch.
2. It sorts the tickets: ready, needs a decision, or not for the night.
   Logins, payments, secrets, live data, data migrations and a new look without a chosen design are never for the night.
3. It asks all open questions together, each with a suggestion.
4. It creates a separate worktree for the night and runs your checks there.
5. It shows you the plan: the tickets in order, the stop time and any new packages.
   One yes starts it.

If a setting such as `DATABASE_URL` leads to a database on another computer, the night does not start before you have answered.
Tests could change what is there, so give the night a local one, or say that it holds only test data or is not used.

The night starts from your last commit, so commit what it should build on.
The usual stop time is `stop_at` under `[autopilot]` in [`firstwright.conf`](configuration.md#settings-firstwrightconf), and you can choose another one each evening.

## The night

Each ticket gets a fresh developer, your checks, and an independent review, with a security review when it is needed.
Pages and screens that changed are also looked at in a browser, narrow and wide, when one is available.
A script decides whether a ticket is finished, not Claude.
It refuses unless:

- it ran your checks itself and all of them passed;
- the reviewer approved exactly these files;
- for the last ticket, and for each one that the plan marks, the tester passed exactly these files (`require_tester = no` under `[workflow]` switches this off);
- no existing test or check setting was changed, apart from those you allowed for the ticket;
- no package was added that you did not approve.

Then it makes one local commit.
These commits do not run your commit hooks, so the plan should list what those check.

A small question is decided and written down for you.
For a bigger one the ticket is set aside with that question, its work is kept on its own branch, and the next ticket starts.
Tickets that need it are set aside too.

The night ends when nothing is left to build, at the stop time, when your project's checks are broken, or when it makes no progress.
One ticket gets at most two hours.

### What it cannot do

- It never pushes, merges, publishes or deploys, and it does not touch your own checkout.
- It cannot use your mail, your calendar or other connected services.
- It cannot reach databases on other computers, send data out, or install packages that you did not approve.
- It cannot use `sudo`, shut down the computer, change system settings or end programs by name.
- It uses Claude helpers only, even when your fleet preset names Codex or Antigravity.
- With the `github` tracker it changes nothing on the board, because others can see it.
  With `mintask` or Markdown tickets it moves the tickets as it works.

These limits count for the session and for every helper it starts.
What would need your permission is refused, so that no question waits all night.

They are a seatbelt against honest mistakes, not a sandbox.
They do not see what a script does once it runs.
For stronger isolation, turn on Claude Code's sandbox in the project's `.claude/settings.local.json`:

```json
{
  "sandbox": {
    "enabled": true,
    "network": { "allowLocalBinding": true },
    "excludedCommands": ["python3 *autopilot.py*"]
  }
}
```

The two extra settings are needed: tests may open local ports, and autopilot's own script may create the night worktree and commit.
That script also runs your checks, so they run outside the sandbox.
A browser may not start inside it, and the report then says that nobody looked at the pages.

A rule in your settings that asks for permission, such as one for `npm run lint`, is answered with no at night.
Your checks still run before each commit.

The limits stay on after the night ends, until you write in that session.

### Usage limits and closed sessions

A night can use a lot of your plan's usage.
When you reach a usage limit, the night pauses, and goes on by itself within about half an hour after the reset.
For this, the session schedules a message to itself every ten minutes.
A hook stops that message while the night is at work, so it costs nothing; you only see a short line that it was stopped.
It does not work when `CLAUDE_CODE_DISABLE_CRON` is set.
The time of the pause does not count for the two hours of a ticket, and neither does the time in which the computer slept.

Leave the session open.
Closing it switches off the limits and stops the helpers.
If it happened, open the session again with `claude --resume` and type `/firstwright:autopilot continue`.
In a new session this works once the old one has been silent for 45 minutes.
Never open the session a second time while it still works in another window; `/firstwright:autopilot report` in a new session shows how far it is.

## The morning

A page opens in your browser.
On a computer it fits on one screen.
The top says how the night went: how many tickets are finished, a headline, and what was wrong before and what is better now.
Next to it are the numbers: what was fixed, added and cleaned up, the lines of code, the checks, the reviews and the time.
Autopilot writes the headline and its points at the end of the night, but whether there is a weak spot comes from the results alone.
Then follows one section for each part, and a click on a line opens its details:

1. **Needs you**: questions to decide, steps to do, and things to try.
2. **Finished**: one plain line for each ticket, with its proof behind a click.
3. **Went wrong**: what failed, which results are weak, and what was not tested.
4. **Still open**: what was not built, and why.
5. **Decided for you** and **Worth doing next**, when there is something to say.
6. **Pictures** of the views that changed. Click one to see it large.

It is one file on your computer and loads nothing from the internet.
With `open_report = no` under `[autopilot]` it does not open by itself.
The chat shows only what needs you and what went wrong, and `report.md` next to the page has every detail.

Then you choose: merge the night's branch, ask for changes, or leave it.
Look at the result yourself before you merge.
Passing checks and a review show that the code works, not that it is what you imagined.

Afterwards you are back in your own checkout.
Autopilot changed none of your settings, so there is nothing to restore.
The session is still in auto mode, which `shift+tab` switches.

If you answer the open questions, the next night can build those tickets.

| What | Where |
|---|---|
| The page (`report.html`), the long version (`report.md`) and the state of the night | `.firstwright/autopilot/<date>/` in your main checkout, kept out of git |
| Finished work | The branch `night/<date>` |
| Work of a ticket that was set aside | The branch `night/<date>-parked-<ticket>` |
| The worktree of the night | `.claude/worktrees/night-<date>` |

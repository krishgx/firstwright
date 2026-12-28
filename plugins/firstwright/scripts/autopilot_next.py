"""What a running night does next, when it ends, and the timer that wakes a session which waits for a helper.

`decide` is the one place that knows the rules. `autopilot.py next` and the Stop hook (night_stop.py) both ask it, so
the session gets the same step from either. Every step is complete on its own: the session may have lost the conversation.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import NamedTuple

import autopilot_board
import fwlib
import night_packages
import night_reviews
import settings
from autopilot_finish import place, tree_of
from autopilot_plan import Refused, one_line
from autopilot_run import SHORTEST, current, let_sleep, run_checks, tree_now

LONGEST = 2 * 3600  # seconds for one ticket
POLL = 20  # seconds between two looks of the timer
SURGEON, SECURITY = "surgeon-reviewer", "security-reviewer"
BROKEN = "the project's own checks fail on the last finished commit"


class Step(NamedTuple):
    kind: str  # "begin": a new ticket can start; "work": go on with the current one; "park": set it aside; "over": the run ends
    text: str  # the exact next step for the session, complete on its own: also right after the conversation was summarized
    reason: str = ""  # for "over": why the run ends, for the user


def command(words):
    return f'`python3 "{Path(__file__).with_name("autopilot.py").as_posix()}" {words}`'


def waiting():
    return (
        "Start it in the background and without `isolation`. "
        f"Then start the timer with `run_in_background`, unless one still runs: {command('timer')}. Then end the turn; both wake you"
    )


def brief(project, run, ticket):
    return f"the ticket's file `{(project.runs / run['id'] / (ticket['ref'] + '.md')).as_posix()}`"


# --- the next step -----------------------------------------------------------------


def bad_rounds(ticket, reviews):
    """How many states of the code failed: a reviewer said no, or `finish` found a failing check."""
    refused = {review["end"] for review in reviews if review["verdict"] and review["verdict"] != night_reviews.GOOD[review["role"]]}
    return len(refused) + len(ticket.get("failed", ()))


def why_park(run, ticket, rounds, limit, now):
    """The question for the user when this ticket may not go on, or ""."""
    if now >= run["ends"]:
        return "Not finished before the stop time. Go on with it?"
    if now >= ticket["started"] + LONGEST:
        return "Not finished in two hours. Go on with it, split it, or leave it out?"
    if rounds > limit:
        return f"Still open after {limit} fix rounds: WHAT IS OPEN. How should it go on?"
    return ""


def decide(project, run, now):
    """The next step of a running run. Changes nothing and runs no checks."""
    ticket = current(run)
    if not ticket:
        if not any(t["state"] == "waiting" for t in run["tickets"]):
            return over("all tickets are finished or set aside")
        if run["ends"] - now < SHORTEST:
            return over("less than 30 minutes were left before the stop time, so no new ticket started")
        return Step("begin", f"Autopilot: the next ticket can start. Run {command('next')} in the night worktree {project.tree(run['id'])}, and do what it says.")
    with project.main_settings():
        limit = int(next(used.value for used in settings.effective("workflow") if used.setting.key == "max_fix_rounds"))
    reviews = night_reviews.read(project.reviews(run), ticket["started"])
    rounds = bad_rounds(ticket, reviews)
    if question := why_park(run, ticket, rounds, limit, now):
        return Step("park", park_text(run, question))
    return Step("work", f"Autopilot, ticket {ticket['ref']} ({one_line(ticket['title'])}), in {project.tree(run['id'])}: " + work(project, run, ticket, reviews, f"fix round {rounds} of {limit}"))


def over(reason):
    return Step("over", f"Autopilot: the run ends, because {reason}. Run {command('next')}, and tell the user what it says.", reason)


def work(project, run, ticket, reviews, fix_round):
    """The next step for the current ticket, from the state of its files."""
    ref, tree, last = ticket["ref"], project.tree(run["id"]), run.get("last") or run["base"]
    state = tree_now(tree)
    busy = f"If a helper of this ticket is still at work, start no other one: see that the timer runs ({command('timer')} with `run_in_background`), and end the turn. Otherwise "
    if state in (tree_of(tree, last), ticket.get("from")):
        return (
            f"nothing is built yet. {busy}start a fresh `firstwright:fullstack-developer` with {brief(project, run, ticket)} as its brief. It commits nothing. {waiting()}. "
            f"If a developer already reported that nothing can or has to be built, set the ticket aside instead: {command(f'park {ref} --question')} with one question."
        )
    said = {review["role"]: review["verdict"] for review in reviews if review["start"] == review["end"] == state}  # the newest of each role
    again = "Then a new review follows, because the old one counts only for the old files"
    if no := [f"`firstwright:{role}`" for role, verdict in said.items() if verdict and verdict != night_reviews.GOOD[role]]:
        return (
            f"{fix_round}, because {' and '.join(no)} found something. {busy}start a fresh `firstwright:fullstack-developer` with the findings word for word and {brief(project, run, ticket)}. "
            f"It commits nothing. {waiting()}. {again}. If it shows that a finding is wrong and changes nothing, start a new review with that proof."
        )
    if failed := next((f["checks"] for f in reversed(ticket.get("failed", ())) if f["tree"] == state), None):
        return (
            f"{fix_round}, because these checks failed: {one_line(', '.join(failed))}. {busy}start a fresh `firstwright:fullstack-developer` with these commands, their output and {brief(project, run, ticket)}. "
            f"It commits nothing. {waiting()}. {again}. If it finds the cause outside the files and changes nothing, run {command(f'finish {ref}')} again."
        )
    added = night_packages.added_packages(tree, last, state)
    if said.get(SURGEON) and (said.get(SECURITY) or (not added and SECURITY not in said)):
        return f"the review of exactly these files is good. If something about it is not covered by any check, keep that for the morning with {command('note untested')}. Change no file, and run {command(f'finish {ref}')} with `--message` in the project's commit style. It runs all checks, so give it a timeout of 10 minutes or run it in the background."
    security = f"the change adds {one_line(', '.join(added))}" if added else "the change touches logins, permissions, payments, secrets, webhooks or packages"
    return (
        f"there is work that no reviewer has approved as it is now. {busy}read the last helper's report and the diff (`git diff {last[:10]}` and `git status`), and compare them with {brief(project, run, ticket)}. "
        f"Complete: start `firstwright:{SURGEON}` with that file and the diff's range{', and also' if added else '; also'} `firstwright:{SECURITY}`{', because' if added else ' when'} {security}. "
        f"From then until `finish`, change nothing: a review counts only for exactly these files. Not complete: start a `firstwright:fullstack-developer` for the rest. {waiting()}."
    )


def park_text(run, question):
    """The step that sets the current ticket aside, with a suggested question."""
    ref = current(run)["ref"]
    return (
        f"Autopilot: set the ticket {ref} aside, and do no more work on it. First end every helper that still runs with `TaskStop`. "
        f"Then run {command(f'park {ref} --question')} with one question that the user can answer without reading code, such as \"{question}\" "
        f"This keeps the work on a branch. Then run {command('next')}."
    )


def signature(project, run):
    """A short text that changes with every progress: the files, a ticket's state, a review, a failed check."""
    tickets = [f"{t['ref']}={t['state']}/{len(t.get('failed', ()))}" for t in run["tickets"]]
    reviews = [f"{r['role']}/{r['time']}/{r['end']}/{r['verdict']}" for r in night_reviews.read(project.reviews(run), 0)]
    return " ".join([tree_now(project.tree(run["id"])), *tickets, *reviews])


def end(project, run, reason):
    """Store the run as `ended`, and let the computer sleep again. Returns what the session tells the user now."""
    run = project.latest()  # the user may have stopped it meanwhile
    if run["state"] == "running":
        run = {**run, "state": "ended", "ended": time.time(), "reason": reason}
        project.store(run)
        let_sleep(run.get("awake"))
    lines = [f"Autopilot: the run {run['id']} is over ({run['state']}): {run.get('reason') or 'no reason given'}. Tell the user this, and end the turn:"]
    for ticket in run["tickets"]:
        name = f"- {ticket['ref']} ({one_line(ticket['title'])}): "
        if ticket["state"] == "finished":
            lines.append(f"{name}finished, commit {ticket['commit'][:10]}")
        elif ticket["state"] == "parked":
            lines.append(name + (f"set aside, because it waits for {ticket['waits_for']}" if "waits_for" in ticket else f"set aside with a question: {one_line(ticket['question'])}"))
        elif ticket["state"] == "building":
            lines.append(f"{name}not finished; its work is still in {project.tree(run['id'])}")
        else:
            lines.append(f"{name}not started")
    return "\n".join([*lines, f"The finished work is on the branch {run['branch']}. Nothing was pushed or merged."])


# --- the commands ------------------------------------------------------------------


def next_step(project):
    """`autopilot.py next`: begin the next ticket or end the run when it is time, and print the step for the session."""
    run = project.in_state("running")
    tree, _, wrong = place(project, run)
    if wrong:
        raise Refused(*wrong)
    step = decide(project, run, time.time())
    if step.kind == "begin" and after_failed_checks(run):
        print("The last ticket failed its checks, so they run once without its work.", flush=True)
        broken = any(result["exit"] for result in run_checks(tree, run["checks"]))
        run = project.in_state("running")  # the user may have stopped it meanwhile
        step = over(BROKEN) if broken else decide(project, run, time.time())
    if step.kind == "begin":
        ref, now = next(t["ref"] for t in run["tickets"] if t["state"] == "waiting"), time.time()
        # `from`: a parked ticket can leave files that git ignored only because of it. They are not work on this one.
        begun = {"state": "building", "started": now, "from": tree_now(tree)}
        run = {**run, "tickets": [{**t, **begun} if t["ref"] == ref else t for t in run["tickets"]]}
        project.store(run)
        autopilot_board.tell(project, ref, "in_progress")
        step = decide(project, run, now)
    print(end(project, run, step.reason) if step.kind == "over" else step.text)
    return 0


def after_failed_checks(run):
    """Whether the ticket before was set aside after `finish` had found failing checks."""
    done = [t for t in run["tickets"] if t["state"] in ("finished", "parked") and "waits_for" not in t]
    before = max(done, key=lambda t: t.get("time", 0), default={})
    return before.get("state") == "parked" and bool(before.get("failed"))


def files_now(project, run):
    """The state of the files, or "" while a helper changes them so fast that git cannot read them."""
    try:
        return tree_now(project.tree(run["id"]))
    except (Refused, OSError):
        return ""


def timer(project, minutes):
    """`autopilot.py timer`: wait in the background, then say what the session does."""
    if minutes < 1:
        raise Refused("the timer needs at least one minute")
    run, start = project.in_state("running"), time.time()
    ticket, before = current(run) or {}, files_now(project, run)
    ref, limit = ticket.get("ref"), min(run["ends"], ticket["started"] + LONGEST if ticket else run["ends"])
    until = min(start + minutes * 60, limit)
    while (now := time.time()) < until:
        time.sleep(min(POLL, until - now))
        latest = project.latest()
        passed = f"{round((time.time() - start) / 60)} minutes passed"
        if not latest or latest["id"] != run["id"] or latest["state"] != "running":
            print(f"Autopilot timer: {passed}, and the run is over. Start no timer and no helper, and end the turn.")
            return 0
        if (current(latest) or {}).get("ref") != ref:
            print(f"Autopilot timer: {passed}, and {ref or 'no ticket'} is no longer the current ticket, so this timer ends. Go on with your current step; when you wait for a helper, see that a timer runs: {command('timer')}.")
            return 0
    after = files_now(project, run)
    changed = not before or before != after
    passed = f"Autopilot timer: {round((time.time() - start) / 60)} minutes passed, and {'files changed' if changed else 'no file changed'} since it started. "
    if time.time() >= limit:
        print(f"{passed}The time {'of the run' if limit == run['ends'] else f'for {ref}'} is up: run {command('next')}, and do what it says.")
        return 0
    file = project.runs / run["id"] / "timer.json"  # only for the timer after this one
    earlier = fwlib._read_json(file)
    quiet = 0 if changed else 1 + (earlier.get("quiet", 0) if (earlier.get("ref"), earlier.get("tree")) == (ref, before) else 0)
    fwlib.write_atomic(file, json.dumps({"ref": ref, "tree": after, "quiet": quiet}))
    if quiet > 1:
        passed += (
            f"This is timer {quiet} in a row without a change. A developer that was at work all that time, or a reviewer at work for 40 minutes, hangs: "
            "end it with `TaskStop`, and start a fresh one with the same brief. "
        )
    print(f"{passed}{'Any other helper' if quiet > 1 else 'A helper'} that is still at work: start this timer again with `run_in_background` ({command('timer')}), and end the turn. No helper at work: run {command('next')}.")
    return 0


def note(project, kind, text):
    """`autopilot.py note`: keep something for the morning report."""
    run = project.in_state("running")
    if not text.strip():
        raise Refused("the note is empty")
    line = {"time": time.time(), "kind": kind, "text": text.strip(), "ticket": (current(run) or {}).get("ref")}
    with open(project.runs / run["id"] / "notes.jsonl", "a", encoding="utf-8") as file:
        file.write(json.dumps(line) + "\n")
    print(f"noted for the morning: {one_line(text)}")
    return 0

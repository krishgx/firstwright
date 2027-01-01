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
import autopilot_report
import fwlib
import night_packages
import night_reviews
import night_session
import settings
from autopilot_finish import ignored_code, objections, place, tester_needed, tree_of
from autopilot_plan import Refused, one_line
from autopilot_run import SHORTEST, current, let_sleep, run_checks, tree_now

LONGEST = 2 * 3600  # seconds for one ticket
POLL = 20  # seconds between two looks of the timer
ASLEEP = 60  # seconds more than that: the computer slept
SURGEON, SECURITY, TESTER = "surgeon-reviewer", "security-reviewer", "test-automator"
BROKEN = "the project's own checks fail on the last finished commit"


class Step(NamedTuple):
    kind: str  # "begin": a new ticket can start; "work": go on with the current one; "park": set it aside; "over": the run ends
    text: str  # the exact next step for the session, complete on its own: also right after the conversation was summarized
    reason: str = ""  # for "over": why the run ends, for the user
    refused: str = ""  # the state of the files, when `finish` would refuse it whatever a review says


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


def bad_rounds(ticket, reviews, refused):
    """How many states of the code failed: a reviewer said no, `finish` would refuse them anyway, or it found a failing check."""
    states = {review["end"] for review in reviews if night_reviews.found_something(review)}
    return len(states.union(ticket.get("refused", ()), [refused] if refused else [])) + len(ticket.get("failed", ()))


def keep_refused(project, run, step):
    """Remember the state that this step sends back, so it stays a fix round."""
    now, ref = project.again(run), (current(run) or {}).get("ref")
    ticket = current(now)
    if step.refused and now["state"] == "running" and ticket and ticket["ref"] == ref and step.refused not in ticket.get("refused", ()):
        more = {"refused": [*ticket.get("refused", ()), step.refused]}
        project.store({**now, "tickets": [{**t, **more} if t["ref"] == ref else t for t in now["tickets"]]})


def time_is_up(project, run, ticket):
    """When this ticket has had its two hours of work. Waiting for a usage limit is no work."""
    return ticket["started"] + LONGEST + night_session.paused(project, run, ticket["ref"])


def out_of_time(project, run, ticket, now):
    """The question for the user when the time of this ticket is up, or ""."""
    if now >= run["ends"]:
        return "Not finished before the stop time. Go on with it?"
    if now >= time_is_up(project, run, ticket):
        return "Not finished in two hours. Go on with it, split it, or leave it out?"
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
    if question := out_of_time(project, run, ticket, now):
        return Step("park", park_text(run, question))
    with project.main_settings():
        limit = int(next(used.value for used in settings.effective("workflow") if used.setting.key == "max_fix_rounds"))
    tree = project.tree(run["id"])
    state = tree_now(tree)
    reasons = list(objections(run, ticket, tree, run.get("last") or run["base"], state))
    refused = state if reasons else ""
    reviews = night_reviews.read(project.reviews(run), ticket["started"])
    rounds = bad_rounds(ticket, reviews, refused)
    if rounds > limit:
        return Step("park", park_text(run, f"Still open after {limit} fix rounds: WHAT IS OPEN. How should it go on?"), refused=refused)
    todo = work(project, run, ticket, state, reasons, reviews, f"fix round {rounds} of {limit}")
    return Step("work", f"Autopilot, ticket {ticket['ref']} ({one_line(ticket['title'])}), in {tree}: {todo}", refused=refused)


def over(reason):
    return Step("over", f"Autopilot: the run ends, because {reason}. Run {command('next')}, and tell the user what it says.", reason)


def work(project, run, ticket, state, reasons, reviews, fix_round):
    """The next step for the current ticket, from the state of its files and the reasons why `finish` would refuse them."""
    ref, tree, last = ticket["ref"], project.tree(run["id"]), run.get("last") or run["base"]
    busy = f"If a helper of this ticket is still at work, start no other one: see that the timer runs ({command('timer')} with `run_in_background`), and end the turn. Otherwise "
    if reasons:
        return (
            f"{fix_round}, because `finish` would refuse these files whatever a reviewer says: {'; '.join(map(one_line, reasons))}. "
            f"{busy}start a fresh `firstwright:fullstack-developer` with these reasons word for word and {brief(project, run, ticket)}. It commits nothing. {waiting()}. "
            f"Start no review before this is solved. If the ticket cannot do without it, set the ticket aside instead: {command(f'park {ref} --question')} with one question."
        )
    if state in (tree_of(tree, last), ticket.get("from")):
        return (
            f"nothing is built yet. {busy}start a fresh `firstwright:fullstack-developer` with {brief(project, run, ticket)} as its brief. It commits nothing. {waiting()}. "
            f"If a developer already reported that nothing can or has to be built, set the ticket aside instead: {command(f'park {ref} --question')} with one question."
        )
    said = {review["role"]: review["verdict"] for review in reviews if review["start"] == review["end"] == state}  # the newest of each role
    again = "Then a new review follows, because the old one counts only for the old files"
    if no := [f"`firstwright:{role}`" for role, verdict in said.items() if night_reviews.found_something({"role": role, "verdict": verdict})]:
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
    looked = any(review["role"] == SECURITY for review in reviews)
    stuck = night_reviews.blocked({"role": TESTER, "verdict": said.get(TESTER) or ""})
    if stuck and (ticket.get("needs_tester") or not night_reviews.cannot_test(reviews, state)):
        return f"the tester could not test this ticket, and the plan or an earlier finding says that it must. Set it aside: {command(f'park {ref} --question')} with one question about what the tester missed, such as whether that tool may be installed."
    tested = said.get(TESTER) or not (tester_needed(project, run, ticket) or any(review["role"] == TESTER for review in reviews))
    tester = (
        f"`firstwright:{TESTER}` with {brief(project, run, ticket)}, for everything since `{run['base'][:10]}`. It changes no file, also no test: it reports a missing test as a finding. "
        "Only a plain last line `VERDICT: PASS` counts, without a condition"
    )
    if said.get(SURGEON) and (said.get(SECURITY) or not (added or looked)) and not tested:
        return f"the review of exactly these files is good, but no tester passed them. {busy}start {tester}. Change nothing until `finish`. {waiting()}."
    if said.get(SURGEON) and (said.get(SECURITY) or not (added or looked)):
        return f"the review of exactly these files is good. If something about it is not covered by any check, keep that for the morning with {command('note untested')}. Change no file, and run {command(f'finish {ref}')} with `--message` in the project's commit style, `--summary` with one short sentence for the user about what is better now, without technical words, and `--as fix`, `new` or `care`. It runs all checks, so give it a timeout of 10 minutes or run it in the background."
    security = "the change touches logins, permissions, payments, secrets, webhooks or packages"
    if added or looked:
        security = f"the change adds {one_line(', '.join(added))}" if added else "it already reviewed this ticket, and only a `PASS` for exactly these files counts"
    return (
        f"there is work that no reviewer has approved as it is now. {busy}read the last helper's report and the diff (`git diff {last[:10]}` and `git status`), and compare them with {brief(project, run, ticket)}. "
        f"If it changes what a user sees, open it in a browser and look at screenshots of each changed view, 360 and 1280 pixels wide, saved outside the project: "
        f"what looks off, such as uneven alignment, cut text or an outdated message, is not complete. Keep the best one for the morning page: {command('picture FILE --caption')} with a few words. Without a browser, keep that with {command('note untested')}. "
        f"Complete: start `firstwright:{SURGEON}` with that file and the diff's range{', and also' if added or looked else '; also'} `firstwright:{SECURITY}`{', because' if added or looked else ' when'} {security}. "
        f"Tell a reviewer that `finish` runs all checks itself, and that only a plain last line `VERDICT: SHIP` (`VERDICT: PASS` for security) counts, without a condition. "
        f"{'' if tested else f'At the same time start {tester}. '}"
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


def last_words(project, run, reason):
    """Asks once for the summary of the night, before the run ends, or "" when there is one or nothing to sum up."""
    done = [t for t in run["tickets"] if t["state"] == "finished"]
    notes = night_reviews.lines(project.runs / run["id"] / "notes.jsonl")
    if not done or run.get("summed") or any(note.get("kind") == "summary" for note in notes):
        return ""
    project.store({**run, "summed": True})
    facts = [one_line(t.get("summary") or t["title"]) for t in done] + [f"not good yet: {one_line(note['text'])}" for note in notes if note.get("kind") == "weak" and note.get("text")]
    return (
        f"Autopilot: the run can end, because {reason}. One step is left: the summary that the user reads first in the morning. Run {command('note summary HEADLINE --more STORY')}, both in plain words, as for somebody who does not read code. "
        "The headline is one short sentence with the best of the night, such as \"Your tasks are private now, and they have due dates.\" "
        "The story is two to four short sentences: what was wrong or missing before and what is better now, the most important first, and at the end what is not good yet. The page shows each sentence as a point of its own, so each one has to make sense alone. Repeat no headline, and claim nothing that is not in these facts: "
        f"{'; '.join(facts)}. Then run {command('next')}."
    )


def end(project, run, reason):
    """Store the run as `ended`, and let the computer sleep again. Returns what the session tells the user now."""
    run = project.latest()  # the user may have stopped it meanwhile
    if run["state"] == "running":
        run = {**run, "state": "ended", "ended": time.time(), "reason": reason}
        project.store(run)
        let_sleep(run.get("awake"))
    report, wrong = autopilot_report.close(project, run)
    over = f"Autopilot: the run {run['id']} is over. First end the timer and every helper that still runs with `TaskStop`, and the heartbeat with `CronDelete`, so nothing wakes you for nothing. "
    if wrong:
        over += f"Something about its report failed: {'; '.join(wrong)}. `/firstwright:autopilot report` tries again. "
    if not report:
        return f"{over}Tell the user this, and end the turn."
    import autopilot_page

    autopilot_page.show(project, autopilot_page.file_of(project, run))
    return (
        f"{over}The page of the morning is made, and opens in the user's browser. Say only this in the chat, and then end the turn; every detail is in `{autopilot_report.file_of(project, run)}`, for when they ask:"
        f"\n\n{autopilot_page.brief(project, run, time.time())}\n\nThis session is still in auto mode; `shift+tab` switches it."
    )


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
        ignored = ignored_code(tree)  # what the checks generated since the start is no work either
        run = project.in_state("running")  # the user may have stopped it meanwhile
        run = {**run, "ignored": ignored, "tickets": [{**t, **begun} if t["ref"] == ref else t for t in run["tickets"]]}
        project.store(run)
        autopilot_board.tell(project, ref, "in_progress")
        step = decide(project, run, now)
    keep_refused(project, run, step)
    print((last_words(project, run, step.reason) or end(project, run, step.reason)) if step.kind == "over" else step.text)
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
    ref, limit = ticket.get("ref"), min(run["ends"], time_is_up(project, run, ticket) if ticket else run["ends"])
    until, alive = min(start + minutes * 60, limit), start
    while (now := time.time()) < until:
        time.sleep(min(POLL, until - now))
        if ref and time.time() - now > POLL + ASLEEP:
            night_session.pause(project, run, now, time.time(), ref)
            limit = min(run["ends"], time_is_up(project, run, ticket))
            until, alive = min(until + time.time() - now, limit), time.time()
        latest = project.latest()
        passed = f"{round((time.time() - start) / 60)} minutes passed"
        if not latest or latest["id"] != run["id"] or latest["state"] != "running":
            print(f"Autopilot timer: {passed}, and the run is over. Start no timer and no helper, and end the turn.")
            return 0
        if (current(latest) or {}).get("ref") != ref:
            print(f"Autopilot timer: {passed}, and {ref or 'no ticket'} is no longer the current ticket, so this timer ends. Go on with your current step; when you wait for a helper, see that a timer runs: {command('timer')}.")
            return 0
        if (wrote := night_session.helper_wrote(project, run)) and time.time() - max(wrote, alive) > night_session.SILENT:
            print(
                f"Autopilot timer: {passed}, and no helper wrote anything for {round((time.time() - max(wrote, alive)) / 60)} minutes. One that is still at work hangs, such as after the internet was gone: "
                f"end it with `TaskStop`, and start a fresh one with the same brief; what it built is still there. Then start this timer again with `run_in_background` ({command('timer')}), and end the turn. "
                f"No helper at work: run {command('next')}."
            )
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


def picture(project, file, caption):
    """`autopilot.py picture`: keep a screenshot of the current ticket for the morning page."""
    import autopilot_page

    run = project.in_state("running")
    ticket = current(run)
    if not ticket:
        raise Refused("no ticket is being built, and a picture belongs to one")
    line = {"time": time.time(), **autopilot_page.keep_picture(project, run, ticket["ref"], file, caption)}
    write_note(project, run, line)
    print(f"kept for the morning: {line['text']}")
    return 0


def write_note(project, run, line):
    with open(project.runs / run["id"] / "notes.jsonl", "a", encoding="utf-8") as file:
        file.write(json.dumps(line) + "\n")


def note(project, kind, text, more="", run_this="", top=False):
    """`autopilot.py note`: keep something for the morning report."""
    run = project.in_state("running")
    ref = (current(run) or {}).get("ref")
    text = text.strip().removeprefix(f"{ref}:").strip()  # the report puts the ticket in front
    if not text:
        raise Refused("the note is empty")
    extra = {"more": one_line(more), "run": run_this.strip(), "top": top}
    write_note(project, run, {"time": time.time(), "kind": kind, "text": one_line(text), "ticket": ref, **{key: value for key, value in extra.items() if value}})
    print(f"noted for the morning: {one_line(text)}")
    return 0

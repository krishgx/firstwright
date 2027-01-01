"""The morning report: one page in plain words, from the files of the run and git. It is also right when the night died.

`text` only reads. `close` is for a run that ends now, `report` for the user, `notice` for the next session start.
"""

from __future__ import annotations

import time
from pathlib import Path

import autopilot_board
import fwlib
import night_reviews
import night_session
import settings
from autopilot_finish import move, note_move, tree_of
from autopilot_plan import Refused, one_line
from autopilot_run import Project, git, own_tree, tip, tree_now

SILENT = 45 * 60  # seconds without a sign of life; a waiting night leaves one every 20 minutes
ENDING = 30 * 60  # the same after the stop time: a healthy run still sets its ticket aside then
WEEK = 7 * 24 * 3600
STOP = "`/firstwright:autopilot stop`"


# --- what the files show -------------------------------------------------------------


def last_sign(project, run):
    """When the run was last seen at work."""
    times = [run.get("started") or 0, fwlib._read_json(night_session.file_of(project, run)).get("time") or 0]
    for file in (project.runs / run["id"]).iterdir():
        if not file.name.startswith((".", "report", "session", "sign")):  # reading the report or opening the session again is no work
            times.append(file.stat().st_mtime)
    for ticket in run.get("tickets", ()):
        times += [ticket.get("started") or 0, ticket.get("time") or 0]
    return max(times + [line["time"] for line in night_reviews.lines(project.reviews(run))])


def broke_off(project, run, now):
    """When a run that is still `running`, but no longer at work, was last seen; else None."""
    if run["state"] != "running":
        return None
    last = last_sign(project, run)
    return last if now - last > (ENDING if past_end(run, now) else SILENT) else None


def past_end(run, now):
    return now >= run.get("ends", now + 1)


def numbers(run, on=False):
    """The outcome, such as "2 finished, 1 waits for your answer"."""
    kinds = ["dependent" if "waits_for" in ticket else ticket["state"] for ticket in run.get("tickets", ())]
    words = {
        "finished": ("finished",) * 2,
        "parked": ("waits for your answer", "wait for your answer"),
        "dependent": ("waits for another ticket", "wait for another ticket"),
        "building": ("in work" if on else "not finished",) * 2,
        "waiting": ("not started",) * 2,
    }
    return ", ".join(f"{n} {word[n > 1]}" for kind, word in words.items() if (n := kinds.count(kind))) or "no tickets"


def clock(when):
    day = time.localtime(when)
    return f"{day.tm_mday} {time.strftime('%B, %H:%M', day)}"


def name(ticket):
    return f"**{ticket['ref']}: {sentence(ticket['title'])}**"


def sentence(text):
    text = one_line(text)
    return text if text.rstrip(")\"'`").endswith((".", "?", "!")) else f"{text}."


def plural(number, word):
    return f"{number} {word}{'' if number == 1 else 's'}"


# --- the parts -----------------------------------------------------------------------


def size(project, commit):
    """How much a commit changed, or "" when git cannot say."""
    rows = [row.split("\t") for row in git(project.main, "diff-tree", "-r", "-M", "--numstat", f"{commit}^", commit, check=False).splitlines()]
    if not rows:
        return ""
    added, removed = (sum(int(row[at]) for row in rows if row[at].isdigit()) for at in (0, 1))  # "-" for a picture
    return f": {plural(len(rows), 'file')}, {plural(added, 'line')} added, {removed} removed"


def finished(project, ticket, reviews):
    commit = ticket["commit"]
    files = git(project.main, "rev-parse", f"{commit}^{{tree}}", check=False)
    good = {
        r["role"] for r in reviews
        if files and r["start"] == r["end"] == files and r["time"] >= ticket.get("started", 0) and r["verdict"] == night_reviews.GOOD.get(r["role"])
    }
    proof = []
    if passed := [f"`{one_line(result['command'])}`" for result in ticket.get("results", ()) if not result["exit"]]:
        proof.append(f"passed {', '.join(passed)}")
    if good - {"test-automator"}:
        proof.append("reviewed" + (", also by the security reviewer" if "security-reviewer" in good else ""))
    if "test-automator" in good:
        proof.append("tried by the tester")
    shown = f"Proof: {'; '.join(proof)}. " if proof else ""
    return f"- {name(ticket)} {sentence(ticket['goal'])}\n  {shown}Commit {commit[:10]}{size(project, commit)}."


def answers(project, run):
    tickets, lines = run["tickets"], []
    for ticket in tickets:
        if ticket["state"] == "parked" and "waits_for" not in ticket:
            branch = ticket.get("branch")
            lines.append(f"- {name(ticket)} {sentence(ticket['question'])} " + (f"Its work so far is on the branch `{branch}`." if branch else "There is no work yet."))
            if kept := ticket.get("kept"):
                lines.append(f"  Files that git ignores are not on the branch, but kept in the folder `{(project.runs / run['id'] / 'ignored' / ticket['ref']).as_posix()}`: {', '.join(kept)}.")
            if after := [t["ref"] for t in tickets if t.get("waits_for") == ticket["ref"]]:
                lines.append(f"- Waiting for {ticket['ref']}: {', '.join(after)}.")
    return lines


def work_of(project, run, ticket):
    """Where the work of a ticket is that was being built."""
    tree, last = project.tree(run["id"]), run.get("last") or run["base"]
    if not (tree / ".git").exists():
        return "The night worktree is missing, so its work was not found."
    try:
        if tree_now(tree) in (tree_of(tree, last), ticket.get("from")):
            return "Begun, but there is no work yet."
    except (Refused, OSError):  # a helper changes the files right now
        return f"Its work, if there is any, is in the night worktree `{tree}`."
    return f"Its work is {'uncommitted ' if tip(tree, 'HEAD') == last else ''}in the night worktree `{tree}`."


def unfinished(project, run, on):
    lines = [f"- {name(t)} {'Being built now. ' if on else ''}{work_of(project, run, t)}" for t in run["tickets"] if t["state"] == "building"]
    if waiting := [f"{t['ref']} ({one_line(t['title'])})" for t in run["tickets"] if t["state"] == "waiting"]:
        lines.append(f"- Not started: {', '.join(waiting)}.")
    return lines


def ending(run, broke, now):
    start = f"Started {clock(run['started'])}. " if run.get("started") else ""
    if broke:
        limit = "" if now >= run["ends"] else ", or it waits for a usage limit to end"
        return f"{start}It seems to have broken off{limit}: it was last seen at work on {clock(broke)}. {STOP} closes it{'' if past_end(run, now) else f', and {night_session.GO_ON} goes on with it'}."
    if run["state"] == "running":
        if past_end(run, now):
            return f"{start}It is just ending: its stop time was {clock(run['ends'])}."
        return f"{start}It is still on, until {clock(run['ends'])}."
    when = run.get(run["state"])  # `ended` or `stopped`
    end = run["state"].capitalize() + (f" {clock(when)}." if when else ".")
    reason = f" Reason: {sentence(run['reason'])}" if run.get("reason") else ""
    seen = f" It had broken off before: it was last seen at work on {clock(run['last_seen'])}." if run.get("last_seen") else ""
    return f"{start}{end}{reason}{seen}"


def result(project, run, broke):
    """Where the finished work is."""
    branch, last = run["branch"], run.get("last")
    ref = f"refs/heads/{branch}"
    if not last:
        said = f"Nothing is finished, so there is no new work on the branch `{branch}`."
    elif not tip(project.main, ref):
        said = f"The branch `{branch}`, which had the finished work, is gone. Its last commit was {last[:10]}."
    elif git(project.main, "merge-base", last, ref, check=False) != last:
        said = f"The last finished commit {last[:10]} is not on the branch `{branch}`." + (f" {STOP} puts it there if the night was cut off." if broke else "")
    else:
        said = f"The finished work is on the branch `{branch}`."
    return f"{said} The night pushed and merged nothing.{untested(project, run)}"


def untested(project, run):
    """A sentence when no tester passed everything together, which happens when the last ticket was set aside."""
    with project.main_settings():
        wanted = next(used.value for used in settings.effective("workflow") if used.setting.key == "require_tester")
    if not run.get("last") or not wanted or run["state"] == "running":
        return ""
    files = git(project.main, "rev-parse", f"{run['last']}^{{tree}}", check=False)
    passed = any(r["role"] == "test-automator" and r["start"] == r["end"] == files and r["verdict"] == "PASS" for r in night_reviews.read(project.reviews(run), 0))
    return "" if passed else " No tester tried the whole night together, so do that before you merge."


def text(project, run, now):
    """The report as Markdown. Changes nothing."""
    broke = broke_off(project, run, now)
    on = run["state"] == "running" and not broke
    tickets, reviews = run["tickets"], night_reviews.read(project.reviews(run), 0)
    noted = {"choice": [], "untested": [], "found": [], "weak": [], "todo": [], "try": [], "summary": []}
    for note in night_reviews.lines(project.runs / run["id"] / "notes.jsonl"):
        if note.get("kind") in noted and isinstance(note.get("text"), str):
            said = " ".join(filter(None, (one_line(note["text"]), note.get("more"), f"`{note['run']}`" if note.get("run") else "")))
            noted[note["kind"]].append(f"- {note['ticket']}: {said}" if note.get("ticket") else f"- {said}")
    summary = [line[line.index("- ") + 2:] for line in noted["summary"][-1:]]
    done = [finished(project, ticket, reviews) for ticket in tickets if ticket["state"] == "finished"]
    parts = {
        "Finished": done,
        "Decided for you": noted["choice"],
        "Waits for your answer": answers(project, run),
        "For you to do": noted["todo"] + noted["try"],
        "Weak results": noted["weak"],
        "Not finished": unfinished(project, run, on),
        "Not tested": noted["untested"] or (["Nothing was noted."] if done else []),
        "Other work noticed": noted["found"],
        "The night so far" if on else "How the night ended": [ending(run, broke, now)],
    }
    day = time.strptime(run["id"][:10], "%Y-%m-%d")
    number = f", run {run['id'][11:]}" if run["id"][11:] else ""
    first = f"The night is {'just ending' if past_end(run, now) else 'still on'}. " if on else "The night seems to have broken off. " if broke else ""
    return "\n\n".join([
        f"# Night of {day.tm_mday} {time.strftime('%B %Y', day)}{number}",
        f"{first}{numbers(run, on)}.",
        *summary,
        *(f"## {title}\n\n" + "\n".join(lines) for title, lines in parts.items() if lines),
        result(project, run, broke),
    ]) + "\n"


# --- who gets it ---------------------------------------------------------------------


def complete(project, run):
    """Move the night branch to the last finished commit when `finish` died right before that."""
    tree, branch, last = project.tree(run["id"]), run["branch"], run.get("last")
    head = tip(project.main, f"refs/heads/{branch}")
    if not last or run.get("moved") == last or not head or head != tip(project.main, f"{last}^"):
        return
    if own_tree(tree, branch):
        if tree_now(tree) != tree_of(tree, last):  # someone worked on since then
            return
        move(tree, branch, head, last)
    elif any(name == branch and Path(path, ".git").exists() for path, name in fwlib.worktrees(project.main)):
        return
    else:
        git(project.main, "update-ref", f"refs/heads/{branch}", last, head)
    note_move(project, run, last)


def file_of(project, run):
    return project.runs / run["id"] / "report.md"


def close(project, run):
    """(the report or "", [what went wrong]) of a run that is over now. Never fails: the end of a night matters more."""
    said, wrong = [], []

    def unread():
        project.report_read(run).unlink(missing_ok=True)  # an earlier look did not show the end

    def write():
        said.append(text(project, run, time.time()))
        fwlib.write_atomic(file_of(project, run), said[0])

    def free():
        for ticket in run["tickets"]:
            if ticket["state"] == "building":  # else no later plan would find it
                autopilot_board.tell(project, ticket["ref"], "todo", f"Autopilot: not finished when the night ended. {work_of(project, run, ticket)}")

    def picture_page():  # last, because the ones before it matter more
        import autopilot_page

        fwlib.write_atomic(autopilot_page.file_of(project, run), autopilot_page.page(autopilot_page.look(project, project.again(run), time.time())))

    for step in (unread, lambda: complete(project, run), write, free, picture_page):
        try:
            step()
        except Exception as exc:  # noqa: BLE001
            wrong.append(one_line(exc))
    return "".join(said), wrong


def report(project):
    """`autopilot.py report`: write the page and the long version of the newest run that was started, open the page, and print the short one."""
    run, now = project.latest(started=True), time.time()
    if not run:
        raise Refused("no night was started yet, so there is no report")
    if run["state"] != "running":
        try:
            complete(project, run)
        except (Refused, OSError) as exc:
            print(f"note: the night branch could not be completed: {one_line(exc)}")
    import autopilot_page

    fwlib.write_atomic(file_of(project, run), text(project, run, now))
    fwlib.write_atomic(autopilot_page.file_of(project, run), autopilot_page.page(autopilot_page.look(project, run, now)))
    print(f"{autopilot_page.brief(project, run, now)}\nEvery detail: {file_of(project, run)}")
    if run["state"] != "running" or broke_off(project, run, now):
        autopilot_page.show(project, autopilot_page.file_of(project, run))
    if run["state"] != "running" or broke_off(project, run, now):  # else nobody would hear how the night ended
        fwlib.write_atomic(project.report_read(run), "")
    return 0


def opened_again(folder, session):
    """The line when the session of a running night was closed and opened again, or None. Its limits are gone then."""
    project = Project(folder)
    run = project.latest(started=True)
    if not run or run["session"] != session:
        return None
    night_session.closed(project, run)  # also after its end, else the limits for helpers would stay
    if run["state"] != "running":
        return None
    return (
        f"firstwright: the autopilot run {run['id']} of this session is still on, but closing the session switched off its limits and its helpers. "
        f"Type {night_session.GO_ON} to go on with it, or {STOP} to end it. Until then, do no work on it. "
        "If the session is still open in another window, close this one instead: two of them would build at once."
    )


def notice(folder):
    """The line for the next session start while nobody has read how the newest night ended, or None."""
    project, now = Project(folder), time.time()
    run = project.latest(started=True)
    if not run or project.report_read(run).exists():
        return None
    broke = broke_off(project, run, now)
    if run["state"] == "running" and not broke:
        return None
    if now - (broke or run.get(run["state"]) or last_sign(project, run)) > WEEK:
        return None
    return f"firstwright: last night's autopilot run {'seems to have broken off' if broke else 'is over'} ({numbers(run)}). See the report with /firstwright:autopilot report."

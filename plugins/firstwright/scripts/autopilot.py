"""Autopilot's run: keep the plan of a night, prove that the project works where the night happens, start and stop.

Usage, from anywhere in the project:
    autopilot.py save FILE              check the plan (JSON) and write the run
    autopilot.py check                  run the plan's checks in the night worktree, on the starting commit
    autopilot.py show [--json]          the plan and the check results
    autopilot.py discard                remove a planned run, unless its worktree holds work
    autopilot.py start                  start the planned run; only in its worktree, and only when night_hook.py answers
    autopilot.py continue               go on with a running run after its session was closed; in the night worktree
    autopilot.py finish REF [--message TEXT] [--summary TEXT] [--as fix|new|care]    commit a ticket, only with proof; in the night worktree
    autopilot.py park REF --question TEXT       set a ticket aside with its work on a branch; in the night worktree
    autopilot.py next                   begin the next ticket or end the run when it is time, and print the next step
    autopilot.py timer [--minutes N]    for the background: wait, then say what to do about a helper that still works
    autopilot.py note choice|untested|found|weak|todo|try|summary TEXT [--more TEXT] [--run COMMAND] [--top]    keep something for the morning
    autopilot.py picture FILE --caption TEXT    keep a screenshot for the morning page
    autopilot.py stop [--reason TEXT]   stop the running one, from any session; deletes nothing
    autopilot.py report                 the morning page of the newest run that was started, also after a crash

A run is `.firstwright/autopilot/<date>/` in the main checkout: `run.json`, which only this script writes,
`reviews.jsonl`, which only the helper hooks write (night_reviews.py), `notes.jsonl` for the morning report,
`report.md`, and one `<ref>.md` per ticket for the developer who builds it.

Exit codes: 0 done (`check`: every check passed); 1 refused, failed, or a check failed; 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time

import autopilot_finish
import autopilot_next
import autopilot_report
import conffile
import fleet
import fwlib
import night_beat
import night_data
import night_session
import settings
import worktree_setup
from autopilot_plan import GROUPS, Refused, one_line, read_plan, ticket_text
from autopilot_run import (
    SHORTEST,
    Project,
    git,
    keep_awake,
    let_sleep,
    on_battery,
    own_tree,
    result_line,
    run_checks,
    tip,
)

SIGN_AGE = 60  # seconds
AT_NIGHT = {"finish", "park", "next", "timer", "note", "picture"}  # only in a session with the night's limits
ASK_FIRST = (
    "Ask the user: point it to a local one in the night worktree, or, when it holds only test data or nothing at night uses it, "
    "list it with these words under `allowed_data` in the plan, and save the plan again"
)
GUARD_OFF = "the setting `guard` is not `enforce`, so helpers would only be warned. The user sets it to `enforce`, never the session"


def save(project, file):
    base = tip(project.root, "HEAD")
    if not base:
        raise Refused("this repository has no commit yet, and the night starts from one")
    plan = read_plan(file, project.root)
    earlier = project.latest()
    if earlier and earlier["state"] == "running":
        raise Refused(f"the run {earlier['id']} is running, so no other one can be planned")
    if earlier and earlier["state"] != "planned":
        earlier = None
    dirty = git(project.root, "status", "--porcelain", "--untracked-files=normal")
    run_id = earlier["id"] if earlier else project.new_id()
    run = {
        "id": run_id, "state": "planned", "saved": time.time(), "base": base, "branch": f"night/{run_id}",
        "stop_at": plan.get("stop_at") or settings.effective("autopilot")[0].value,
        "checks": plan["checks"], "packages": plan["packages"], "allowed_data": plan.get("allowed_data", []), "order": [t["ref"] for t in plan["tickets"]],
        "tickets": [{**ticket, "state": "waiting"} for ticket in plan["tickets"]], "later": plan["later"],
        "worktree": earlier.get("worktree") if earlier else None, "checked": None,
    }
    folder = project.runs / run_id
    new, old = (folder.with_name(f".{run_id}.{end}") for end in ("new", "old"))
    if not (project.runs / ".gitignore").exists():
        fwlib.write_atomic(project.runs / ".gitignore", "*\n")
    try:
        for ticket in plan["tickets"]:
            fwlib.write_atomic(new / f"{ticket['ref']}.md", ticket_text(ticket))
        fwlib.write_atomic(new / "run.json", json.dumps(run, indent=2) + "\n")
        if earlier:
            os.replace(folder, old)
        try:
            os.replace(new, folder)
        except OSError:
            if earlier:
                os.replace(old, folder)
            raise
        shutil.rmtree(old, ignore_errors=True)
    finally:
        shutil.rmtree(new, ignore_errors=True)
    print(f"saved: {folder}")
    if dirty:
        print("note: this checkout has uncommitted changes. The night starts from the last commit and does not have them.")
    return 0


def remove_tree(project, run):
    if project.tree(run["id"]).exists():
        git(project.main, "worktree", "remove", "--force", str(project.tree(run["id"])))
    git(project.main, "worktree", "prune")
    if tip(project.main, f"refs/heads/{run['branch']}"):
        git(project.main, "branch", "-D", run["branch"])


def prepare(project, run):
    """The night worktree at the base commit: this run's own one, or a new one."""
    tree, made = project.tree(run["id"]), run["worktree"]
    if tree.exists() or tip(project.main, f"refs/heads/{run['branch']}"):
        advice = "Use `discard`, then save the plan again"
        if not made or not made["ready"] or not own_tree(tree, run["branch"]):
            raise Refused(f"{tree} or the branch {run['branch']} exists, but is not a complete worktree of this run. {advice}")
        if tip(tree, "HEAD") != run["base"]:
            raise Refused(f"{tree} is not at the commit {run['base'][:10]} that this plan starts from. {advice}")
        if changed := git(tree, "status", "--porcelain", "--untracked-files=no"):
            print(f"note: files in the night worktree differ from the commit: {one_line(changed)}")
        return tree
    run["worktree"] = {"path": str(tree), "base": run["base"], "ready": False}
    project.store(run)
    try:
        worktree_setup.create(tree, run["branch"], run["base"])
        worktree_setup._hide_from_git(project.main, tree)  # `create` does it only for the checkout it runs in
    except BaseException:
        remove_tree(project, run)
        run["worktree"] = None
        project.store(run)
        raise
    run["worktree"]["ready"] = True
    project.store(run)
    return tree


def empty_folders(tree):
    """The folders that are a repository of their own. A worktree has them empty, so nothing in them can be built at night."""
    listed = (row.partition("\t") for row in git(tree, "ls-files", "--stage", "-z").split("\0"))
    return [path for mode, _, path in listed if mode.startswith("160000 ") and not (tree / path / ".git").exists()]


def check(project):
    run = project.in_state("planned")
    run["checked"] = None
    project.store(run)
    tree = prepare(project, run)
    if empty := empty_folders(tree):
        print(f"note: {', '.join(empty)} is a git repository of its own and empty in the night worktree, so no ticket can change anything there tonight")
    if wrong := night_data.wrong(run, tree, ASK_FIRST):
        raise Refused(*wrong)
    results = run_checks(tree, run["checks"])
    run["checked"] = {"commit": tip(tree, "HEAD"), "results": results}
    project.store(run)
    return int(any(result["exit"] for result in results))


def ticket_state(ticket):
    if ticket["state"] == "finished":
        return f"finished, commit {ticket['commit'][:10]}"
    if ticket["state"] == "parked":
        return f"parked, waits for {ticket['waits_for']}" if "waits_for" in ticket else f"parked: {one_line(ticket['question'])}"
    return ticket["state"]


def show(project, as_json):
    run = project.latest()
    if not run:
        raise Refused("there is no run; save a plan first")
    if as_json:
        print(json.dumps(run, indent=2))
        return 0
    print(f"Night run {run['id']} ({run['state']})")
    print(f"Branch: {run['branch']}, from commit {run['base'][:10]}")
    print(f"Stop time: {run['stop_at']}")
    print(f"New packages allowed: {one_line(', '.join(run['packages'])) or 'none'}")
    if run.get("allowed_data"):
        print(f"Data on other computers that the user allows tonight: {one_line(', '.join(run['allowed_data']))}")
    print("\nTickets, in this order:")
    for number, ticket in enumerate(run["tickets"], 1):
        state = "" if run["state"] == "planned" else f" ({ticket_state(ticket)})"
        print(f"  {number}. {ticket['ref']}: {one_line(ticket['title'])}{state}")
    for group, name in GROUPS.items():
        if rows := [t for t in run["later"] if t["group"] == group]:
            print(f"\n{name}:")
            for ticket in rows:
                print(f"  - {ticket['ref']}: {one_line(ticket['title'])} ({one_line(ticket['reason'])})")
    print("\nChecks:")
    for line in map(result_line, run["checked"]["results"]) if run["checked"] else (f"not run yet: {one_line(c)}" for c in run["checks"]):
        print(f"  {line}")
    return 0


def discard(project):
    run = project.in_state("planned")
    tree, branch, made = project.tree(run["id"]), run["branch"], run["worktree"]
    if made:  # without it, this run never made a worktree
        if tree.exists():
            if not own_tree(tree, branch):
                now = git(tree, "symbolic-ref", "--short", "HEAD", check=False) or "no branch"
                raise Refused(f"{tree} is on {now} and not on {branch}, so nothing was removed")
            if changed := git(tree, "status", "--porcelain", "--untracked-files=normal"):
                raise Refused(f"{tree} has changes, so nothing was removed: {changed}")
        now = tip(project.main, f"refs/heads/{branch}")
        if now and now != made["base"]:
            commits = git(project.main, "log", "--oneline", "-n", "10", f"{made['base']}..{now}")
            raise Refused(f"{branch} has moved, so nothing was removed: {commits or now[:10]}")
        remove_tree(project, run)
    shutil.rmtree(project.runs / run["id"])
    print(f"discarded the run {run['id']}")
    return 0


# --- start and stop ----------------------------------------------------------------


def next_time(clock, now):
    """When the clock shows this time next, in seconds since 1970."""
    day, (hour, minute) = time.localtime(now), map(int, clock.split(":"))
    ends = [time.mktime((day.tm_year, day.tm_mon, day.tm_mday + later, hour, minute, 0, 0, 0, -1)) for later in (0, 1)]
    return next(end for end in ends if end > now)


def take_sign(project, run, now, way="/firstwright:autopilot"):
    """What is wrong with the sign that the night hook left for this command, or "". A sign counts once."""
    file, session = project.sign(run), os.environ.get("CLAUDE_CODE_SESSION_ID")
    sign = fwlib._read_json(file)
    file.unlink(missing_ok=True)
    when = sign.get("time")
    if not session or sign.get("session") != session or not isinstance(when, (int, float)) or not 0 <= now - when <= SIGN_AGE:
        return f"the night hook did not answer, so nothing would guard the night. The user types `{way}` in this session"
    if (mode := sign.get("mode")) != "auto":
        return f"the session is in the permission mode {mode!r}, and the night needs auto mode. The user switches it (shift+tab), never the session"
    return ""


def why_not(project, run, now, ends):
    """Every reason why this run cannot start now."""
    tree, base, checked = project.tree(run["id"]), run["base"], run["checked"]
    if not checked or checked["commit"] != base or any(result["exit"] for result in checked["results"]):
        yield "the checks have not passed on the starting commit; run `check`"
    if next_time(run["stop_at"], run.get("saved", 0)) <= now:
        yield f"the plan was for the night before: its stop time {run['stop_at']} has passed. Go through it with the user and save it again"
    if project.root != os.path.realpath(tree):
        yield f"this command does not run in the night worktree; enter {tree} first"
    if not own_tree(tree, run["branch"]):
        yield f"{tree} is not on the branch {run['branch']}"
    elif tip(tree, "HEAD") != base:
        yield f"{tree} is not at the commit {base[:10]} that this plan starts from"
    elif changed := git(tree, "status", "--porcelain", "--untracked-files=normal"):
        yield f"{tree} has changes: {changed}"
    yield from night_data.wrong(run, tree, ASK_FIRST)
    if ends - now < SHORTEST:
        yield f"the stop time {run['stop_at']} is less than 30 minutes away"
    settings.load_options(session=os.environ.get("CLAUDE_CODE_SESSION_ID"))  # only hooks get the plugin options
    if fwlib.option("guard") != "enforce":
        yield GUARD_OFF
    if wrong := take_sign(project, run, now):
        yield wrong


def start(project):
    run, now = project.in_state("planned"), time.time()
    ends = next_time(run["stop_at"], now)
    if reasons := list(why_not(project, run, now, ends)):
        raise Refused(*reasons)
    ignored = autopilot_finish.ignored_code(project.tree(run["id"]))
    awake = keep_awake(int(ends - now))
    try:
        project.store({
            **run, "state": "running", "session": os.environ["CLAUDE_CODE_SESSION_ID"], "started": now, "ends": ends, "awake": awake, "ignored": ignored,
        })
    except BaseException:
        let_sleep(awake)
        raise
    night_session.saw(project, run, os.environ["CLAUDE_CODE_SESSION_ID"])  # the sign showed that the hook answers
    print(f"started: the run {run['id']}, until {run['stop_at']}")
    if not awake:
        print("warning: this computer cannot be kept awake from here, so the user turns off its sleep for the night")
    elif on_battery():
        print("warning: this Mac runs on battery. Plug it in, and leave the lid open")
    if os.environ.get("CLAUDE_CODE_DISABLE_CRON"):
        print("warning: CLAUDE_CODE_DISABLE_CRON switches off schedules, so nothing wakes this session after a usage limit. The user removes it and starts a new session")
    print(f"now {night_beat.ASK}")
    os.environ["CLAUDE_PROJECT_DIR"] = str(project.main)  # a fleet.conf that is not in git is only there
    crew = fleet.load()
    if elsewhere := [name for role, name in fleet.names().items() if fleet.outside(crew, role)]:
        print(f"warning: the fleet preset {crew.preset} gives {', '.join(elsewhere)} to another tool. At night the built-in Claude helper is used")
    return 0


def go_on(project):
    """`autopilot.py continue`: the session was closed and opened again, or a new one takes over."""
    run, now = project.in_state("running"), time.time()
    _, _, reasons = autopilot_finish.place(project, run)
    last, session = autopilot_report.last_sign(project, run), os.environ.get("CLAUDE_CODE_SESSION_ID")
    if session != run["session"] and now - last <= autopilot_report.SILENT:
        reasons.append(
            f"another session was at work on this run {round((now - last) / 60)} minutes ago, and two must not build at once. "
            f"The user opens that one again (`claude --resume {run['session']}`), or waits until it has been silent for 45 minutes"
        )
    reasons += night_data.wrong(run, project.tree(run["id"]), "Point it to a local one in the night worktree")
    settings.load_options(session=session)  # only hooks get the plugin options
    if fwlib.option("guard") != "enforce":
        reasons.append(GUARD_OFF)
    if wrong := take_sign(project, run, now, "/firstwright:autopilot continue"):
        reasons.append(wrong)
    if reasons:
        raise Refused(*reasons)
    let_sleep(run.get("awake"))
    replaced = [old for old in dict.fromkeys([*run.get("replaced", ()), run["session"]]) if old != session]
    run = {**run, "session": session, "replaced": replaced, "awake": keep_awake(int(run["ends"] - now)) if run["ends"] > now else None}
    project.store(run)
    night_session.came_back(project, run, last)
    (project.runs / run["id"] / "stops.json").unlink(missing_ok=True)
    print(f"continued: the run {run['id']}, until {run['stop_at']}. Helpers and the timer of the closed session are gone, so start new ones when `next` asks for them")
    print(f"now {night_beat.ASK}, unless `CronList` shows that it is still there")
    return 0


def stop(project, reason):
    broken = [file for file, run in project.every() if not run]
    for file in broken:
        aside = file.with_name(f"run.broken-{time.time_ns()}.json")
        os.replace(file, aside)
        print(f"set aside: {aside}, because it cannot be read. If that run kept this computer awake, that ends by itself at its stop time")
    run = project.latest()
    if not run or run["state"] != "running":
        if broken:
            return 0
        raise Refused(f"nothing to stop: the run {run['id']} is {run['state']}" if run else "nothing to stop: there is no run")
    now = time.time()
    try:
        seen = autopilot_report.broke_off(project, run, now)  # storing the run hides it
    except Exception:  # noqa: BLE001 - nothing about the report keeps a run from being stopped
        seen = None
    run = {**run, "state": "stopped", "stopped": now, "reason": reason, **({"last_seen": seen} if seen else {})}
    project.store(run)
    let_sleep(run.get("awake"))
    print(f"stopped: the run {run['id']}. Its work stays on {run.get('branch')}")
    print("In the session that built it: end the timer and every helper that still runs with `TaskStop`, and the heartbeat with `CronDelete`")
    report, wrong = autopilot_report.close(project, run)
    if wrong:
        print(f"note: something about the report failed: {'; '.join(wrong)}. `/firstwright:autopilot report` tries again")
    elif report:
        print(f"report: {autopilot_report.file_of(project, run)}")
    return 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="autopilot.py", description="Plan a night of work.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("save", help="check a plan and write the run").add_argument("file", help="the plan as JSON")
    sub.add_parser("check", help="run the plan's checks in the night worktree")
    sub.add_parser("show", help="show the newest run").add_argument("--json", action="store_true")
    sub.add_parser("discard", help="remove a planned run")
    sub.add_parser("start", help="start the planned run")
    sub.add_parser("continue", help="go on with the running run after its session was closed")
    sub.add_parser("stop", help="stop the running one").add_argument("--reason", default="", help="why, for the report")
    sub.add_parser("report", help="the morning report of the newest night")
    sub.add_parser("next", help="what to do now")
    timer = sub.add_parser("timer", help="wait in the background for a helper that may hang")
    timer.add_argument("--minutes", type=int, default=20)
    note = sub.add_parser("note", help="keep something for the morning report")
    note.add_argument("kind", choices=("choice", "untested", "found", "weak", "todo", "try", "summary"))
    note.add_argument("text", help="one short sentence without technical words")
    note.add_argument("--more", default="", help="one more sentence: why, or what happens otherwise")
    note.add_argument("--run", default="", help="the command that the user runs, for todo")
    note.add_argument("--top", action="store_true", help="important enough to see at one glance")
    picture = sub.add_parser("picture", help="keep a screenshot of the current ticket for the morning page")
    picture.add_argument("file")
    picture.add_argument("--caption", required=True, help="what it shows, in a few words")
    finish = sub.add_parser("finish", help="commit a ticket when everything proves that it is done")
    finish.add_argument("ref", help="the ticket")
    finish.add_argument("--message", default="", help="the commit message; otherwise the ticket's title")
    finish.add_argument("--summary", default="", help="for the user: what is better now, in one short sentence")
    finish.add_argument("--as", dest="kind", default="", choices=("fix", "new", "care"), help="a fixed bug, something new, or clean-up")
    park = sub.add_parser("park", help="set a ticket aside and keep its work on a branch")
    park.add_argument("ref", help="the ticket")
    park.add_argument("--question", required=True, help="what the user has to answer")
    args = parser.parse_args(argv)
    try:
        project = Project()
        conffile.refuse_outside(project.main, project.runs, project.trees)
        os.environ["CLAUDE_PROJECT_DIR"] = project.root  # for the settings and worktree_setup.py
        if args.cmd in AT_NIGHT:
            night_session.need_limits(project)
        if args.cmd == "continue":
            return go_on(project)
        if args.cmd == "start":
            return start(project)
        if args.cmd == "stop":
            return stop(project, args.reason)
        if args.cmd == "report":
            return autopilot_report.report(project)
        if args.cmd == "finish":
            return autopilot_finish.finish(project, args.ref, args.message, args.summary, args.kind)
        if args.cmd == "park":
            return autopilot_finish.park(project, args.ref, args.question)
        if args.cmd == "next":
            return autopilot_next.next_step(project)
        if args.cmd == "timer":
            return autopilot_next.timer(project, args.minutes)
        if args.cmd == "note":
            return autopilot_next.note(project, args.kind, args.text, args.more, args.run, args.top)
        if args.cmd == "picture":
            return autopilot_next.picture(project, args.file, args.caption)
        if args.cmd == "save":
            return save(project, args.file)
        if args.cmd == "show":
            return show(project, args.json)
        return check(project) if args.cmd == "check" else discard(project)
    except (Refused, worktree_setup.Stop, OSError, ValueError) as exc:
        for message in exc.args if isinstance(exc, Refused) else [exc]:
            print(f"error: {one_line(message)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

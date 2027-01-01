"""No milestone is done without the tester's PASS for exactly this code.

Usage:
  test_gate.py check [REF]                 whether the tester passed the code as it is now
  test_gate.py skip REF --reason "..."     the user's clear yes to go on without; leaves a note on the ticket

The helper hooks call `record`: one line for each tester that stops, with the state of the files at that moment.
Through gate_hook.py it refuses to move a milestone to in_review or done without such a result. `require_tester = no` under [workflow] switches it off.

Results live in the user's cache folder, one file for each project, so that no check of the project trips over them.
The project's `.firstwright/` does not count as code.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sys
import time
import zlib
from pathlib import Path

import conffile
import full_run
import fwlib
import guard_core
import night_hook
import night_reviews
import settings
import tracker_sync

TESTER = "test-automator"
KEPT = 20
CLOSING = ("in_review", "done")
HOUR = 3600
TRACKER = re.compile(r"tracker_[a-z]+\.py")
TICKET_FILE = re.compile(r"(?:^|/)\.firstwright/tickets/([A-Za-z0-9._-]+)\.md$")


def wanted():
    return next(row.value for row in settings.effective("workflow") if row.setting.key == "require_tester")


def _file(folder):
    """Where the results of this project are. Its worktrees share them."""
    main = night_reviews.main_of(folder)
    if not main:
        return None
    path = os.path.realpath(main)
    return full_run.folder() / "test-results" / f"{os.path.basename(path)}-{zlib.crc32(os.fsencode(path)):08x}.json"


def _load(file):
    data = fwlib._read_json(file)
    return {
        "results": [r for r in data.get("results") or [] if isinstance(r, dict)],
        "started": data.get("started") if isinstance(data.get("started"), dict) else {},
        "accepted": data.get("accepted") if isinstance(data.get("accepted"), dict) else {},
        "skipped": data.get("skipped") if isinstance(data.get("skipped"), dict) else {},
    }


@contextlib.contextmanager
def _changing(file):
    """The data to change, which is saved at the end. Two testers that stop together wait for each other."""
    file.parent.mkdir(parents=True, exist_ok=True)
    with conffile.locked(file):
        data = _load(file)
        yield data
        fwlib.write_atomic(file, json.dumps(data, indent=1) + "\n")


# --- the code ----------------------------------------------------------------------


def _git(folder, *args):
    """The output of a git command, or "" when it fails."""
    import autopilot_run  # it loads much, and most hook calls do not need it

    return autopilot_run.git(folder, *args, check=False)


def code_now(folder):
    """The git tree of the files as they are now, without `.firstwright/`."""
    import autopilot_run

    return autopilot_run.tree_now(folder, without=".firstwright")


def _changed(folder, old, new, gone=True):
    """The files that differ between two trees or commits; without `gone`, not those that only the old one has."""
    kind = () if gone else ("--diff-filter=d",)
    return {path for path in _git(folder, "diff-tree", "-r", "--name-only", "-z", *kind, old, new).split("\0") if path and not path.startswith(".firstwright/")}


def _default_branches(folder):
    """The refs of the branch that finished work goes to, on the remote and here."""
    there = _git(folder, "rev-parse", "--verify", "--quiet", "--symbolic-full-name", "refs/remotes/origin/HEAD")
    names = [there.replace("refs/remotes/origin/", "", 1)] if there else ["main", "master"]
    refs = [f"refs/{place}/{name}" for name in names for place in ("remotes/origin", "heads")]
    return [ref for ref in refs if _git(folder, "rev-parse", "--verify", "--quiet", ref)]


def _branch(folder):
    return _git(folder, "symbolic-ref", "--quiet", "HEAD")


def _base(folder):
    """The commit where this branch left the default one; "" on the default branch itself and without any commit."""
    defaults = _default_branches(folder)
    if _branch(folder) in defaults:
        return ""
    return next(filter(None, (_git(folder, "merge-base", "HEAD", ref) for ref in defaults)), "")


# --- what the tester said ----------------------------------------------------------


def said(report):
    """PASS, PARTIAL, or what else the verdict line says. Only the single word is a PASS: nobody can list every way to add a condition."""
    words = night_reviews.verdict(report)
    if words.rstrip(".! *_`") != "PASS":
        return words
    return "PARTIAL" if re.search(r"^[\s*_`#>]*STATUS:[\s*_`]*partial", report, re.IGNORECASE | re.MULTILINE) else "PASS"


def record(payload, event, seconds=0):
    """Note that a tester starts or stops. Never raises. It saves the verdict also when git cannot say in time what the tester saw."""
    try:
        if fwlib.agent_role(payload.get("agent_type")) != TESTER or not wanted():
            return
        folder = fwlib.git_root(Path(payload.get("cwd") or fwlib.project_dir()) / "_")
        file = folder and _file(folder)
        if not file:
            return
        agent = str(payload.get("agent_id") or "")
        if event == "start":
            tree = code_now(folder)
            with _changing(file) as data:
                data["started"] = {**dict(list(data["started"].items())[-KEPT:]), agent: tree}
            return
        result = {"time": int(time.time()), "verdict": said(payload.get("last_assistant_message") or ""), "head": _git(folder, "rev-parse", "HEAD")}
        try:
            with night_hook.deadline(seconds) if seconds else contextlib.nullcontext():
                result.update(tree=code_now(folder), base=_base(folder), branch=_branch(folder))
            # The tester may add tests while it works. Any other change means that it saw two versions.
            start = _load(file)["started"].get(agent)
            if start and (other := sorted(path for path in _changed(folder, start, result["tree"]) if not _is_test(path))):
                result["changed"] = other[:5]
        except Exception:  # noqa: BLE001 - too slow or broken: then the verdict counts for this commit, for an hour
            result["tree"] = ""
        with _changing(file) as data:
            data["started"].pop(agent, None)
            data["results"] = [*data["results"], result][-KEPT:]
    except Exception:  # noqa: BLE001, S110 - a helper hook never fails because of the gate
        pass


def _is_test(path):
    return bool(guard_core.TEST_DIR.search(path) or guard_core.TEST_FILE.search(os.path.basename(path)))


def objection(folder, ref=""):
    """Why this code does not count as tested, or "". A milestone that passed on its branch stays so after the merge."""
    file = _file(folder)
    if not file:
        return ""
    now, data = code_now(folder), _load(file)
    if ref in data["skipped"]:
        return ""
    newest = data["results"][-1] if data["results"] else {}
    if newest.get("tree") == "" and newest.get("head") == _git(folder, "rev-parse", "HEAD") and time.time() - newest["time"] < HOUR:
        return "" if newest["verdict"] == "PASS" else f"the last tester says {newest['verdict'] or 'nothing with a VERDICT line'!r}, and only the single word PASS counts"
    if here := [r for r in data["results"] if r.get("tree") == now]:
        last = here[-1]
        if last.get("changed"):
            return f"the code changed while the last tester worked ({', '.join(last['changed'])}), so its result does not count"
        if last.get("verdict") != "PASS":
            word = last.get("verdict") or "nothing with a VERDICT line"
            again = ". If it means a full PASS, ask the same tester to repeat its verdict as this one word, without a new test run" if word.startswith("PASS") else ""
            return f"the last tester says {word!r}, and only the single word PASS counts{again}"
        if ref:
            with _changing(file) as data:
                data["accepted"] = {**dict(list(data["accepted"].items())[-KEPT:]), ref: last}
        return ""
    if old := data["accepted"].get(ref):
        why = _merged(folder, old, data["results"], now)
        if why is not None:
            return why
    return "the code changed after the tester's last result" if data["results"] else "no tester looked at this code"


def _merged(folder, accepted, results, now):
    """"" when the milestone's branch is in the default one just as the tester passed it, else what is different. Other work may
    have come in too. None when this is not the place after a merge."""
    branch, head, defaults = accepted.get("branch"), _git(folder, "rev-parse", "HEAD"), _default_branches(folder)
    home = next((ref for ref in defaults if _git(folder, "merge-base", head, ref) == head), "")
    if branch in defaults or not home or (branch == _branch(folder) and head == accepted.get("base")):
        return None
    if not branch or not accepted.get("base"):
        return "the tester worked without a branch, so nobody can tell whether the merge holds what it tested"
    # A fix after the first result was tested again: the later results of that branch count too.
    later = [r for r in results if r.get("branch") == branch and r.get("time", 0) >= accepted.get("time", 0) and r.get("tree") and r.get("base")]
    why, failed = "", []
    for result in reversed([accepted, *later]):
        if result.get("verdict") != "PASS" or result.get("changed"):
            failed.append(result)
            why = why or "the last tester on that branch did not pass it"
            continue
        files = _changed(folder, result["base"], result["tree"])
        # A branch of the same name that began after the merge is other work, and so is what its tester says.
        if any(files & _changed(folder, result["tree"], bad["base"]) for bad in failed):
            continue
        different = _different(folder, result, files, now, home)
        if not different:
            return ""
        why = why or different
    return why


def _different(folder, result, files, now, home):
    """How the merged code differs from what the tester passed, or "". `home` is the default branch."""
    if not files:
        return "the tester saw no change on that branch"
    branch = result["branch"]
    tip = next((ref for ref in (branch, branch.replace("refs/heads/", "refs/remotes/origin/", 1)) if _git(folder, "rev-parse", "--verify", "--quiet", ref)), "")
    for place in filter(None, (tip, now)):
        there = set(_git(folder, "ls-tree", "-r", "--name-only", "-z", place).split("\0"))
        for path in sorted(_changed(folder, result["tree"], place)):
            if path in files:
                return f"{path} was tested but is {'different in' if path in there else 'missing from'} the merge"
            # The branch may have taken in work that the default branch had before the test. What came there later, nobody tested.
            if place == tip and int(_git(folder, "log", "-1", "--first-parent", "--format=%ct", home, "--", path) or 0) >= result["time"]:
                return f"the branch went on after the test ({path})"
    return ""


# --- the hook ----------------------------------------------------------------------


def moves(command):
    """[(ref, status)] of the moves to in_review or done in a shell command."""
    if not ("move" in command or ".firstwright/tickets/" in command) or not any(status in command for status in CLOSING):
        return []
    found = []
    for argv, _ in guard_core._split_shell(command):
        words = [word for word in argv if not word.startswith("--")]
        at = next((i for i, word in enumerate(words) if TRACKER.fullmatch(os.path.basename(word)) or os.path.basename(word) == "mt"), None)
        if words and os.path.basename(words[0]) in ("sed", "perl"):  # the Markdown tracker's file, changed by hand
            closing = next((status for status in CLOSING if any(status in word for word in words[1:])), "")
            found += [(file[1], closing) for word in words if closing and any(w.startswith("-") and "i" in w for w in words) and (file := TICKET_FILE.search(word))]
        if at is not None and words[at + 1 : at + 2] == ["move"] and len(words) >= at + 4 and words[at + 3] in CLOSING:
            found.append((words[at + 2].rpartition(":")[2], words[at + 3]))
    return found


def edited(tool, given):
    """[(ref, status)] when an edit of the Markdown tracker's file closes its milestone."""
    path = str(given.get("file_path") or "")
    file = TICKET_FILE.search(path.replace(os.sep, "/"))
    if not file:
        return []
    import tracker_none

    old = new = fwlib._read_text(path)
    if tool == "Write":
        new = str(given.get("content") or "")
    for edit in given.get("edits") or [given]:
        if isinstance(edit, dict) and edit.get("old_string"):
            new = new.replace(str(edit["old_string"]), str(edit.get("new_string") or ""), -1 if edit.get("replace_all") else 1)

    def status(text):
        try:
            return next((t["status"] for t in tracker_none.parse(text, file[1], Path(path)) if t["kind"] == "milestone"), "")
        except tracker_none.TrackerError:
            return ""

    return [(file[1], status(new))] if status(new) in CLOSING and status(new) != status(old) else []


def _own_command(words):
    return f'`python3 "{Path(__file__).as_posix()}" {words}`'


def refusal(payload):
    """Why this command or edit of the main session may not run yet, or ""."""
    given, tool = payload.get("tool_input") or {}, payload.get("tool_name")
    if payload.get("agent_id"):
        return ""
    wants = moves(str(given.get("command") or "")) if tool == "Bash" else edited(tool, given) if tool in ("Edit", "Write", "MultiEdit") else []
    if not wants or not wanted() or not (script := tracker_sync.tracker_script()):
        return ""
    folder = fwlib.git_root(Path(payload.get("cwd") or fwlib.project_dir()) / "_")
    for ref, status in wants if folder else ():
        ticket = tracker_sync._show(script, ref)
        if ticket and ticket.get("kind") == "milestone" and ticket.get("status") != "done" and (why := objection(folder, ticket["ref"])):
            skip = _own_command(f"skip {ticket['ref']} --reason")
            return (
                f"the milestone {ticket['ref']} cannot move to {status} yet: {why}. Start `firstwright:{TESTER}` on the final code and change nothing until it reports."
                f" Only when the user clearly says to go on without it: {skip} with their reason, and say so in the report."
                " `require_tester = no` under [workflow] in firstwright.conf switches this off."
            )
    return ""


def hook(payload):
    if why := refusal(payload):
        fwlib.emit_decision("deny", f"firstwright: {why}")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="test_gate.py", description="Whether the tester passed the code as it is now.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    check = sub.add_parser("check")
    check.add_argument("ref", nargs="?", default="", help="the milestone; its result then also counts after the merge")
    skip = sub.add_parser("skip")
    skip.add_argument("ref")
    skip.add_argument("--reason", required=True, help="why the user goes on without a tester")
    args = parser.parse_args(argv)
    settings.load_options(session=os.environ.get("CLAUDE_CODE_SESSION_ID"))
    folder = fwlib.git_root(Path.cwd() / "_")
    if not folder:
        print("firstwright: this folder is not in a git repository, so there is nothing to compare.", file=sys.stderr)
        return 2
    script = tracker_sync.tracker_script()
    if args.ref and script and (ticket := tracker_sync._show(script, args.ref)):
        args.ref = ticket["ref"]  # a board can know a ticket by two names
    if args.cmd == "skip":
        reason = " ".join(args.reason.split())
        if not reason:
            print("firstwright: the reason is empty.", file=sys.stderr)
            return 2
        with _changing(_file(folder)) as data:
            data["skipped"][args.ref] = {"reason": reason, "time": round(time.time())}
        if script:
            tracker_sync._run_tracker(script, "note", args.ref, f"Goes on without a tester's result, as the user decided: {reason}")
        print(f"{args.ref} may go on without a tester's result. Say so in the report.")
        return 0
    if why := objection(folder, args.ref):
        print(f"not tested: {why}.")
        return 1
    print("tested: the tester passed exactly this code." if args.ref not in _load(_file(folder))["skipped"] else f"skipped: the user lets {args.ref} go on without a tester's result.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

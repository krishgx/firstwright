#!/usr/bin/env python3
"""Fail when a guard change allows a command or an edit that was refused before.

Run from anywhere in the repository:
  python3 scripts/compare_guard.py             # the working tree against origin/main
  python3 scripts/compare_guard.py --base REF  # against any commit, tag or branch

Both versions of plugins/firstwright decide every case in guard_cases.py for every role. Nothing
is executed: the guard only judges. A case that was refused and is allowed now is "loosened".
A branch that is behind the base can show the base's own new refusals as loosened: update it first.

When a loosened case is on purpose, add an entry to guard_intended.json, a list of:
  {"roles": ["test-automator"], "kind": "edit", "case": "tests/a.py", "reason": "why this is right"}
"roles" is a list or "all". "kind" is shell, edit or write. "case" is the exact text as printed.
Use "prefix" in place of "case" for every case that starts with that text.
An entry counts only in the change that adds it. Once the base has it too, it can be deleted.

Exit codes: 0 nothing loosened, or only intended cases; 1 something else is loosened, or the new
guard crashed (hosts treat a crashed hook as allowed); 2 the versions could not be compared.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import guard_cases

REPO_ROOT = Path(__file__).resolve().parent.parent
PLUGIN = Path("plugins") / "firstwright"
INTENDED_FILE = Path("scripts") / "guard_intended.json"
INTENDED = REPO_ROOT / INTENDED_FILE
KINDS = ("shell", "edit", "write")
WORKER_TIMEOUT = 300


class CompareError(Exception):
    """The two versions could not be compared."""


# --- the two versions and the project they judge ------------------------------


def extract_base(ref, folder):
    """Put the plugin as it is at a git ref into folder, without touching the repository."""
    git = ["git", "-C", str(REPO_ROOT)]
    found = subprocess.run([*git, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}"], capture_output=True, text=True, check=False)
    if found.returncode:
        raise CompareError(f"unknown git ref: {ref} (fetch it, or name another one with --base)")
    archive = subprocess.run([*git, "archive", "--format=zip", found.stdout.strip(), PLUGIN.as_posix()], capture_output=True, check=False)
    if archive.returncode:
        raise CompareError(f"cannot read {PLUGIN.as_posix()} at {ref}: {archive.stderr.decode(errors='replace').strip()}")
    with zipfile.ZipFile(io.BytesIO(archive.stdout)) as files:
        files.extractall(folder)
    intended = subprocess.run([*git, "show", f"{found.stdout.strip()}:{INTENDED_FILE.as_posix()}"], capture_output=True, check=False)
    if intended.returncode == 0:  # an older base has no such file
        (Path(folder) / INTENDED_FILE).parent.mkdir()
        (Path(folder) / INTENDED_FILE).write_bytes(intended.stdout)


def fixed_env(home):
    """The same environment on every machine, so no user setting changes a decision."""
    env = {key: os.environ[key] for key in ("PATH", "SYSTEMROOT") if key in os.environ}
    return {**env, "HOME": str(home), "GIT_CONFIG_NOSYSTEM": "1", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1"}


@contextlib.contextmanager
def temp_project():
    """A git repository in a HOME of its own, with agent worktrees in folders that it ignores."""
    with tempfile.TemporaryDirectory(prefix="fw-compare-guard-") as temp:
        # Inside HOME, because a path outside it that is in the temp folder counts as scratch.
        project = Path(temp).resolve() / "home" / "project"
        for name in guard_cases.PROJECT_FILES:
            (project / name).parent.mkdir(parents=True, exist_ok=True)
            (project / name).write_text("x\n", encoding="utf-8")
        for name, target in guard_cases.LINKS.items():
            (project / name).symlink_to(target)
        (project / ".gitignore").write_text("".join(f"{line}\n" for line in guard_cases.IGNORED), encoding="utf-8")

        def git(*args):
            command = ["git", "-C", str(project), "-c", "user.name=t", "-c", "user.email=t@example.com", *args]
            subprocess.run(command, env=fixed_env(project.parent), check=True, capture_output=True)

        git("init", "-q")
        git("add", ".")
        git("commit", "-qm", "start")
        for number, folder in enumerate(guard_cases.WORKTREES):
            git("worktree", "add", "-q", folder, "-b", f"tree-{number}")
        yield project


# --- asking one version -------------------------------------------------------


def ask(plugin, project, cases, roles):
    """{(case, role): (verdict, reason)} from the guard in plugin, asked in processes of its own."""
    count = min(os.cpu_count() or 2, 5, 1 + len(cases) // 200)  # more processes only wait for the file system
    command = [sys.executable, str(Path(__file__).resolve()), "--answer", str(Path(plugin).resolve())]

    def run(part):
        done = subprocess.run(
            command, input=json.dumps({"cases": part, "roles": roles}), capture_output=True, text=True, encoding="utf-8",
            env=fixed_env(project.parent), cwd=project, timeout=WORKER_TIMEOUT, check=False,
        )
        if done.returncode:
            raise CompareError(f"the guard in {plugin} does not start:\n{done.stderr.strip()}")
        return zip([(case, role) for case in part for role in roles], map(tuple, json.loads(done.stdout)))

    with ThreadPoolExecutor(count) as pool:
        answers = dict(pair for part in pool.map(run, [cases[i::count] for i in range(count)]) for pair in part)
    return {(case, role): answers[case, role] for case in cases for role in roles}  # in the order of the cases


def answer(plugin):
    """The process that `ask` starts: read cases from stdin, print one [verdict, reason] for each case and role."""
    sys.path.insert(0, str(Path(plugin) / "scripts"))
    import guard_core  # the version under test, only in this process

    env = {**os.environ, "CLAUDE_PLUGIN_ROOT": str(Path.home() / "plugin")}  # the same protected folder for both versions
    work, answers = json.load(sys.stdin), []
    for kind, text in work["cases"]:
        target = {"command": text} if kind == "shell" else {"paths": (text,) if text else ()}
        for role in work["roles"]:
            try:
                event = guard_core.NormalizedEvent(kind, role, True, cwd=os.getcwd(), session_id="s1", **target)
                decision = guard_core.decide(event, env=env)
                answers.append(("allowed" if decision.allowed else "refused", decision.reason))
            except (Exception, SystemExit) as error:  # noqa: BLE001  (any crash is a result to report)
                answers.append(("crashed", f"{type(error).__name__}: {error}"))
    json.dump(answers, sys.stdout)


# --- intended loosening -------------------------------------------------------


def load_intended(path):
    try:
        entries = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise CompareError(f"cannot read {path}: {error}") from error
    if not isinstance(entries, list):
        raise CompareError(f"{path} must hold a list")
    for number, entry in enumerate(entries, 1):
        if problem := _entry_problem(entry):
            raise CompareError(f"{path}, entry {number}: {problem}")
    return entries


def _entry_problem(entry):
    if not isinstance(entry, dict) or set(entry) not in ({"roles", "kind", "case", "reason"}, {"roles", "kind", "prefix", "reason"}):
        return 'it needs exactly "roles", "kind", "reason" and either "case" or "prefix"'
    if not isinstance(entry["reason"], str) or len(entry["reason"].split()) < 3:
        return '"reason" must say in a few words why this is right'
    if entry["roles"] != "all" and not (isinstance(entry["roles"], list) and entry["roles"]):
        return '"roles" must be "all" or a list of role names'
    if entry["kind"] not in KINDS:
        return f'"kind" must be one of {", ".join(KINDS)}'
    text = entry.get("case", entry.get("prefix"))
    return None if isinstance(text, str) and text.strip() else '"case" or "prefix" must not be empty'


def _covers(entry, case, role):
    kind, text = case
    return (
        entry["kind"] == kind
        and (entry["roles"] == "all" or role in entry["roles"])
        and (text == entry["case"] if "case" in entry else text.startswith(entry["prefix"]))
    )


# --- comparing and reporting --------------------------------------------------


def print_group(title, found):
    """Print {(case, role): reason}, one block for each case, with the roles that share a reason on one line."""
    if not found:
        return
    print(f"\n{title}")
    blocks = {}
    for (case, role), reason in found.items():
        blocks.setdefault(case, {}).setdefault(reason, []).append(role)
    for (kind, text), reasons in blocks.items():
        print(f"  {kind} {json.dumps(text)}")
        for reason, roles in reasons.items():
            print(f"      {', '.join(roles)}: {reason}")


def compare(base, new, intended, expired, list_refused):
    """Print the report; True when no case is loosened by mistake and the new guard never crashed.

    expired are the entries that the base has too: they were for an earlier change.
    """
    cases = list(dict.fromkeys(guard_cases.all_cases()))
    roles = list(json.loads((base / "roles.json").read_text(encoding="utf-8"))["roles"])
    with temp_project() as project:
        before, after = ask(base, project, cases, roles), ask(new, project, cases, roles)
    for role in roles or ["any role"]:
        if not any(verdict == "refused" for (_, asked), (verdict, _) in before.items() if asked == role):
            raise CompareError(f"the base refuses none of the cases for {role}, so this would test nothing")

    crashed = {key: reason for key, (verdict, reason) in after.items() if verdict == "crashed"}
    # A base that crashed counts as refused.
    loosened = {key: reason for key, (verdict, reason) in before.items() if verdict != "allowed" and after[key][0] == "allowed"}
    refused = {key: reason for key, (verdict, reason) in after.items() if verdict == "refused" and before[key][0] == "allowed"}
    on_purpose, by_mistake, used = {}, {}, []
    for (case, role), reason in loosened.items():
        entries = [entry for entry in intended if entry not in expired and _covers(entry, case, role)]
        used += entries
        if entries:
            on_purpose[case, role] = f"{entries[0]['reason']} (was: {reason})"
        else:
            by_mistake[case, role] = reason

    count_before, count_after = (sum(verdict == "refused" for verdict, _ in answers.values()) for answers in (before, after))
    print(f"Compared {len(cases)} cases for {len(roles)} roles, {len(before)} decisions. Refused before: {count_before}, now: {count_after}.")
    print(f"Newly refused: {len(refused)}" + ("" if list_refused or not refused else " (show them with --list-refused)"))
    print_group("Newly refused, with the new reason:", refused if list_refused else {})
    print_group("Loosened on purpose, as listed:", on_purpose)
    print_group("CRASHED: the new guard raises an error, which hosts treat as allowed:", crashed)
    print_group("LOOSENED: refused before, allowed now, with the old reason:", by_mistake)
    for entry in intended:
        if entry not in used:
            why = "was for an earlier change" if entry in expired else "matches nothing"
            print(f"\nThis intended entry {why} and can be deleted: {json.dumps(entry)}")
    if by_mistake or crashed:
        print(f"\nFAILED: {len(by_mistake)} loosened and {len(crashed)} crashed decisions.")
        print("Fix guard_core.py. If a loosened case is right, list it with a reason in scripts/guard_intended.json.")
        return False
    print("\nOK: " + ("only intended cases are loosened." if on_purpose else "Nothing that was refused is allowed now."))
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    old = parser.add_mutually_exclusive_group()
    old.add_argument("--base", metavar="REF", default="origin/main", help="git ref to compare with (default: origin/main)")
    old.add_argument("--base-dir", metavar="FOLDER", type=Path, help="folder that holds plugins/firstwright, instead of a git ref")
    parser.add_argument("--new-dir", metavar="FOLDER", type=Path, default=REPO_ROOT, help="folder with the new version (default: this repository)")
    parser.add_argument("--intended", metavar="FILE", type=Path, default=INTENDED, help="list of loosened cases that are on purpose")
    parser.add_argument("--list-refused", action="store_true", help="also list the newly refused cases")
    parser.add_argument("--answer", metavar="PLUGIN", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.answer:
        answer(args.answer)
        return 0
    try:
        intended = load_intended(args.intended)
        with tempfile.TemporaryDirectory(prefix="fw-guard-base-") as temp:
            if not args.base_dir:
                extract_base(args.base, temp)
            base = args.base_dir or Path(temp)
            expired = load_intended(base / INTENDED_FILE) if (base / INTENDED_FILE).exists() else []
            passed = compare(base / PLUGIN, args.new_dir / PLUGIN, intended, expired, args.list_refused)
    except (CompareError, OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"Could not compare the guards: {error}", file=sys.stderr)
        return 2
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())

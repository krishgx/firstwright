"""What the plan of a night must hold, and the text that each ticket's developer gets. `autopilot.py` uses it."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path, PureWindowsPath

import fwlib
import settings

REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
GROUPS = {"decision": "Needs a decision", "not_tonight": "Not for tonight"}
# What each part of the plan holds; "+" means at least one, "?" that it may be missing.
PLAN = {"stop_at": "time", "checks": "texts+", "packages": "texts", "tickets": "list+", "later": "list", "allowed_data": "texts?"}
TICKET = {
    "ref": "text", "title": "text", "goal": "text", "proof": "texts+", "leave_alone": "texts",
    "answers": "list", "may_change": "texts", "needs": "texts", "needs_tester": "flag?",
}
ANSWER = {"question": "text", "answer": "text"}
LATER = {"ref": "text", "title": "text", "group": "text", "reason": "text", "question": "text?"}


class Refused(Exception):
    """Holds one message for the user per argument."""


def one_line(text):
    return " ".join(str(text).split())


def fields(item, shape, where, wrong):
    """The valid fields of a part of the plan. Every mistake goes to `wrong`."""
    if not isinstance(item, dict):
        wrong.append(f"{where} must be an object")
        return {}
    wrong += [f"{where}: unknown key {key!r}" for key in item if key not in shape]
    good = {}
    for key, kind in shape.items():
        value, why = item.get(key), ""
        if key not in item:
            why = "" if kind == "time" or kind.endswith("?") else "is missing"
        elif kind == "time":
            why = "" if isinstance(value, str) and settings.TIME.fullmatch(value) else "must be a time like 07:00"
        elif kind == "flag?":
            why = "" if isinstance(value, bool) else "must be true or false"
        elif kind in ("text", "text?"):
            why = "" if isinstance(value, str) and value.strip() else "must be text"
        elif not isinstance(value, list):
            why = "must be a list of texts" if kind.startswith("texts") else "must be a list"
        elif kind.startswith("texts") and not all(isinstance(text, str) and text.strip() for text in value):
            why = "must be a list of texts"
        elif kind.endswith("+") and not value:
            why = "needs at least one"
        if why:
            wrong.append(f"{where}: {key!r} {why}")
        elif key in item:
            good[key] = value
    return good


def inside(path, root):
    """Whether a path is relative and stays in the project, also through links. Both kinds of slashes count."""
    parts = PureWindowsPath(path)
    return bool(parts.parts) and not parts.anchor and ".." not in parts.parts and fwlib._within(os.path.realpath(os.path.join(root, path)), root)


def in_order(tickets):
    """(the refs with needed tickets first and otherwise as given, [each circle of needs])"""
    needs, done, path, circles = {t["ref"]: t.get("needs", []) for t in tickets}, [], [], []

    def place(ref):
        if ref in path:
            circles.append([*path[path.index(ref):], ref])
        elif ref in needs and ref not in done:
            path.append(ref)
            for needed in needs[ref]:
                place(needed)
            path.pop()
            done.append(ref)

    for ref in needs:
        place(ref)
    return done, circles


def read_plan(file, root):
    """The checked plan with its tickets in order. Raises Refused with every mistake."""
    try:
        data = json.loads(Path(file).read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise Refused(f"cannot read the plan: {exc}") from None
    except ValueError as exc:
        raise Refused(f"the plan is not valid JSON: {exc}") from None
    wrong, seen, tickets = [], set(), []
    plan = fields(data, PLAN, "the plan", wrong)

    def entries(key, shape, name):
        for number, item in enumerate(plan.get(key, []), 1):
            ref = item.get("ref") if isinstance(item, dict) else None
            valid = isinstance(ref, str) and REF.fullmatch(ref)
            where = f"{name} {ref if valid else number}"
            good = fields(item, shape, where, wrong)
            if not valid:
                if "ref" in good:
                    wrong.append(f"{where}: 'ref' may hold only letters, digits, '.', '_' and '-', and starts with a letter or digit")
                good.pop("ref", None)
            elif ref.lower() in seen:  # some disks take M1 and m1 for the same file
                wrong.append(f"{where}: the ref {ref!r} is there twice")
            else:
                seen.add(ref.lower())
            yield good, where

    for good, where in entries("tickets", TICKET, "ticket"):
        if "ref" in good:
            tickets.append(good)
            if good["ref"].lower() == "report":
                wrong.append(f"{where}: 'ref' cannot be 'report', because report.md is the morning report")
        for number, answer in enumerate(good.get("answers", []), 1):
            fields(answer, ANSWER, f"{where}, answer {number}", wrong)
        wrong += [f"{where}: {path!r} must be a path inside the project" for path in good.get("may_change", []) if not inside(path, root)]
    for good, where in entries("later", LATER, "set-aside ticket"):
        if good.get("group", "decision") not in GROUPS:
            wrong.append(f"{where}: 'group' must be {' or '.join(GROUPS)}")
        elif good.get("group") == "decision" and "question" not in good:
            wrong.append(f"{where}: 'question' is missing. Ask what the user has to decide, as one question that they can answer without reading code")
    refs = {t["ref"]: t for t in tickets}
    wrong += [f"ticket {t['ref']} needs {need!r}, which is not a ticket of this plan" for t in tickets for need in t.get("needs", []) if need not in refs]
    order, circles = in_order(tickets)
    wrong += [f"these tickets need each other: {', '.join(circle)}" for circle in circles]
    if wrong:
        raise Refused(*wrong)
    return {**plan, "tickets": [refs[ref] for ref in order]}


def ticket_text(ticket):
    """The ticket's short plan for the developer at night."""

    def items(texts):
        return "\n".join("- " + text.strip().replace("\n", "\n  ") for text in texts) or "None."

    answers = [f"{a['question'].strip()}\nAnswer: {a['answer'].strip()}" for a in ticket["answers"]]
    parts = (
        ("Goal", ticket["goal"].strip()), ("Proof that it works", items(ticket["proof"])), ("Leave alone", items(ticket["leave_alone"])),
        ("Answers from the user", items(answers)), ("Existing tests, CI files and check settings that may change", items(ticket["may_change"])),
        ("Needs these tickets first", items(ticket["needs"])),
    )
    return f"# {ticket['ref']}: {one_line(ticket['title'])}\n" + "".join(f"\n## {name}\n\n{text}\n" for name, text in parts)

"""Fleet presets: the model and effort of each helper, from fleet.conf (user and project, the project wins).

Usage:
    fleet.py show [--json]
    fleet.py init [--scope user|project]
    fleet.py use PRESET [--scope user|project] [--json]
    fleet.py set HELPER "claude, opus, high" [--scope user|project] [--json]

The Agent hook reads the files again for every helper, so a change needs no restart. A mistake
never stops a helper: the built-in value is used instead, and the mistake is listed with its line.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import NamedTuple

import conffile
import fwlib

FILE = "fleet.conf"
MODELS = ("opus", "sonnet", "haiku", "fable", "session")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
LATER = ("codex", "antigravity")  # known, but helpers cannot run there yet
EVERY = "*"
SHOWN = 5  # problems of one file

STARTER = """# firstwright fleet: which model and effort each helper uses (Claude Code only).
# A change counts from the next helper that starts. No restart is needed.

[fleet]
# The preset to use. "default" turns presets off.
use = balanced
# "yes": the main session confirms the preset with you once before it builds.
ask = no

# Copy this block under another name to make your own preset.
# Each line is: provider, model, effort
#   provider: claude
#   model:    opus, sonnet, haiku, fable, session (the main session's model) or default
#   effort:   low, medium, high, xhigh, max or default
[balanced]
"""


class Choice(NamedTuple):
    model: str  # "" means the built-in one, also for effort
    effort: str


class Problem(NamedTuple):
    where: str
    text: str
    role: str = ""  # the role it concerns, or EVERY


class Line(NamedTuple):
    where: str  # for people
    value: str
    scope: str
    number: int


class Fleet(NamedTuple):
    preset: str  # "" when none is active
    ask: bool
    helpers: dict  # role: Choice, only for the helpers that the active preset names
    problems: list
    use: Line  # the `use` line that counts, or None
    presets: dict  # {every preset: {role: Line}}


def names():
    """{role: its short name in fleet.conf}"""
    return {key: role["helper"] for key, role in fwlib.load_roles()["roles"].items()}


def _roles():
    """{every name that a helper can have in fleet.conf: its role}"""
    short = names()
    return {**{role: role for role in short}, **{name: role for role, name in short.items()}}


def path_for(scope):
    return (fwlib.user_config_dir() if scope == "user" else fwlib.project_folder()) / FILE


def built_in(role):
    """The model and effort of the role's own agent file."""
    head = fwlib._read_text(fwlib.plugin_root() / "agents" / f"{role}.md").split("\n---", 1)[0]
    effort = re.search(r"^effort:\s*(\w+)", head, re.MULTILINE)
    return Choice(fwlib.load_roles()["roles"][role]["model"], effort.group(1) if effort else "default")


def _one_of(kind, value, allowed):
    """(value or "" for the built-in one, None or (what is wrong, what happens then))"""
    if value in ("", "default", *allowed):
        return ("" if value == "default" else value), None
    return "", (f"unknown {kind} '{value[:40]}' (use {', '.join(allowed)} or default)", f"the built-in {kind} is used")


def _choice(value):
    """(Choice, [(what is wrong, what happens then)]) for `provider, model, effort`."""
    provider, model, effort, *rest = [part.strip().lower() for part in value.split(",")] + ["", ""]
    if provider in LATER:
        return Choice("", ""), [(f"{provider} is not supported yet", "this helper runs on its built-in Claude model")]
    if provider != "claude":
        return Choice("", ""), [(f"unknown provider '{provider[:40]}' (start with claude)", "the built-in model and effort are used")]
    model, bad_model = _one_of("model", model, MODELS)
    effort, bad_effort = _one_of("effort", effort, EFFORTS)
    extra = ("too many values (use provider, model, effort)", "the rest is ignored") if any(rest) else None
    return Choice(model, effort), [wrong for wrong in (bad_model, bad_effort, extra) if wrong]


def _read_files(roles):
    """({section: {role or key: Line}} with the project over the user, the reader's problems)."""
    merged, found = {}, []
    for scope in ("user", "project"):
        path = path_for(scope)
        label = f".firstwright/{FILE}" if scope == "project" else str(path).replace(str(Path.home()), "~", 1)
        sections, problems = conffile.read(path)
        for p in problems:
            role = EVERY if not p.line or (p.section, p.key) == ("fleet", "use") else roles.get(p.key, "")
            found.append((p.section, Problem(f"{label}, line {p.line}" if p.line else label, p.text, role)))
        for section, entries in sections.items():
            target, seen = merged.setdefault(section, {}), set()
            for key, entry in sorted(entries.items(), key=lambda item: item[1].line):
                name, where = roles.get(key, key), f"{label}, line {entry.line}"
                if name in seen:
                    found.append((section, Problem(where, f"'{key}' is the same helper as an earlier line; this later one is used", name)))
                seen.add(name)
                target[name] = Line(where, entry.value, scope, entry.line)
    return merged, found


def load():
    """The fleet as the files are now. A mistake becomes a problem, never an exception."""
    short = names()
    presets, found = _read_files(_roles())
    settings = presets.pop("fleet", {})
    unusable = presets.pop("default", {})
    use_line = settings.pop("use", None)
    where, use = (use_line.where, use_line.value) if use_line else ("", "")
    preset = use.lower() if use.lower() in presets else ""
    # A line concerns its helper only in the preset that is in use.
    problems = [p if p.role == EVERY or section == preset else p._replace(role="") for section, p in found]
    if use.lower() not in ("", "default", preset):
        known = f"your presets: {', '.join(presets)}" if presets else "the file has no presets"
        problems.append(Problem(where, f"unknown preset '{use[:40]}' ({known}), so no preset is used", EVERY))
    if unusable:
        problems.append(Problem(next(iter(unusable.values())).where,"'default' means no preset, so give this preset another name"))
    where, ask, *_ = settings.pop("ask", ("", "no"))
    if ask.lower() not in ("yes", "no"):
        problems.append(Problem(where, "'ask' must be yes or no, so no is used"))
    problems += [Problem(line.where, f"unknown setting '{key[:40]}' (use or ask)") for key, line in settings.items()]

    helpers = {}
    for section, lines in presets.items():
        for role, (where, value, *_) in lines.items():
            if role not in short:
                problems.append(Problem(where, f"unknown helper '{role[:40]}' (use {', '.join(short.values())})"))
                continue
            choice, wrong = _choice(value)
            if section == preset:
                helpers[role] = choice
            elif value.split(",")[0].strip().lower() in LATER:
                continue  # not a mistake, and not in use
            problems += [Problem(where, f"{short[role]}: {text}, so {then}", role if section == preset else "") for text, then in wrong]
    return Fleet(preset, bool(preset) and ask.lower() == "yes", helpers, problems, use_line, presets)


def first_ones(lines, file):
    """The first SHOWN problems of a file, then one line with how many more there are."""
    more = len(lines) - SHOWN
    return lines if more < 1 else [*lines[:SHOWN], f"firstwright: {file}: {more:,} more problem{'s' if more > 1 else ''}."]


def messages(crew, role=None):
    """Lines about the problems for the user, file by file; with a role only what concerns that helper."""
    files = {}
    for p in crew.problems:
        if role is None or p.role in (role, EVERY):
            files.setdefault(p.where.split(", line ")[0], []).append(f"firstwright: {p.where}: {p.text}.")
    return [line for file, lines in files.items() for line in first_ones(lines, file)]


def effective(crew, role):
    """The model and effort the role runs with, when the call itself names none."""
    base = built_in(role)
    chosen = crew.helpers.get(role) or Choice("session" if fwlib.option("model") == "session" else "", "")
    return Choice(chosen.model or base.model, chosen.effort or base.effort)


def summary(roles):
    """What the main session needs to know about the active preset, or an empty text."""
    crew, short = load(), names()
    if not crew.preset:
        return ""
    runs = "; ".join(f"{short[role]} {' '.join(effective(crew, role))}" for role in roles).replace(" session ", " session-model ")
    text = f"Fleet preset `{crew.preset}` (`{FILE}`): {runs}. A hook applies it, so pass no model or effort to `Agent` unless the user asks."
    return text + (f" Confirm the preset with the user once before Build; `use` in `{FILE}` switches it." if crew.ask else "")


def starter(name, choices):
    """The text of a commented fleet.conf with one preset in use: {role: Choice}."""
    lines = [f"{short:<9} = claude, {', '.join(choices[role])}\n" for role, short in names().items()]
    return STARTER.replace("balanced", name) + "".join(lines)


def _own(path):
    """The path, unless it is the project's and a link leads out of the project: then ValueError."""
    if path == path_for("project"):
        conffile.refuse_outside(fwlib.project_dir(), path)
    return path


def _holder(preset):
    """The scope whose file has the preset, else the user's."""
    return "project" if preset in conffile.read(path_for("project"))[0] else "user"


def switch(preset, scope=None):
    """Put a preset in use ("default": none). Returns the file. Raises ValueError or OSError with a message for the user."""
    crew, preset = load(), preset.strip().lower()
    if preset != "default" and preset not in crew.presets:
        known = f"your presets: {', '.join(crew.presets)}" if crew.presets else "you have no presets yet"
        raise ValueError(f"unknown preset '{preset[:40]}' ({known}), so nothing was changed.")
    # A preset that only this project has must not be named in the user's file: other projects do not know it.
    only_here = preset != "default" and preset not in conffile.read(path_for("user"))[0]
    path = path_for(scope or ("project" if only_here else crew.use.scope if crew.use else _holder(preset)))
    if crew.use or preset != "default":  # without a `use` line no preset is active anyway
        conffile.save(_own(path), {("fleet", "use"): preset})
    return path


def assign(helper, value, scope=None):
    """Change a helper in the active preset. Returns the file. Raises ValueError or OSError with a message for the user."""
    crew, roles = load(), _roles()
    role = roles.get(helper.strip().lower())
    if not role:
        raise ValueError(f"unknown helper '{helper[:40]}' (use {', '.join(names().values())}), so nothing was changed.")
    if not crew.preset:
        raise ValueError("no preset is active, so nothing was changed. Choose a preset first.")
    choice, wrong = _choice(value)
    if wrong:
        raise ValueError(f"{'; '.join(text for text, _ in wrong)}, so nothing was changed.")
    line = crew.presets[crew.preset].get(role)
    path = path_for(scope or (line.scope if line else _holder(crew.preset)))
    # The file may use either name of the helper; when it has both, the later line counts.
    written = conffile.read(path)[0].get(crew.preset, {})
    key = max((k for k in written if roles.get(k) == role), key=lambda k: written[k].line, default=names()[role])
    conffile.save(_own(path), {(crew.preset, key): f"claude, {choice.model or 'default'}, {choice.effort or 'default'}"})
    return path


def _json(crew):
    def place(line):
        return {"value": line.value, "scope": line.scope, "line": line.number}

    short = names()
    helpers = {name: {**effective(crew, role)._asdict(), "in_preset": role in crew.helpers} for role, name in short.items()}
    presets = {preset: {short[role]: place(line) for role, line in lines.items() if role in short} for preset, lines in crew.presets.items()}
    return json.dumps({
        "ok": True, "preset": crew.preset or None, "use": place(crew.use) if crew.use else None, "ask": crew.ask,
        "helpers": helpers, "presets": presets, "problems": messages(crew),
        "files": {scope: str(path_for(scope)) for scope in ("user", "project")},
    }, indent=2)


def _show(crew, as_json):
    if as_json:
        return _json(crew)
    rows = {name: (effective(crew, role), role in crew.helpers) for role, name in names().items()}
    lines = [f"Preset: {crew.preset or 'none'}" + (" (confirmed with you before Build)" if crew.ask else "")]
    for name, (choice, inside) in rows.items():
        lines.append(f"  {name}: {choice.model}, {choice.effort}" + ("" if inside else " (not in the preset, so the `model` option counts)"))
    return "\n".join(lines + messages(crew))


def main(argv=None):
    p = argparse.ArgumentParser(prog="fleet.py", description="Show or change the fleet presets, or write a first fleet.conf.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show").add_argument("--json", action="store_true")
    sub.add_parser("init").add_argument("--scope", choices=("user", "project"), default="user")
    use, put = sub.add_parser("use"), sub.add_parser("set")
    use.add_argument("preset", help='One of your presets, or "default" for none.')
    put.add_argument("helper")
    put.add_argument("value", help='Provider, model, effort, like "claude, opus, high".')
    for command in (use, put):
        command.add_argument("--scope", choices=("user", "project"), help="Default: the file whose line counts now, else the one with the preset.")
        command.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    if args.cmd == "show":
        print(_show(load(), args.json))
        return 0
    if args.cmd in ("use", "set"):
        try:
            path = switch(args.preset, args.scope) if args.cmd == "use" else assign(args.helper, args.value, args.scope)
        except (OSError, ValueError) as exc:
            if args.json:
                print(json.dumps({"ok": False, "errors": [str(exc)]}))
            else:
                print(f"firstwright: {exc}", file=sys.stderr)
            return 1
        print(_show(load(), True) if args.json else f"Saved in {path}. It counts from the next helper that starts.")
        return 0
    path = path_for(args.scope)
    text = starter("balanced", {role: built_in(role) for role in names()})
    try:
        _own(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "x", encoding="utf-8") as handle:  # "x" never replaces a file
            handle.write(text)
    except FileExistsError:
        print(f"{path} already exists, so nothing was changed.", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"firstwright: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"{path} could not be written ({exc.strerror}).", file=sys.stderr)
        return 1
    print(f"Wrote {path}. Edit it at any time: a change counts from the next helper that starts.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

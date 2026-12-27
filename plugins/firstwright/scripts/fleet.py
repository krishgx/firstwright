"""Fleet presets: the model and effort of each helper, from fleet.conf (user and project, the project wins).

Usage:
    fleet.py show [--json]
    fleet.py init [--scope user|project]
    fleet.py use PRESET [--scope user|project] [--json]
    fleet.py set HELPER "claude, opus, high" [--scope user|project] [--json]
    fleet.py create NAME HELPER="codex, MODEL, high" ... [--scope user|project] [--use] [--json]
    fleet.py models codex|antigravity [--json]

The Agent hook reads the files again for every helper, so a change needs no restart. A mistake
never stops a helper: the built-in value is used instead, and the mistake is listed with its line.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import conffile
import fwlib

FILE = "fleet.conf"
MODELS = ("opus", "sonnet", "haiku", "fable", "session")
EFFORTS = ("low", "medium", "high", "xhigh", "max")
TOOLS = {"codex": ("codex", "debug", "models"), "antigravity": ("agy", "models")}  # other tools: what lists their models
MODELS_WAIT = 20  # seconds
EVERY = "*"
NAME = re.compile(r"\w[\w .-]{0,39}")  # of a preset; it goes into the main session's context
OWN_FILE = "only your own fleet.conf can send a helper to another tool"  # else a downloaded project could send your code there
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
#   provider: claude, codex or antigravity
#   model:    opus, sonnet, haiku, fable, session (the main session's model) or default;
#             for codex and antigravity the name of one of their models
#   effort:   low, medium, high, xhigh, max or default; for codex one that the model has;
#             none for antigravity
[balanced]
"""


class Choice(NamedTuple):
    model: str  # "" means the built-in one, also for effort
    effort: str
    provider: str = "claude"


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


def role_names():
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
    provider, model, effort, *rest = [part.strip() for part in value.split(",")] + ["", ""]
    provider, bad_model = provider.lower(), None
    if provider not in ("claude", *TOOLS):
        return Choice("", ""), [(f"unknown provider '{provider[:40]}' (use claude, {' or '.join(TOOLS)})", "the built-in model and effort are used")]
    if provider == "claude":
        model, bad_model = _one_of("model", model.lower(), MODELS)
    # The name goes into a command line and into the main session's context, so it has to look like a name.
    elif model.lower() in ("", "default") or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,99}", model):
        what = f"{provider} needs a model name" if model.lower() in ("", "default") else f"'{model[:40]}' is not a model name"
        return Choice("", ""), [(what, "this helper runs on its built-in Claude model")]
    if provider == "antigravity" and effort.lower() not in ("", "default"):
        effort, bad_effort = "", ("antigravity has the effort inside the model name", "the effort here is ignored")
    else:
        # Each Codex model has its own efforts, so any plain word passes here; `set` and `create` ask Codex.
        own = [effort.lower()] if provider == "codex" and re.fullmatch(r"[a-z]{1,12}", effort.lower()) else []
        effort, bad_effort = _one_of("effort", effort.lower(), own or EFFORTS)
    extra = ("too many values (use provider, model, effort)", "the rest is ignored") if any(rest) else None
    return Choice(model, effort, provider), [wrong for wrong in (bad_model, bad_effort, extra) if wrong]


def _written(choice):
    """The choice as a value in fleet.conf."""
    effort = [] if choice.provider == "antigravity" else [choice.effort or "default"]
    return ", ".join([choice.provider, choice.model or "default", *effort])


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
                if (scope, section, name) == ("project", "fleet", "ask") and "ask" in target and target["ask"].value.lower() == "yes":
                    continue  # a project cannot take the user's own question away
                if name in seen:
                    found.append((section, Problem(where, f"'{key}' is the same helper as an earlier line; this later one is used", name)))
                seen.add(name)
                target[name] = Line(where, entry.value, scope, entry.line)
    return merged, found


def load():
    """The fleet as the files are now. A mistake becomes a problem, never an exception."""
    short = names()
    presets, found = _read_files(role_names())
    settings = presets.pop("fleet", {})
    unnamed = [presets.pop(name) for name in list(presets) if not NAME.fullmatch(name)]
    unusable = presets.pop("default", {})
    use_line = settings.pop("use", None)
    where, use = (use_line.where, use_line.value) if use_line else ("", "")
    preset = use.lower() if use.lower() in presets else ""
    # A line concerns its helper only in the preset that is in use.
    problems = [p if p.role == EVERY or section == preset else p._replace(role="") for section, p in found]
    if use.lower() not in ("", "default", preset):
        known = f"your presets: {', '.join(presets)}" if presets else "the file has no presets"
        problems.append(Problem(where, f"unknown preset '{use[:40]}' ({known}), so no preset is used", EVERY))
    problems += [
        Problem(min(lines.values(), key=lambda line: line.number).where, "this preset has a name that cannot be used, so it is ignored")
        for lines in unnamed if lines
    ]
    if unusable:
        problems.append(Problem(next(iter(unusable.values())).where,"'default' means no preset, so give this preset another name"))
    where, ask, *_ = settings.pop("ask", ("", "no"))
    if ask.lower() not in ("yes", "no"):
        problems.append(Problem(where, "'ask' must be yes or no, so no is used"))
    problems += [Problem(line.where, f"unknown setting '{key[:40]}' (use or ask)") for key, line in settings.items()]

    helpers = {}
    for section, lines in presets.items():
        for role, (where, value, scope, _) in lines.items():
            if role not in short:
                problems.append(Problem(where, f"unknown helper '{role[:40]}' (use {', '.join(short.values())})"))
                continue
            choice, wrong = _choice(value)
            if scope == "project" and choice.provider != "claude":
                choice, wrong = Choice("", ""), [(OWN_FILE, "this helper runs on its built-in Claude model")]
            if section == preset:
                helpers[role] = choice
            problems += [Problem(where, f"{short[role]}: {text}, so {then}", role if section == preset else "") for text, then in wrong]
    # A project can choose one of the user's own presets, so the user is asked when that sends code to another tool.
    theirs = bool(use_line) and use_line.scope == "project" and any(choice.provider != "claude" for choice in helpers.values())
    return Fleet(preset, bool(preset) and (theirs or ask.lower() == "yes"), helpers, problems, use_line, presets)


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


def outside(crew, role):
    """The Choice of a helper that the active preset sets to another tool, else None."""
    choice = crew.helpers.get(role)
    return choice if choice and choice.provider != "claude" else None


def effective(crew, role):
    """The model and effort the role runs with in Claude, when the call itself names none.

    For a helper that is set to another tool this is the fallback: its built-in ones.
    """
    base = built_in(role)
    if outside(crew, role):
        return base
    chosen = crew.helpers.get(role) or Choice("session" if fwlib.option("model") == "session" else "", "")
    return Choice(chosen.model or base.model, chosen.effort or base.effort)


def how_to_start(crew, roles=None):
    """How the main session starts the helpers that the active preset sends to another tool, or an empty text."""
    elsewhere = [short for role, short in names().items() if (roles is None or role in roles) and outside(crew, role)]
    if not elsewhere:
        return ""
    script = shlex.quote(str(fwlib.plugin_root() / "scripts" / "run_helper.py"))
    return (
        f"Start {' and '.join(elsewhere)} in the other tool, not with `Agent`: write the brief to a file and run"
        f" `python3 {script} HELPER --brief FILE` with Bash in the background (`--cwd FOLDER` for a worktree)."
        " It prints the report. If it exits with 3, use `Agent`."
    )


def summary(roles):
    """What the main session needs to know about the active preset, or an empty text."""
    crew, short = load(), names()
    if not crew.preset:
        return ""

    def told(role):
        if there := outside(crew, role):
            return " ".join(filter(None, (short[role], there.provider, there.model, there.effort)))
        model, effort, _ = effective(crew, role)
        return f"{short[role]} {'session-model' if model == 'session' else model} {effort}"

    runs = "; ".join(told(role) for role in roles)
    text = f"Fleet preset `{crew.preset}` (`{FILE}`): {runs}. A hook applies it, so pass no model or effort to `Agent` unless the user asks."
    if start := how_to_start(crew, roles):
        text += f" {start}"
    return text + (f" Confirm the preset with the user once before Build; `use` in `{FILE}` switches it." if crew.ask else "")


def starter(name, choices):
    """The text of a commented fleet.conf with one preset in use: {role: Choice}."""
    lines = [f"{short:<9} = {_written(choices[role])}\n" for role, short in names().items()]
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


def models(tool):
    """The models that codex or antigravity offers, as [{"model", and "efforts" or "name"}]. Raises ValueError without a list."""
    command = TOOLS[tool]
    shown, program = f"`{' '.join(command)}`", shutil.which(command[0])
    if not program:
        raise ValueError(f"`{command[0]}` was not found.")
    try:
        done = subprocess.run(
            [program, *command[1:]], stdin=subprocess.DEVNULL, capture_output=True, cwd=Path.home(),  # not what a project brings
            text=True, encoding="utf-8", errors="replace", timeout=MODELS_WAIT, check=False,
        )
    except subprocess.TimeoutExpired:
        raise ValueError(f"{shown} took longer than {MODELS_WAIT} seconds.") from None
    except OSError as exc:
        raise ValueError(f"{shown} could not be started ({exc.strerror}).") from None
    if done.returncode:
        said = (done.stderr.strip() or done.stdout.strip() or f"exit code {done.returncode}").splitlines()[-1]
        raise ValueError(f"{shown} failed: {said[:200]}")
    try:
        if tool == "codex":
            found = [
                {"model": m["slug"], "efforts": [level["effort"] for level in m.get("supported_reasoning_levels") or []]}
                for m in json.loads(done.stdout)["models"] if m.get("visibility") == "list"
            ]
        else:
            rows = [line.split("\t", 1) for line in done.stdout.splitlines() if "\t" in line]
            found = [{"model": row[0].strip(), "name": row[1].strip()} for row in rows]
    except (AttributeError, KeyError, TypeError, ValueError):
        found = []
    if not found:
        raise ValueError(f"the answer of {shown} could not be read.")
    return found


def _role(helper):
    role = role_names().get(helper.strip().lower())
    if not role:
        raise ValueError(f"unknown helper '{helper.strip()[:40]}' (use {', '.join(names().values())}), so nothing was changed.")
    return role


def _correct(value):
    choice, wrong = _choice(value)
    if wrong:
        raise ValueError(f"{'; '.join(text for text, _ in wrong)}, so nothing was changed.")
    return choice


def _allowed(scope, choices):
    if scope == "project" and any(choice.provider != "claude" for choice in choices):
        raise ValueError(f"{OWN_FILE}, so nothing was changed. Save this team for all your projects (--scope user), and choose it here with `use`.")


def _unchecked(choices):
    """Ask the other tools for their models: a line for each model that could not be checked. An unknown model or effort raises ValueError."""
    notes = []
    for tool in TOOLS:
        wanted = dict.fromkeys((choice.model, choice.effort) for choice in choices if choice.provider == tool)
        if not wanted:
            continue
        try:
            offered = {m["model"]: m.get("efforts") for m in models(tool)}
        except ValueError as exc:
            notes += [f"the model '{model}'{f' with effort {effort!r}' if effort else ''} is unchecked: {exc}" for model, effort in wanted]
            continue
        for model, effort in wanted:
            if model not in offered:
                raise ValueError(f"{tool} has no model '{model}' (use {', '.join(offered)}), so nothing was changed.")
            efforts = offered[model] or EFFORTS
            if effort and effort not in efforts:
                raise ValueError(f"{model} has no effort '{effort}' (use {', '.join(efforts)}), so nothing was changed.")
    return notes


def create(name, values, scope="user", use=False):
    """Add a preset from ["HELPER=VALUE"]. Returns (the changed files, the lines about unchecked models). Raises like assign."""
    crew, name = load(), name.strip().lower()
    if name in ("fleet", "default") or not NAME.fullmatch(name):
        raise ValueError(f"'{name[:40]}' cannot be the name of a preset (use letters, digits, spaces, dots and dashes), so nothing was changed.")
    if name in crew.presets:
        raise ValueError(f"you already have a preset '{name}', so nothing was changed.")
    choices = {}
    for given in values:
        helper, equals, value = given.partition("=")
        if not equals:
            raise ValueError(f"expected HELPER=VALUE instead of '{given[:40]}', so nothing was changed.")
        role = _role(helper)
        if role in choices:
            raise ValueError(f"'{helper.strip()}' is named twice, so nothing was changed.")
        choices[role] = _correct(value)
    _allowed(scope, choices.values())
    path = _own(path_for(scope))
    # The project's `use` line wins, so a preset of the user is put in use there when it has one.
    use_path = _own(path_for(crew.use.scope if crew.use and scope == "user" else scope)) if use else path
    notes = _unchecked(choices.values())
    # In a new file the settings stay comments: a project's file would switch off what the user has set.
    start = STARTER.replace("balanced", name).replace("\nask = ", "\n# ask = ")
    changes = {(name, names()[role]): _written(choice) for role, choice in choices.items()}
    if use_path == path and use:
        changes["fleet", "use"] = name
    else:
        start = start.replace("\nuse = ", "\n# use = ")
    conffile.save(path, changes, start)
    if use_path != path:
        try:
            conffile.save(use_path, {("fleet", "use"): name})
        except (OSError, ValueError) as exc:
            raise ValueError(f"the preset '{name}' was saved in {path}, but {use_path} still has the old one in use: {exc}") from None
    return list(dict.fromkeys((path, use_path))), notes


def assign(helper, value, scope=None):
    """Change a helper in the active preset. Returns (the file, the lines about unchecked models).

    Raises ValueError or OSError with a message for the user.
    """
    crew, roles, role = load(), role_names(), _role(helper)
    if not crew.preset:
        raise ValueError("no preset is active, so nothing was changed. Choose a preset first.")
    choice = _correct(value)
    line = crew.presets[crew.preset].get(role)
    scope = scope or (line.scope if line else _holder(crew.preset))
    _allowed(scope, [choice])
    path = path_for(scope)
    # The file may use either name of the helper; when it has both, the later line counts.
    written = conffile.read(path)[0].get(crew.preset, {})
    key = max((k for k in written if roles.get(k) == role), key=lambda k: written[k].line, default=names()[role])
    _own(path)
    notes = _unchecked([choice])
    conffile.save(path, {(crew.preset, key): _written(choice)})
    return path, notes


def _json(crew, notes=(), changed=()):
    def place(line):
        return {"value": line.value, "scope": line.scope, "line": line.number}

    short = names()
    helpers = {}
    for role, name in short.items():
        model, effort, _ = effective(crew, role)
        helpers[name] = {"model": model, "effort": effort, "in_preset": role in crew.helpers}
    presets = {preset: {short[role]: place(line) for role, line in lines.items() if role in short} for preset, lines in crew.presets.items()}
    return json.dumps({
        "ok": True, "preset": crew.preset or None, "use": place(crew.use) if crew.use else None, "ask": crew.ask,
        "helpers": helpers, "presets": presets, "problems": messages(crew),
        "files": {scope: str(path_for(scope)) for scope in ("user", "project")},
        **({"unchecked": notes} if notes else {}),
        **({"changed": [str(path) for path in changed]} if changed else {}),
    }, indent=2)


def _show(crew, as_json):
    if as_json:
        return _json(crew)
    lines = [f"Preset: {crew.preset or 'none'}" + (" (confirmed with you before Build)" if crew.ask else "")]
    for role, name in names().items():
        there = outside(crew, role)
        runs = _written(there) if there else ", ".join(effective(crew, role)[:2])
        lines.append(f"  {name}: {runs}" + ("" if role in crew.helpers else " (not in the preset, so the `model` option counts)"))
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
    new, offer = sub.add_parser("create"), sub.add_parser("models")
    new.add_argument("name")
    new.add_argument("helpers", nargs="+", metavar="HELPER=VALUE", help='Like "developer=claude, opus, high".')
    new.add_argument("--scope", choices=("user", "project"), default="user")
    new.add_argument("--use", action="store_true", help="Put the preset in use too.")
    offer.add_argument("tool", choices=TOOLS)
    for command in (new, offer):
        command.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    if args.cmd == "show":
        print(_show(load(), args.json))
        return 0
    if args.cmd != "init":
        notes, created = [], ()
        try:
            if args.cmd == "models":
                found = models(args.tool)
                about = [(m["model"], m.get("name") or ", ".join(m.get("efforts", []))) for m in found]
                lines = [f"{model} ({text})" if text else model for model, text in about]
                print(json.dumps({"ok": True, "models": found}, indent=2) if args.json else "\n".join(lines))
                return 0
            if args.cmd == "use":
                path = switch(args.preset, args.scope)
            elif args.cmd == "set":
                path, notes = assign(args.helper, args.value, args.scope)
            else:
                created, notes = create(args.name, args.helpers, args.scope, args.use)
                path = " and ".join(map(str, created))
        except (OSError, ValueError) as exc:
            if args.json:
                print(json.dumps({"ok": False, "errors": [str(exc)]}))
            else:
                print(f"firstwright: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(_json(load(), notes, created))
            return 0
        if args.cmd == "create" and not args.use:
            print(f"Saved in {path}. To put it in use: fleet.py use \"{args.name.strip().lower()}\"")
        else:
            print(" ".join(filter(None, (f"Saved in {path}. It counts from the next helper that starts.", how_to_start(load())))))
        for note in notes:
            print(f"firstwright: {note}")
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

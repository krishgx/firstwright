"""firstwright.conf: every setting in one text file (user and project, the project wins line by line).

Usage:
    settings.py show [--json] [--data-dir DIR]
    settings.py init [--scope user|project] [--data-dir DIR]
    settings.py set SECTION.KEY VALUE [--scope user|project] [--json] [--data-dir DIR]

Most settings had an older place: a plugin option, config.json or skills.json. Those keep working, and
the conf file wins over them. Strongest first: project conf, project JSON, user conf, user JSON, plugin
option, default. `fwlib.option`, `fwlib.load_config` and `slotlib.load_choices` ask this module.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import NamedTuple

import conffile
import fleet
import fwlib
import slotlib
import testing

FILE = "firstwright.conf"
OPTION = "option"
TIME = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]")  # always fullmatch
COPIED = ("mintask_project", "github_repo")  # `init` leaves the old value, because an older add-on still reads it

USER_HEAD = f"""# firstwright settings for all your projects (Claude Code only).
# A project can have its own .firstwright/{FILE}, which wins line by line.
# An empty value means: not set. A change counts from the next session.
"""
PROJECT_HEAD = f"""# firstwright settings for this project. They win over your own ~/.config/firstwright/{FILE}.
"""


class Setting(NamedTuple):
    section: str
    key: str
    kind: str  # switch, choice, text, number (a percentage), count (or auto), time or skill
    choices: tuple  # for a switch: its words for on and off
    default: str  # as it is written in the file
    old: tuple  # the older place: (OPTION, name), or a JSON file and the keys in it; () without one
    note: str


class Used(NamedTuple):
    setting: Setting
    value: object
    place: str
    line: int  # 0 outside a conf file


@fwlib.cache
def table():
    """Every setting, in the order of the file."""
    on_off, yes_no, config = ("on", "off"), ("yes", "no"), fwlib.CONFIG_FILE
    options = fwlib.load_roles()["options"]

    def option(section, key, note):
        spec = options[key]
        if spec["type"] == "boolean":
            return Setting(section, key, "switch", on_off, on_off[not spec["default"]], (OPTION, key), note)
        return Setting(section, key, "choice", tuple(spec["choices"]), spec["default"], (OPTION, key), note)

    rows = [
        option("team", "designer", "The UI designer helper: on or off."),
        option("team", "security_reviewer", "The security reviewer helper: on or off."),
        option("safety", "guard", "enforce blocks what a helper may not do, warn only reports it. A project cannot change this."),
        option("tickets", "tracker", "none (a Markdown file), mintask or github (each needs its firstwright add-on)."),
        Setting("tickets", "mintask_project", "text", (), "", (config, "mintask", "project"), "The mintask project key, like FW."),
        Setting("tickets", "github_repo", "text", (), "", (config, "github", "repo"), "The GitHub repository, as owner/name."),
        Setting("worktrees", "create", "choice", ("ask", "auto"), "ask", (config, "worktrees"), "Worktrees for parallel work: ask first, or auto."),
        Setting("worktrees", "keep_main_clean", "switch", yes_no, "no", (config, "keep_main_clean"), "Always work in a worktree, never in the main checkout: yes or no."),
        Setting("worktrees", "setup_command", "text", (), "", (config, "worktree_setup"), "One command to run in each new worktree, like: npm ci"),
        Setting("workflow", "max_fix_rounds", "choice", tuple("12345"), "2", (), "How many times findings are fixed and checked again before the rest is reported to you: 1 to 5."),
        Setting("workflow", "offer_retro", "switch", yes_no, "yes", (), "Offer a retro after a milestone that you approved: yes or no."),
        Setting("workflow", "require_tester", "switch", yes_no, "yes", (), "A milestone moves to review or done only after the tester passed exactly this code: yes or no."),
        Setting("testing", "max_test_processes", "count", (), testing.AUTO, (), "The most test processes that one test run may use: 1 to 99, or auto, which fits the CPU and memory."),
        Setting("testing", "max_browser_processes", "count", (), testing.AUTO, (), "The same for browser tests, which need more memory: 1 to 99, or auto."),
        Setting("testing", "unit_framework", "choice", (testing.AUTO, "vitest", "jest", "pytest"), testing.AUTO, (), "For a project without unit tests: vitest, jest, pytest, or auto (the helper suggests one)."),
        Setting("testing", "browser_framework", "choice", (testing.AUTO, "playwright", "cypress", "webdriverio", "selenium"), testing.AUTO, (), "For a project without browser tests: playwright, cypress, webdriverio, selenium, or auto."),
        Setting("autopilot", "stop_at", "time", (), "07:00", (), "When a night run stops, unless you choose another time that evening: 00:00 to 23:59."),
        Setting("autopilot", "open_report", "switch", yes_no, "yes", (), "Open the morning page in your browser when a night is over: yes or no."),
        Setting("reminders", "context", "switch", on_off, "on", (), "Suggest /compact or /clear when the main session fills up: on or off."),
        Setting("reminders", "suggest_compact_at", "number", (), "60", (), "The first reminder comes when this percentage of the context is used: 1 to 99."),
        Setting("reminders", "suggest_clear_at", "number", (), "75", (), "From this percentage on it suggests /clear: 1 to 99, above suggest_compact_at."),
    ]
    for role, spec in fwlib.load_roles()["roles"].items():
        for slot in spec.get("slots", []):
            default = ", ".join([slot["default"], *slot.get("extras", [])])
            note = f"The {spec['helper']}'s {slot['name']} skill, then any extra skills, with commas. Not set: {default}"
            rows.append(Setting("skills", slot["name"].replace("-", "_"), "skill", (), default, (slotlib.SKILLS_FILE, role, slot["name"]), note))
    return rows


def find(*old):
    """The setting that was kept in this older place."""
    return next(setting for setting in table() if setting.old == old)


def folder(scope):
    return fwlib.user_config_dir() if scope == "user" else fwlib.project_folder()


def path_for(scope):
    return folder(scope) / FILE


def _label(scope, name=FILE):
    return f".firstwright/{name}" if scope == "project" else str(folder(scope) / name).replace(str(Path.home()), "~", 1)


# --- values ----------------------------------------------------------------------


def _parse(setting, text):
    """(value, what is wrong with it or "")"""
    if setting.kind == "switch":
        word = text.lower()
        if word in fwlib._TRUE | fwlib._FALSE:
            return word in fwlib._TRUE, ""
    elif setting.kind == "choice":
        if text.lower() in setting.choices:
            return text.lower(), ""
    elif setting.kind == "skill":
        names = [name.strip() for name in text.split(",")]
        if all(names) and not re.search(r"\s", "".join(names)):
            return {"skill": names[0], "extras": names[1:]}, ""
        return None, f"'{setting.key}' must be skill names with commas between them"
    elif setting.kind == "number":
        if re.fullmatch(r"[1-9][0-9]?", text):
            return int(text), ""
        return None, f"'{setting.key}' cannot be '{text[:40]}' (use a whole number from 1 to 99)"
    elif setting.kind == "count":
        if text.lower() == testing.AUTO:
            return testing.AUTO, ""
        if re.fullmatch(r"[1-9][0-9]?", text):
            return int(text), ""
        return None, f"'{setting.key}' cannot be '{text[:40]}' (use auto or a whole number from 1 to 99)"
    elif setting.kind == "time":
        if TIME.fullmatch(text):
            return text, ""
        return None, f"'{setting.key}' cannot be '{text[:40]}' (use a time from 00:00 to 23:59, like 07:00)"
    else:
        return text, ""
    return None, f"'{setting.key}' cannot be '{text[:40]}' (use {' or '.join(setting.choices)})"


def text_of(setting, value):
    """A value as it is written in the file."""
    if setting.kind == "switch":
        return setting.choices[not value]
    return ", ".join([value["skill"], *value["extras"]]) if setting.kind == "skill" else str(value)


def _old(setting, scope):
    """The valid value in the setting's older place, or None."""
    if not setting.old:
        return None
    place, *keys = setting.old
    if place == OPTION:
        raw = os.environ.get(f"{fwlib.OPTION_ENV_PREFIX}{keys[0].upper()}") if scope == "user" else None
        try:
            return None if raw is None else fwlib._parse_option(raw, fwlib.load_roles()["options"][keys[0]])
        except ValueError:
            return None
    value = fwlib._read_json(folder(scope) / place)
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    if setting.kind == "switch":
        return value if isinstance(value, bool) else None
    if setting.kind == "skill":
        skill = value.get("skill") if isinstance(value, dict) else None
        if not isinstance(skill, str) or not skill.strip():
            return None
        return {"skill": skill.strip(), "extras": slotlib.extras_for(slotlib.load_choices(), *keys, scope)[0]}
    if not isinstance(value, str) or not value.strip() or (setting.choices and value not in setting.choices):
        return None
    return value.strip()


# --- reading ---------------------------------------------------------------------


def read(scope):
    """({Setting: (value, line)}, [one sentence per problem]) of one firstwright.conf. Never raises."""
    sections, broken = conffile.read(path_for(scope))
    found, wrong = {}, [(p.line, p.text) for p in broken]
    known = {}
    for setting in table():
        known.setdefault(setting.section, {})[setting.key] = setting
    for section, entries in sections.items():
        if section not in known:
            wrong += [(entry.line, f"unknown section [{section[:40]}] (use {', '.join(known)}), so it is ignored") for entry in list(entries.values())[:1]]
            continue
        for key, (text, line) in entries.items():
            setting = known[section].get(key)
            if not setting:
                wrong.append((line, f"unknown setting '{key[:40]}' in [{section}] (use {', '.join(known[section])}), so it is ignored"))
            elif text and scope == "project" and key == "guard":
                wrong.append((line, f"'guard' counts only in your own {_label('user')}, so this line is ignored"))
            elif text:
                value, why = _parse(setting, text)
                if why:
                    wrong.append((line, f"{why}, so this line is ignored"))
                else:
                    found[setting] = (value, line)
    return found, [f"firstwright: {_label(scope)}{f', line {line}' if line else ''}: {text}." for line, text in sorted(wrong)]


def problems():
    """Lines about the mistakes in both files for the user, file by file."""
    (project, in_project), (user, in_user) = read("project"), read("user")
    if used := _crossed(_merged({"project": project, "user": user}, "reminders")):
        (in_project if used.place == _label("project") else in_user).append(
            f"firstwright: {used.place}, line {used.line}: 'suggest_clear_at' must be above 'suggest_compact_at', so the default of both is used."
        )
    return fleet.first_ones(in_user, _label("user")) + fleet.first_ones(in_project, _label("project"))


def option(name):
    """The value that a conf file gives a plugin option, or None."""
    if any(setting.old == (OPTION, name) for setting in table()):
        for scope in ("user",) if name == "guard" else ("project", "user"):
            for setting, (value, _) in read(scope)[0].items():
                if setting.old == (OPTION, name):
                    return value
    return None


def overlay(scope, name):
    """The conf values that were kept in the JSON file `name`, in the shape of that file."""
    data = {}
    for setting, (value, _) in read(scope)[0].items():
        if setting.old[:1] == (name,):
            _, *folders, last = setting.old
            target = data
            for key in folders:
                target = target.setdefault(key, {})
            target[last] = value
    return data


def _conf():
    """{scope: its valid conf values}, the strongest first."""
    return {scope: read(scope)[0] for scope in ("project", "user")}


def _default(setting):
    return Used(setting, _parse(setting, setting.default)[0], "default", 0)


def _merged(conf, section=""):
    """[Used] for every setting (of the section), before the two percentages are compared."""
    rows = []
    for setting in table():
        if section and setting.section != section:
            continue
        used = _default(setting)
        for scope, found in conf.items():
            if setting in found:
                used = Used(setting, found[setting][0], _label(scope), found[setting][1])
                break
            if (value := _old(setting, scope)) is not None:
                used = Used(setting, value, "plugin option" if setting.old[0] == OPTION else _label(scope, setting.old[0]), 0)
                break
        rows.append(used)
    return rows


def _crossed(rows):
    """The value to report when the /clear percentage is not above the /compact one, else None."""
    compact, clear = (row for row in rows if row.setting.kind == "number")
    return (clear if clear.line else compact) if clear.value <= compact.value else None


def effective(section=""):
    """[Used] for every setting (of the section): its value, and the place that it comes from."""
    rows = _merged(_conf(), section)
    if section in ("", "reminders") and _crossed(rows):
        return [_default(row.setting) if row.setting.kind == "number" else row for row in rows]
    return rows


def test_settings():
    """{key: value} of [testing]."""
    return {row.setting.key: row.value for row in effective("testing")}


def lines():
    """One line per setting, for people. `auto` also shows the number that it means here."""
    rows = effective()
    values = {row.setting.key: row.value for row in rows}
    limits = testing.limits(values["max_test_processes"], values["max_browser_processes"])
    meant = dict(zip(("max_test_processes", "max_browser_processes"), limits))
    done = []
    for s, value, place, line in rows:
        text = text_of(s, value)
        if s.key in meant and value == testing.AUTO:
            text += f", which is {meant[s.key]} here: {testing.computer()}"
        done.append(f"  {s.key}: {text} ({place}{f', line {line}' if line else ''})" if text else f"  {s.key}: (not set)")
    return done


# --- saved plugin options --------------------------------------------------------


def _slug(text):
    return re.sub(r"[^A-Za-z0-9_-]", "-", text)


def default_data_dir(root=None, config_dir=None):
    """Best-effort plugin data folder when CLAUDE_PLUGIN_DATA is unset."""
    root = Path(root) if root else fwlib.plugin_root()
    cfg = Path(config_dir) if config_dir else slotlib.claude_config_dir()
    base = cfg / "plugins" / "data"
    try:
        rel = root.resolve().relative_to((cfg / "plugins" / "cache").resolve()).parts
        if rel:
            return base / f"firstwright-{_slug(rel[0])}"
    except ValueError:
        pass
    installed = fwlib._read_json(cfg / "plugins" / "installed_plugins.json").get("plugins") or {}
    for key, entries in installed.items():
        for e in entries if key.startswith("firstwright@") and isinstance(entries, list) else ():
            if isinstance(e, dict) and e.get("installPath") and Path(e["installPath"]).resolve() == root.resolve():
                return base / f"firstwright-{_slug(key.split('@', 1)[1])}"
    inline = base / "firstwright-inline"
    return inline if inline.is_dir() else None


def load_options(data_dir=None, session=None):
    """Export the plugin options a hook last recorded: skill commands do not get them from Claude Code.

    Returns the hook records. Without any, nobody knows which options are saved.
    """
    if data_dir and "$" not in data_dir:
        os.environ["CLAUDE_PLUGIN_DATA"] = data_dir
    elif (not os.environ.get("CLAUDE_PLUGIN_DATA") or "$" in os.environ["CLAUDE_PLUGIN_DATA"]) and (found := default_data_dir()):
        os.environ["CLAUDE_PLUGIN_DATA"] = str(found)
    beats = fwlib.read_heartbeats()
    chosen = [r for r in beats.values() if session and r.get("session_id") == session] or list(beats.values())
    latest = max(chosen, key=lambda r: float(r.get("time") or 0), default={})
    for key, value in (latest.get("options") or {}).items():
        os.environ.setdefault(f"{fwlib.OPTION_ENV_PREFIX}{key.upper()}", str(value))
    return beats


# --- saving and moving -----------------------------------------------------------


def _remove(data, keys):
    """Take one value out of nested dicts, and the dicts that it leaves empty."""
    first, *rest = keys
    if rest and isinstance(data.get(first), dict):
        _remove(data[first], rest)
        if not data[first]:
            del data[first]
    elif not rest:
        data.pop(first, None)


def _back_up(path):
    copy = base = path.with_name(f"{path.name}.bak-{time.strftime('%Y-%m-%d')}")
    number = 1
    while copy.exists():  # never replace an earlier backup
        number += 1
        copy = base.with_name(f"{base.name}-{number}")
    shutil.copy2(path, copy)
    return copy


def _take_out(scope, settings, back_up=False):
    """Remove settings from the scope's JSON files; a file left empty goes, unless it is a link. One line per changed file."""
    done = []
    for name in (fwlib.CONFIG_FILE, slotlib.SKILLS_FILE):
        path = folder(scope) / name
        with conffile.locked(path):
            data = fwlib._read_json(path)
            before = json.dumps(data)
            for setting in settings:
                if setting.old[:1] == (name,):
                    _remove(data, setting.old[1:])
            if json.dumps(data) == before:
                continue
            copy = f" The file as it was: {_back_up(path)}." if back_up else ""
            stays = data or path.is_symlink()
            if stays:
                conffile.write_atomic(path, (json.dumps(data, indent=2) + "\n").encode("utf-8"))
            else:
                path.unlink()
        done.append(f"Took what was moved out of {path}{'' if stays else ', and removed the file because nothing was left'}.{copy}")
    return done


def _refuse_links_out(scope):
    """Raise ValueError when a link leads one of the project's settings files out of the project."""
    if scope == "project":
        conffile.refuse_outside(fwlib.project_dir(), *(folder(scope) / name for name in (FILE, fwlib.CONFIG_FILE, slotlib.SKILLS_FILE)))


def save(scope, setting, text):
    """Save one setting in the scope's conf file ("" unsets it) and drop the scope's older copy. True when anything changed.

    Raises ValueError or OSError with a message for the user.
    """
    _refuse_links_out(scope)
    changed = conffile.save(path_for(scope), {(setting.section, setting.key): text}, PROJECT_HEAD if scope == "project" and text else "")
    return bool(_take_out(scope, [setting])) or changed


def change(name, text, scope=None):
    """Save the setting `section.key` ("" unsets it), by default in the scope that its value comes from now. Returns the file.

    Raises ValueError or OSError with a message for the user.
    """
    names = {f"{s.section}.{s.key}": s for s in table()}
    setting, text = names.get(name.strip().lower()), text.strip()
    if not setting:
        raise ValueError(f"unknown setting '{name[:40]}' (use {', '.join(names)}), so nothing was changed.")
    if setting.key == "guard" and scope == "project":
        raise ValueError(f"'guard' counts only in your own {_label('user')}, not in a project, so nothing was changed.")
    value, why = _parse(setting, text) if text else (None, "")
    if why:
        raise ValueError(f"{why}, so nothing was changed.")
    conf = _conf()
    if not scope:
        scope = "project" if setting in conf["project"] or _old(setting, "project") is not None else "user"
    conf[scope].pop(setting, None)
    if text:
        conf[scope][setting] = (value, 0)
    if setting.kind == "number" and _crossed(_merged(conf)):
        raise ValueError("'suggest_clear_at' must be above 'suggest_compact_at', so nothing was changed.")
    save(scope, setting, text_of(setting, value) if text else "")
    return path_for(scope)


def to_move(scope):
    """({Setting: text}, {Setting: why}): what only an older place holds, and what has to stay there."""
    written, skills = conffile.read(path_for(scope))[0], slotlib.load_choices()
    found, stuck = {}, {}
    for setting in table():
        entry = written.get(setting.section, {}).get(setting.key)
        if entry and entry.value:
            continue
        if (value := _old(setting, scope)) is None:
            if setting.kind == "skill" and isinstance(slotlib._entry(skills, scope, *setting.old[1:]).get("extras"), list):
                stuck[setting] = "it has extra skills there but no skill"
            continue
        if scope == "project" and setting.kind == "skill" and value["extras"] and slotlib.extras_for(skills, *setting.old[1:])[1] == "user":
            stuck[setting] = "your own extra skills come with it, and they do not belong in the project's file"
            continue
        text = text_of(setting, value)
        if conffile.fits(text) and _parse(setting, text)[0] == value:
            found[setting] = text
        else:
            stuck[setting] = f"{FILE} cannot hold its value"
    return found, stuck


def _needs_preset():
    return fwlib.option("model") == "session" and not fleet.path_for("user").exists()


def in_old_places():
    """Whether `init` has something to move."""
    return bool(to_move("user")[0] or to_move("project")[0] or _needs_preset())


def _starter(options_known):
    """The full user file with the defaults. What has a default elsewhere stays empty, so that one goes on counting."""
    text, section = USER_HEAD, ""
    for setting in table():
        if setting.section != section:
            section = setting.section
            text += f"\n[{section}]\n"
        known = setting.kind != "skill" and (options_known or setting.old[:1] != (OPTION,))
        text += f"# {setting.note}\n{setting.key} = {setting.default if known else ''}".rstrip() + "\n"
    return text


def init(scope, options_known=True):
    """Write or complete the scope's conf file from the older places. Returns what was done, line by line."""
    _refuse_links_out(scope)
    path, new = path_for(scope), not path_for(scope).exists()
    found, stuck = to_move(scope)
    start = _starter(options_known) if scope == "user" else PROJECT_HEAD if found else ""
    done = []
    if conffile.save(path, {(s.section, s.key): text for s, text in found.items()}, start):
        moved = f" Carried over: {', '.join(s.key for s in found)}." if found else ""
        done.append(f"{'Wrote' if new else 'Updated'} {path}.{moved}")
    done += _take_out(scope, [s for s in found if s.key not in COPIED], back_up=True)
    if scope == "user" and _needs_preset():
        text = fleet.starter("session", {role: fleet.Choice("session", "default") for role in fleet.names()})
        conffile.write_atomic(fleet.path_for("user"), text.encode("utf-8"))
        done.append(f"Wrote {fleet.path_for('user')} with the preset 'session', because the plugin option `model` is session.")
    done = done or [f"Nothing to change: {path} {'is not needed' if new else 'has every setting that is set'}."]
    done += [f"'{s.key}' stays in {folder(scope) / s.old[0]}, because {why}." for s, why in stuck.items()]
    for name in (fwlib.CONFIG_FILE, slotlib.SKILLS_FILE):
        old = folder(scope) / name
        if not fwlib._read_json(old) and fwlib._read_text(old) not in ("", "{}"):
            done.append(f"{old} is not a valid JSON file, so nothing was taken from it.")
    if scope == "user" and not options_known:
        done.append("The plugin options could not be read here, so they were not carried over. They keep counting. Start a new session and run this again.")
    return done


def _show(as_json):
    if not as_json:
        return "\n".join([*lines(), *problems()])
    rows = [
        {
            "section": s.section, "key": s.key, "kind": s.kind, "choices": s.choices, "note": s.note,
            "value": value, "source": place, "line": line or None,
        }
        for s, value, place, line in effective()
    ]
    files = {scope: str(path_for(scope)) for scope in ("user", "project")}
    return json.dumps({"ok": True, "settings": rows, "problems": problems(), "files": files}, indent=2)


def main(argv=None):
    p = argparse.ArgumentParser(prog="settings.py", description=f"Show or change the firstwright settings, or write {FILE} from the older places.")
    sub = p.add_subparsers(dest="cmd", required=True)
    show = sub.add_parser("show")
    move = sub.add_parser("init")
    move.add_argument("--scope", choices=("user", "project"), default="user")
    put = sub.add_parser("set")
    put.add_argument("name", metavar="SECTION.KEY")
    put.add_argument("value", help="An empty value unsets the setting.")
    put.add_argument("--scope", choices=("user", "project"), help="Default: where the value comes from now, else user.")
    for command in (show, put):
        command.add_argument("--json", action="store_true")
    for command in (show, move, put):
        command.add_argument("--data-dir", help="Plugin data folder (CLAUDE_PLUGIN_DATA), which knows the plugin options.")
    args = p.parse_args(argv)
    beats = load_options(args.data_dir, os.environ.get("CLAUDE_CODE_SESSION_ID"))
    if args.cmd == "show":
        print(_show(args.json))
        return 0
    try:
        if args.cmd == "set":
            path = change(args.name, args.value, args.scope)
            print(_show(True) if args.json else f"Saved {args.name} in {path}.")
            return 0
        known = bool(beats) or any(name.startswith(fwlib.OPTION_ENV_PREFIX) for name in os.environ)
        print("\n".join(init(args.scope, known)))
    except (OSError, ValueError) as exc:
        if args.cmd == "set" and args.json:
            print(json.dumps({"ok": False, "errors": [str(exc)]}))
        else:
            print(f"firstwright: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

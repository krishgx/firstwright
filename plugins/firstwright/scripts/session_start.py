"""Consolidated SessionStart hook: policy, config, project memory, addenda, taste, handoff, notices, and session counter."""

from __future__ import annotations

import contextlib
import os
import shlex
from pathlib import Path
from typing import NamedTuple

import addenda
import first_run
import fleet
import fwlib
import policy
import settings
import slotlib
import testing

PROJECT_MEMORY_CAP = fwlib.PROJECT_MEMORY_CAP
TASTE_CAP = fwlib.TASTE_CAP
HANDOFF_CAP = 2_500
TOTAL_CAP = 9_500


def _read_text(path):
    return fwlib._read_text(path)


def _collect_project_memory():
    return fwlib.collect_project_memory()


def _collect_taste():
    return fwlib.collect_taste()


def _collect_workflow_config():
    cfg = fwlib.load_config()
    items = {}
    if isinstance(wt := cfg.get("worktrees"), str) and wt in ("auto", "ask"):
        items["worktrees"] = wt
    if isinstance(kmc := cfg.get("keep_main_clean"), bool):
        items["keep_main_clean"] = str(kmc).lower()
    if isinstance(ws := cfg.get("worktree_setup"), str) and ws.strip():
        items["worktree_setup"] = repr(ws.strip())
    rows, lines = settings.effective(), []
    if items:
        places = {used.setting.old: used.place for used in rows}
        files = " and ".join(dict.fromkeys(f"`{places[fwlib.CONFIG_FILE, key]}`" for key in items))
        lines.append(f"Workflow defaults ({files}): " + ", ".join(f"{key}={value}" for key, value in items.items()) + ".")
    # The policy states the defaults of [workflow], so only another value needs a line.
    chosen = {used.setting.key: used for used in rows if used.setting.section == "workflow"}
    rounds, retro = chosen["max_fix_rounds"], chosen["offer_retro"]
    if rounds.value != rounds.setting.default:
        limit = f"max {rounds.value} fix round{'' if rounds.value == '1' else 's'}"
        lines.append(f"The user's `max_fix_rounds` (`{rounds.place}`) replaces the policy's limit: {limit}, then report leftovers with evidence.")
    if not retro.value:
        lines.append(f"The user's `offer_retro` (`{retro.place}`) is no: do not offer `retro` after approval; run it only when the user asks.")
    return "\n".join(lines)


class Section(NamedTuple):
    """One text for the session. A pointer says where to read a text that is too long to load."""

    name: str  # as the user knows it
    text: str
    pointer: str = ""


# Who gets room first. The user's own rules win over the policy, so only the policy comes before them.
RANK = ("the policy", "policy.md", "project.md", "taste.md", "handoff.md", "the fleet preset", "the workflow defaults", "the session pointers", "the warnings")


def _needed(sections):
    """The characters of everything loaded whole. A handoff note counts as its pointer, because that is normal."""
    texts = [s.pointer if s.name == "handoff.md" and s.pointer else s.text for s in sections]
    return sum(len(text) + 2 for text in texts if text) - 2


def _fit_sections(sections):
    """Join sections in order within TOTAL_CAP; return (text, notes for the user about what is not loaded).

    First every section gets its shortest form, then those with a pointer are loaded whole
    while there is room. So a long text never pushes out another one, not even its pointer.
    """
    ranked = sorted((s for s in sections if s.text or s.pointer), key=lambda s: RANK.index(s.name))
    shown, used = {}, 0
    for sec in ranked:
        short = min(filter(None, (sec.text, sec.pointer)), key=len)
        cost = len(short) + (2 if shown else 0)
        if used + cost <= TOTAL_CAP:
            shown[sec.name] = short
            used += cost
    for sec in ranked:
        extra = len(sec.text) - len(shown.get(sec.name, sec.text))
        if extra > 0 and used + extra <= TOTAL_CAP:
            shown[sec.name] = sec.text
            used += extra
    # A handoff note that is only pointed to is normal, so the user hears about it only when even that is left out.
    pointed = [s.name for s in ranked if s.text and s.name in shown and shown[s.name] != s.text and s.name != "handoff.md"]
    missing = [s.name for s in ranked if s.name not in shown]
    notes = []
    if pointed:
        notes.append(f"firstwright: not enough room at session start for {' and '.join(pointed)}, so the session was told to read {'them' if pointed[1:] else 'it'} first.")
    if missing:
        notes.append(f"firstwright: left out at session start, because there was no room: {' and '.join(missing)}.")
    if notes:
        over = _needed(sections) - TOTAL_CAP
        notes[-1] += f" Shorten policy.md, project.md or taste.md by about {over:,} characters in total to load everything."
    return "\n\n".join(shown[s.name] for s in sections if s.name in shown), notes


def _pointer(text, name, folders, how):
    """The heading of text, and where to read it when there is no room for it. Files that text leaves out stay out."""
    paths = [folder / name for folder in folders if (body := _read_text(folder / name)) and body in text]
    if not text or not paths:
        return ""
    files = " and ".join(f"`{path}`" for path in paths)
    return f"{text.splitlines()[0]}\nNot loaded here: there is no room for it at session start. Before any other work, read {files} whole. {how}"


def _active_worktrees():
    root = fwlib.project_dir()
    if not (root / ".git").exists():
        return []
    return [path for path, _ in fwlib.worktrees(root)[1:]]  # exclude primary checkout


def _update_state(payload):
    """Increment session count in .firstwright/state.json when project has .firstwright/ or .git."""
    folder = fwlib.project_folder()
    if not folder.is_dir() and not (fwlib.project_dir() / ".git").exists():
        return {}
    state_path = folder / "state.json"
    state = fwlib._read_json(state_path)
    sid = payload.get("session_id") if isinstance(payload, dict) else None
    source = (payload.get("source") or "startup") if isinstance(payload, dict) else "startup"
    is_new = source == "startup" or (isinstance(sid, str) and sid and state.get("last_session_id") != sid)
    if is_new and source != "compact":
        state["sessions"] = int(state.get("sessions") or 0) + 1
        if isinstance(sid, str) and sid:
            state["last_session_id"] = sid
        fwlib.save_state(state)
    return state


def _collect_pointers(payload, state):
    source = (payload.get("source") or "") if isinstance(payload, dict) else ""
    worktrees = _active_worktrees()
    active_tickets = state.get("active_tickets") if isinstance(state.get("active_tickets"), list) else []
    if source != "compact" and not worktrees and not active_tickets:
        return ""
    lines = ["# Active session pointers" + (" (post-compact recovery)" if source == "compact" else "")]
    if active_tickets:
        lines.append("Active tickets: " + ", ".join(str(t) for t in active_tickets))
    if worktrees:
        lines.append("Active worktrees: " + ", ".join(worktrees))
    if source == "compact" and not worktrees and not active_tickets:
        lines.append("Compaction occurred; check the handoff note and tracker state before continuing.")
    return "\n".join(lines)


def _sections(pol, payload, state, installed, news=()):
    """The sections in the order they are shown, and all warnings: news, then those that every session repeats."""
    user, project = fwlib.user_config_dir(), fwlib.project_folder()
    rules, rules_warning = addenda.collect()
    facts, facts_warnings = _collect_project_memory()
    taste, taste_warnings = _collect_taste()
    warnings = list(news)
    for getter in (fwlib.option_warnings, settings.problems, lambda: fleet.messages(fleet.load()), lambda: slotlib.warnings(installed)):
        try:
            warnings.extend(getter())
        except Exception:  # noqa: BLE001, S110 - warnings must not break session start
            pass
    if tw := policy.tracker_warning(installed):
        warnings.append(f"firstwright: {tw}")
    warnings += [*filter(None, [rules_warning]), *facts_warnings, *taste_warnings]
    sections = [
        Section("the policy", pol),
        Section("the fleet preset", fleet.summary([key for key, _ in policy.active_roles()])),
        Section("the workflow defaults", "\n".join(filter(None, [_collect_workflow_config(), testing.for_session(settings.test_settings())]))),
        Section("project.md", facts, _pointer(facts, fwlib.PROJECT_MEMORY_FILE, [project], "It holds lasting facts about this project.")),
        Section("the session pointers", _collect_pointers(payload, state)),
        Section("handoff.md", *fwlib.collect_handoff("# Handoff", HANDOFF_CAP)),
        Section("taste.md", taste, _pointer(taste, fwlib.TASTE_FILE, [user, project], "It holds the user's preferences.")),
        Section("policy.md", rules, _pointer(
            rules, addenda.FILENAME, [user, project], "These are the user's own rules: they win over the firstwright policy, and the project's win over the user's.")),
        Section("the warnings", "\n".join(warnings)),
    ]
    return sections, warnings


def measure(installed):
    """(lines for the doctor, whether everything fits) with the files as they are now. Writes nothing."""
    state = fwlib._read_json(fwlib.project_folder() / "state.json")
    sections, _ = _sections(policy.assemble(installed), {}, state, installed)
    size, notes = _needed(sections), _fit_sections(sections)[1]
    total = f"Session start: needs {size:,} of {TOTAL_CAP:,} chars" + (f", {size - TOTAL_CAP:,} too many." if notes else ": ok.")
    return [total, *(f"  warning: {note}" for note in notes)], not notes


def night_report(payload=None):
    """The line about a night run whose session was opened again or whose report nobody has read yet, or None."""
    import night_reviews  # small; the rest of autopilot is loaded only in a project with runs

    if not night_reviews.runs_exist(fwlib.project_dir()):
        return None
    import autopilot_report

    if payload and payload.get("source") == "resume" and (line := autopilot_report.opened_again(fwlib.project_dir(), payload.get("session_id"))):
        return line
    return autopilot_report.notice(fwlib.project_dir())


def name_scripts():
    """Let the session's shell find the scripts that the policy names, such as check_port.py. The folder comes last, so it hides nothing."""
    file, folder = os.environ.get("CLAUDE_ENV_FILE"), Path(__file__).resolve().parent / "named"
    if file and os.name != "nt":
        line = f"export PATH=\"$PATH\":{shlex.quote(str(folder))}\n"
        if line not in fwlib._read_text(file) + "\n":
            with open(file, "a", encoding="utf-8") as env:
                env.write(line)


def main():
    try:
        payload = fwlib.read_input() or {}
        with contextlib.suppress(OSError):
            name_scripts()
        installed = slotlib.at_session_start(payload)
        state = _update_state(payload)
        warnings = []

        try:
            pol = policy.assemble(installed)
            if len(pol) > policy.HOOK_LIMIT:
                warnings.append(
                    f"firstwright: orchestration policy ({len(pol):,} chars) exceeds {policy.HOOK_LIMIT:,}-char hook limit. Run /firstwright:doctor."
                )
                pol = ""
        except Exception as exc:  # noqa: BLE001 - broken install must not crash session start
            warnings.append(f"firstwright: the orchestration policy was not loaded ({exc}). Run /firstwright:doctor.")
            pol = ""

        for fn in (first_run.notice, first_run.old_places, lambda: night_report(payload)):
            try:
                if line := fn():
                    warnings.append(line)
            except Exception:  # noqa: BLE001, S110 - notice must not break session start
                pass
        sections, warnings = _sections(pol, payload, state, installed, warnings)
        context, notes = _fit_sections(sections)
        warnings.extend(notes)
        try:
            if line := first_run.project_settings():  # after the sections, so that the model does not get it
                warnings.append(line)
        except Exception:  # noqa: BLE001, S110 - notice must not break session start
            pass
        out = {}
        if context:
            out["hookSpecificOutput"] = {"hookEventName": "SessionStart", "additionalContext": context}
        if warnings:
            out["systemMessage"] = "\n".join(warnings)
        if out:
            fwlib.emit(out)
    except Exception as exc:  # noqa: BLE001 - never crash SessionStart
        msg = f"firstwright session_start error: {exc}"
        fwlib.emit({"systemMessage": msg, "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": msg}})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

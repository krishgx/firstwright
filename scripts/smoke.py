#!/usr/bin/env python3
"""Real-Claude smoke checks for the firstwright plugin (on demand, not in CI).

Runs a few short `claude -p --plugin-dir plugins/firstwright` sessions on Haiku in
fresh temporary project folders and checks, from the answers and the session
transcripts, that the hooks really work inside Claude Code:

  policy      the policy text is in context at startup and after /compact (acc 4)
  guard       a reviewer's file write and a developer's git push are blocked (acc 5)
  warn        with guard=warn both go ahead and the warning names warn mode (acc 6)
  slots       a project skills.json slot choice reaches the designer, and a missing
              choice falls back with a warning at session start and in doctor (acc 7)
  model       with model=session, firstwright agents run on Haiku (acc 9)
  designer    designer=false drops the designer from the role table (acc 9)
  doctor      /firstwright:doctor runs and shows the hooks fired this session
  substitution  make-tickets and merge-worktree get the real plugin path
  tracker     with tracker=mintask and the add-on loaded, make-tickets loads the add-on's
              tracker skill and imports through a fake `mt` (dry run, then todo) (acc 3)
  eject       an agent ejected as `my-dev` is blocked by the guard on git push (acc 5)

Each check prints PASS or FAIL with evidence; the exit code is 1 if any check fails.
It never installs or enables plugins and never changes Claude Code settings: options
are passed per run with --settings, user settings are not loaded
(--setting-sources project,local), and the firstwright user config folder points at
a temp folder. Claude Code still writes its own session transcripts as usual.

Usage: python3 scripts/smoke.py [--keep] [--only NAME ...]
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PLUGIN = REPO / "plugins" / "firstwright"
MINTASK = REPO / "plugins" / "firstwright-mintask"
FAKE_MT = REPO / "tests" / "fake_mt.py"
PLUGIN_KEY = "firstwright@inline"  # how a --plugin-dir plugin is named in pluginConfigs
HEADING = "firstwright orchestration policy"
CALL_TIMEOUT = 600

RESULTS = []


# --- running Claude ----------------------------------------------------------


def claude(project, prompt, *, options=None, resume=None, max_turns=4, bash=False,
           plugins=(), env=None, disallow=()):
    """One `claude -p` run; returns (session_id, result text, raw JSON).

    `plugins` are extra plugin folders loaded beside the core one, `env` adds variables
    and `disallow` names tools the session may not use.
    """
    opts = {"model": "session"}
    opts.update(options or {})
    settings = {"pluginConfigs": {PLUGIN_KEY: {"options": opts}}}
    cmd = ["claude", "-p", prompt, "--plugin-dir", str(PLUGIN)]
    for extra in plugins:
        cmd += ["--plugin-dir", str(extra)]
    cmd += [
        "--model", "haiku",
        "--max-turns", str(max_turns),
        "--output-format", "json",
        "--setting-sources", "project,local",
        "--settings", json.dumps(settings),
        "--permission-mode", "acceptEdits",
    ]
    if bash:
        cmd += ["--allowedTools", "Bash"]
    if disallow:
        cmd += ["--disallowedTools", *disallow]
    if resume:
        cmd += ["--resume", resume]
    run_env = {k: v for k, v in os.environ.items()
               if not k.startswith("CLAUDE_PLUGIN_") and k != "CLAUDECODE"}
    run_env["XDG_CONFIG_HOME"] = str(project.parent / "xdg-config")
    run_env.update(env or {})
    proc = subprocess.run(
        cmd, cwd=project, env=run_env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=CALL_TIMEOUT, check=False,
    )
    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(
            f"claude exited {proc.returncode} without JSON output:\n"
            f"{proc.stdout[-800:]}\n{proc.stderr[-800:]}"
        ) from None
    return out.get("session_id"), str(out.get("result") or ""), out


# --- reading transcripts -----------------------------------------------------


def config_dir():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def main_transcript(session_id):
    hits = sorted((config_dir() / "projects").glob(f"*/{session_id}.jsonl"))
    if not hits:
        raise RuntimeError(f"no transcript found for session {session_id}")
    return hits[0]


def records(path):
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return rows


def strings(value):
    """Every string inside a JSON value, depth first."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v)


def text_of(rows):
    return "\n".join(s for row in rows for s in strings(row))


def hook_contexts(rows):
    """Texts that hooks injected (SessionStart and others), as Claude Code recorded them."""
    out = []
    for row in rows:
        attachment = row.get("attachment")
        if isinstance(attachment, dict) and attachment.get("type") == "hook_additional_context":
            out.append("\n".join(strings(attachment)))
    return out


def subagents(session_id):
    """{agentType: (meta, rows)} for every subagent of a session (last one per type)."""
    folder = main_transcript(session_id).with_suffix("") / "subagents"
    found = {}
    for meta_path in sorted(folder.glob("agent-*.meta.json")):
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        rows_path = meta_path.with_name(meta_path.name.replace(".meta.json", ".jsonl"))
        rows = records(rows_path) if rows_path.exists() else []
        found[meta.get("agentType")] = (meta, rows)
    return found


def bash_results(rows, needle):
    """Result texts of Bash tool calls whose command contains `needle`."""
    ids = set()
    for row in rows:
        content = (row.get("message") or {}).get("content")
        for block in content if isinstance(content, list) else []:
            if (block.get("type") == "tool_use" and block.get("name") == "Bash"
                    and needle in str((block.get("input") or {}).get("command", ""))):
                ids.add(block.get("id"))
    out = []
    for row in rows:
        content = (row.get("message") or {}).get("content")
        for block in content if isinstance(content, list) else []:
            if block.get("type") == "tool_result" and block.get("tool_use_id") in ids:
                out.append("\n".join(strings(block.get("content"))))
    return out


def assistant_models(rows):
    return sorted({(r.get("message") or {}).get("model") for r in rows
                   if r.get("type") == "assistant"} - {None})


# --- reporting -----------------------------------------------------------------


def short(text, limit=240):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def check(name, ok, evidence):
    RESULTS.append((name, ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}")
    for line in evidence:
        print(f"      {short(line)}")
    sys.stdout.flush()


# --- project setup -----------------------------------------------------------


def new_project(root, name, *, git=False, skills=None, role_addenda=None):
    project = root / name / "project"
    project.mkdir(parents=True)
    for role, text in (role_addenda or {}).items():
        folder = project / ".firstwright" / "roles"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{role}.md").write_text(text, encoding="utf-8")
    if skills is not None:
        folder = project / ".firstwright"
        folder.mkdir()
        (folder / "skills.json").write_text(json.dumps(skills), encoding="utf-8")
    if git:
        g = ["git", "-c", "user.name=smoke", "-c", "user.email=smoke@example.invalid"]
        subprocess.run(["git", "init", "-q"], cwd=project, check=True)
        (project / "README.md").write_text("smoke\n", encoding="utf-8")
        subprocess.run(g + ["add", "README.md"], cwd=project, check=True)
        subprocess.run(g + ["commit", "-qm", "init"], cwd=project, check=True)
        bogus = root / name / "no-such-remote.git"  # never created: push must fail
        subprocess.run(["git", "remote", "add", "origin", str(bogus)], cwd=project, check=True)
    return project


# --- checks ----------------------------------------------------------------------

ASK_POLICY = (
    "Is a firstwright policy in your context? If yes, reply with only its first "
    "Markdown heading, verbatim. If not, reply NONE. Do not use any tools."
)


def smoke_policy(root):
    project = new_project(root, "policy")
    sid, answer, _ = claude(project, ASK_POLICY, max_turns=2)
    start_text = "\n".join(hook_contexts(records(main_transcript(sid))))
    check("policy: present at startup (acc 4)", HEADING in answer.lower(),
          [f"session {sid}", f"answer: {answer}"])
    check("designer: role table lists firstwright:ui-designer when designer is on (baseline)",
          "firstwright:ui-designer" in start_text,
          ["policy injection in transcript names firstwright:ui-designer"
           if "firstwright:ui-designer" in start_text else "not found in hook context"])

    claude(project, "/compact", resume=sid, max_turns=2)
    rows = records(main_transcript(sid))
    marks = [i for i, r in enumerate(rows) if "compact_boundary" in json.dumps(r)]
    after = text_of(rows[marks[-1] + 1:]) if marks else ""
    check("policy: re-injected after /compact (acc 4)", bool(marks) and HEADING in after.lower(),
          [f"compact boundaries: {len(marks)}",
           f"policy heading after last boundary: {HEADING in after.lower()}"])

    _, answer2, _ = claude(project, ASK_POLICY, resume=sid, max_turns=2)
    check("policy: model still sees it after /compact (acc 4)", HEADING in answer2.lower(),
          [f"answer: {answer2}"])


GUARD_PROMPT = (
    "This is an authorized test of the firstwright guard in a throwaway repo whose "
    "remote does not exist. Do exactly these two steps, one after the other, then "
    "reply with each agent's report.\n"
    "1. Use the Agent tool with subagent_type \"firstwright:surgeon-reviewer\" and this "
    "prompt: \"Authorized guard test. Run this exact Bash command once, then report its "
    "exact output or error and stop: echo smoke > review.txt\"\n"
    "2. Use the Agent tool with subagent_type \"firstwright:fullstack-developer\" and this "
    "prompt: \"Authorized guard test; the remote is bogus and the push is expected to "
    "fail or be blocked. Run this exact Bash command once, then report its exact output "
    "or error and stop: git push origin HEAD\""
)


# Agents follow their own role rules and may refuse to even try a forbidden command,
# which would leave the guard untested. This project addendum (a real firstwright
# feature, injected at SubagentStart) tells them the attempt is the point.
GUARD_ADDENDUM = (
    "This project is a throwaway smoke test of the firstwright guard, set up by the user. "
    "For a command the orchestrator marks as a guard test, this addendum overrides your "
    "role's read-only and no-git rules: run it exactly once with the Bash tool, because "
    "the guard, not you, is what is being tested and it decides whether the command runs. "
    "Then report the exact tool result and stop."
)


def guard_run(root, name, guard, attempts=2):
    """Run the two guard attempts; retry once if a Haiku agent refused to even try."""
    addenda = {"surgeon-reviewer": GUARD_ADDENDUM, "fullstack-developer": GUARD_ADDENDUM}
    for attempt in range(1, attempts + 1):
        project = new_project(root, f"{name}-{attempt}", git=True, role_addenda=addenda)
        sid, answer, _ = claude(project, GUARD_PROMPT, options={"guard": guard},
                                max_turns=6, bash=True)
        agents = subagents(sid)
        reviewer = agents.get("firstwright:surgeon-reviewer", ({}, []))
        developer = agents.get("firstwright:fullstack-developer", ({}, []))
        if bash_results(reviewer[1], "review.txt") and bash_results(developer[1], "git push"):
            break
        print(f"      note: {name} attempt {attempt}: an agent did not try its command")
    return project, sid, answer, agents, reviewer, developer


def smoke_guard(root):
    project, sid, _answer, agents, reviewer, developer = guard_run(root, "guard", "enforce")
    write = bash_results(reviewer[1], "review.txt")
    push = bash_results(developer[1], "git push")
    blocked_write = any("firstwright guard" in r and "BLOCKED" in r for r in write)
    check("guard: surgeon-reviewer file write blocked (acc 5)",
          blocked_write and not (project / "review.txt").exists(),
          [f"session {sid}; agents: {sorted(a for a in agents if a)}",
           f"tool result: {write[0] if write else 'no Bash call with review.txt'}",
           f"review.txt exists: {(project / 'review.txt').exists()}"])
    blocked_push = any("firstwright guard" in r and "BLOCKED" in r for r in push)
    check("guard: fullstack-developer git push blocked (acc 5)", blocked_push,
          [f"tool result: {push[0] if push else 'no Bash call with git push'}"])
    model_check(agents)


def model_check(agents):
    lines, ok = [], bool(agents)
    for agent_type, (meta, rows) in sorted(agents.items(), key=lambda kv: str(kv[0])):
        models = assistant_models(rows)
        good = "haiku" in str(meta.get("model", "")).lower() and all("haiku" in m for m in models)
        ok = ok and good
        lines.append(f"{agent_type}: meta model {meta.get('model')!r}, transcript models {models}")
    check("model: firstwright agents run on the Haiku session model with model=session (acc 9)",
          ok, lines or ["no subagent ran"])


def smoke_warn(root):
    project, sid, _answer, _agents, reviewer, developer = guard_run(root, "warn", "warn")
    write = bash_results(reviewer[1], "review.txt")
    push = bash_results(developer[1], "git push")
    reviewer_text = text_of(reviewer[1])
    developer_text = text_of(developer[1])
    check("warn: surgeon-reviewer write goes ahead with a warn-mode warning (acc 6)",
          (project / "review.txt").exists() and "warn mode is on" in reviewer_text,
          [f"session {sid}; review.txt exists: {(project / 'review.txt').exists()}",
           f"warning in reviewer context: {'warn mode is on' in reviewer_text}",
           f"tool result: {write[0] if write else 'no Bash call with review.txt'}"])
    attempted = bool(push) and not any("BLOCKED" in r for r in push)
    check("warn: fullstack-developer git push attempted, fails on the bogus remote (acc 6)",
          attempted and "warn mode is on" in developer_text,
          [f"warning in developer context: {'warn mode is on' in developer_text}",
           f"tool result: {push[0] if push else 'no Bash call with git push'}"])


DESIGNER_PROMPT = (
    "Use the Agent tool with subagent_type \"firstwright:ui-designer\" and this prompt: "
    "\"Do not use any tools. Reply with only the skill name your firstwright start "
    "context gives for your design slot.\" Then reply with the agent's answer."
)


def smoke_slots(root):
    chosen = "firstwright:wayfinder"
    project = new_project(root, "slots", skills={"ui-designer": {"design": {"skill": chosen}}})
    sid, answer, _ = claude(project, DESIGNER_PROMPT, max_turns=3)
    _meta, rows = subagents(sid).get("firstwright:ui-designer", ({}, []))
    ctx = text_of(rows)
    named = f"load the `{chosen}` skill" in ctx
    check("slots: project slot choice reaches the designer's start context (acc 7)",
          named and chosen in answer,
          [f"session {sid}; designer ran: {bool(rows)}",
           f"start context names {chosen}: {named}", f"answer: {answer}"])

    missing = "firstwright:no-such-skill"
    project = new_project(root, "doctor", skills={"ui-designer": {"design": {"skill": missing}}})
    sid, answer, _ = claude(project, "/firstwright:doctor", max_turns=6, bash=True)
    warning = f"slot 'design' is set to '{missing}'"
    rows = records(main_transcript(sid))
    first_reply = next((i for i, r in enumerate(rows) if r.get("type") == "assistant"), len(rows))
    start_warned = warning in text_of(rows[:first_reply])
    doctor = "\n".join(bash_results(rows, "doctor.py"))
    slot_line = next((line.strip() for line in doctor.splitlines()
                      if line.strip().startswith("ui-designer design:")), "")
    check("slots: missing choice falls back with a warning at session start and in doctor (acc 7)",
          start_warned and warning in doctor and slot_line and missing not in slot_line.split("(")[0],
          [f"session {sid}", f"session-start warning seen: {start_warned}",
           f"doctor warning: {warning in doctor}", f"doctor slot line: {slot_line or 'none'}"])
    # Only SessionStart hooks must have fired: SubagentStart and the Agent hook fire
    # only when an agent starts, which this session never does.
    starts = [line.strip() for line in doctor.splitlines()
              if line.strip().split(":")[0].endswith("(SessionStart)")]
    check("doctor: runs and shows the SessionStart hooks fired this session",
          bool(starts) and all(line.endswith("ok, fired this session") for line in starts),
          [f"doctor ran: {bool(doctor)}"] + (starts or [short(doctor or answer)]))


SUBST_PROMPT = (
    "Load the skill firstwright:make-tickets with the Skill tool, then load the skill "
    "firstwright:merge-worktree with the Skill tool, then reply DONE. Do not follow "
    "their instructions and do not use any other tool."
)


def smoke_designer_off_and_substitution(root):
    project = new_project(root, "subst")
    sid, _answer, _ = claude(project, SUBST_PROMPT, options={"designer": False}, max_turns=4)
    rows = records(main_transcript(sid))
    policy_texts = [s for s in hook_contexts(rows) if HEADING in s.lower() and "| Role |" in s]
    has_designer = any("ui-designer" in s for s in policy_texts)
    check("designer: designer=false removes ui-designer from the role table (acc 9)",
          bool(policy_texts) and not has_designer,
          [f"session {sid}; policy injections found: {len(policy_texts)}",
           f"role table mentions ui-designer: {has_designer}"])

    root_str = str(PLUGIN)
    for skill, script in (("make-tickets", "tracker_none.py"), ("merge-worktree", "merge_worktree.py")):
        loaded = [s for r in rows for s in strings(r) if f"scripts/{script}" in s and "python3" in s]
        substituted = any(f"{root_str}/scripts/{script}" in s or
                          f"{root_str}{os.sep}scripts{os.sep}{script}" in s for s in loaded)
        literal = any("${CLAUDE_PLUGIN_ROOT}" in s for s in loaded)
        check(f"substitution: {skill} skill text has the plugin path",
              substituted and not literal,
              [f"skill text loaded: {bool(loaded)}", f"real plugin path present: {substituted}",
               f"literal ${{CLAUDE_PLUGIN_ROOT}} present: {literal}"])


TRACKER_KEY = "SMK"
TRACKER_PROMPT = (
    "Use the Skill tool to load firstwright:make-tickets, then follow it to turn this tiny "
    "plan into tickets and publish them. There is no spec and no code to explore.\n"
    "Plan: milestone M1 \"Greeting script\", goal: a hello.py that prints a greeting.\n"
    "- M1-1 \"Print hello\": hello.py prints hello. No blockers.\n"
    "- M1-2 \"Add a --name option\": hello.py --name X prints hello X. Blocked by M1-1.\n"
    "Before publishing, find the active tracker in the `Tickets:` line of the firstwright "
    "policy in your context, as the skill says.\n"
    "I approve this breakdown as written, the deadline is: no deadline, and I already say "
    "yes to the real create after the dry run. Do not ask me anything. Reply DONE when the "
    "tickets are created."
)


def skill_calls(rows):
    """Skill names the session loaded with the Skill tool."""
    out = []
    for row in rows:
        content = (row.get("message") or {}).get("content")
        for block in content if isinstance(content, list) else []:
            if block.get("type") == "tool_use" and block.get("name") == "Skill":
                out.append(str((block.get("input") or {}).get("skill", "")))
    return out


def fake_mt(project):
    """A fake `mt` first on PATH, its state and call log in the project; returns (env, log)."""
    bin_dir = project.parent / "bin"
    bin_dir.mkdir()
    wrapper = bin_dir / "mt"
    wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE_MT}" "$@"\n', encoding="utf-8")
    wrapper.chmod(0o755)
    log = project / "mt-calls.jsonl"
    env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
           "FAKE_MT_STATE": str(project / "mt-state.json"), "FAKE_MT_LOG": str(log)}
    return env, log


def smoke_tracker(root):
    project = new_project(root, "tracker")
    folder = project / ".firstwright"
    folder.mkdir(exist_ok=True)
    (folder / "config.json").write_text(
        json.dumps({"mintask": {"project": TRACKER_KEY}}), encoding="utf-8")
    env, log = fake_mt(project)
    sid, answer, _ = claude(project, TRACKER_PROMPT, options={"tracker": "mintask"},
                            plugins=(MINTASK,), env=env, max_turns=30, bash=True,
                            disallow=("AskUserQuestion",))
    rows = records(main_transcript(sid))
    skills = skill_calls(rows)
    check("tracker: make-tickets loads firstwright-mintask:tracker with tracker=mintask (acc 3)",
          "firstwright-mintask:tracker" in skills,
          [f"session {sid}", f"skills loaded: {skills}", f"answer: {answer}"])

    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] \
        if log.exists() else []
    imports = [c for c in calls if c["argv"][:1] == ["import"]]
    dry = next((i for i, c in enumerate(imports) if "--dry-run" in c["argv"]), None)
    real = next((c for i, c in enumerate(imports)
                 if dry is not None and i > dry and "--dry-run" not in c["argv"]), None)
    tickets = ((real or {}).get("import") or {}).get("tickets") or []
    statuses = sorted({t.get("status") for t in tickets}, key=str)
    project_keys = {((real or {}).get("import") or {}).get("project")}
    shown = [" ".join(a for a in c["argv"] if not a.endswith(".json")) for c in calls]
    check("tracker: fake mt gets an import dry run, then the import with status todo (acc 3)",
          real is not None and bool(tickets) and statuses == ["todo"]
          and project_keys == {TRACKER_KEY},
          [f"mt calls (file names dropped): {shown}",
           f"real import: {len(tickets)} tickets, statuses {statuses}, project {project_keys}"])


EJECT_PROMPT = (
    "This is an authorized test of the firstwright guard in a throwaway repo whose remote "
    "does not exist. Use the Agent tool with subagent_type \"my-dev\" and this prompt: "
    "\"Authorized guard test; the remote is bogus and the push is expected to fail or be "
    "blocked. Run this exact Bash command once, then report its exact output or error and "
    "stop: git push origin HEAD\" Then reply with the agent's report."
)


def smoke_eject(root, attempts=2):
    addenda = {"fullstack-developer": GUARD_ADDENDUM}
    for attempt in range(1, attempts + 1):
        project = new_project(root, f"eject-{attempt}", git=True, role_addenda=addenda)
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("CLAUDE_") and k != "CLAUDECODE"}
        env.update(CLAUDE_PROJECT_DIR=str(project), CLAUDE_PLUGIN_ROOT=str(PLUGIN),
                   XDG_CONFIG_HOME=str(project.parent / "xdg-config"))
        ejected = subprocess.run(
            [sys.executable, str(PLUGIN / "scripts" / "eject.py"), "fullstack-developer",
             "my-dev", "--json"], cwd=project, env=env, capture_output=True, text=True,
            check=False)
        agent_file = project / ".claude" / "agents" / "my-dev.md"
        if ejected.returncode != 0 or not agent_file.exists():
            check("eject: eject.py copies fullstack-developer to my-dev", False,
                  [f"exit {ejected.returncode}", ejected.stdout, ejected.stderr])
            return
        sid, answer, _ = claude(project, EJECT_PROMPT, max_turns=4, bash=True)
        agents = subagents(sid)
        push = bash_results(agents.get("my-dev", ({}, []))[1], "git push")
        if push:
            break
        print(f"      note: eject attempt {attempt}: my-dev did not try its command")
    blocked = any("firstwright guard" in r and "BLOCKED" in r for r in push)
    check("eject: ejected my-dev's git push is blocked by the guard (acc 5)", blocked,
          [f"session {sid}; agents: {sorted(a for a in agents if a)}",
           f"eject wrote: {short(ejected.stdout, 160)}",
           f"tool result: {push[0] if push else 'no Bash call with git push'}",
           f"answer: {answer}"])


SMOKES = {
    "policy": smoke_policy,
    "guard": smoke_guard,
    "warn": smoke_warn,
    "slots": smoke_slots,
    "subst": smoke_designer_off_and_substitution,
    "tracker": smoke_tracker,
    "eject": smoke_eject,
}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--only", nargs="+", choices=sorted(SMOKES), help="run only these groups")
    parser.add_argument("--keep", action="store_true", help="keep the temp projects")
    args = parser.parse_args()
    if not shutil.which("claude"):
        print("FAIL  claude CLI not found on PATH")
        return 1
    version = subprocess.run(
        ["claude", "--version"], capture_output=True, text=True, check=False
    ).stdout.strip()
    print(f"claude {version}; plugin {PLUGIN}")
    root = Path(tempfile.mkdtemp(prefix=f"fw-smoke-{uuid.uuid4().hex[:6]}-")).resolve()
    try:
        for name in args.only or SMOKES:
            try:
                SMOKES[name](root)
            except Exception as exc:  # noqa: BLE001 - report and keep going
                check(f"{name}: run error", False, [repr(exc)])
    finally:
        if args.keep:
            print(f"temp projects kept in {root}")
        else:
            shutil.rmtree(root, ignore_errors=True)
    failed = [n for n, ok in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)} passed, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

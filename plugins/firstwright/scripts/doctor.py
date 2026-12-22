"""Read-only diagnostics for firstwright (5 core checks, <= 200 lines)."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import addenda
import fwlib
import policy
import slotlib

MIN_CLAUDE, MIN_PYTHON = (2, 1, 334), (3, 9)
POLICY_BUDGET, TASTE_CAP, PROJECT_CAP = 5_500, fwlib.TASTE_CAP, fwlib.PROJECT_MEMORY_CAP
OK, WARN, INFO = "ok", "warn", "info"


def _fmt(ver):
    return ".".join(str(x) for x in ver)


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
        if key.startswith("firstwright@") and isinstance(entries, list):
            for e in entries:
                if isinstance(e, dict) and e.get("installPath") and Path(e["installPath"]).resolve() == root.resolve():
                    return base / f"firstwright-{_slug(key.split('@', 1)[1])}"
    inline = base / "firstwright-inline"
    return inline if inline.is_dir() else None


def _check_claude(override):
    raw = override
    if raw is None and (exe := shutil.which("claude")):
        try:
            raw = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=5, check=False).stdout
        except (OSError, subprocess.TimeoutExpired):
            raw = ""
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", raw or "")
    need = _fmt(MIN_CLAUDE)
    support = "Support level: Full (Claude Code). Gaps: Desktop SSH/WSL may omit plugin hooks; `claude -p --bare` skips all hooks. Other tools: Codex Full adapter, or Advisory via AGENTS.md + .agents/skills/."
    if not m:
        return WARN, [f"Claude Code: version unknown (minimum {need}). Run `claude --version`.", support]
    ver = tuple(int(x) for x in m.groups())
    if ver < MIN_CLAUDE:
        return WARN, [f"Claude Code: {_fmt(ver)}, minimum {need}: too old. Update Claude Code.", support]
    return OK, [f"Claude Code: {_fmt(ver)}, minimum {need}: ok.", support]


def _check_python():
    exe = shutil.which("python3")
    if not exe:
        return WARN, ["Python for hooks: WARNING: `python3` not found on PATH (needs Python 3.9+ on macOS, Linux, or WSL2)."]
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=5, check=False)
        raw = (out.stdout or out.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as err:
        return WARN, [f"Python for hooks: WARNING: could not run `{exe} --version` ({err})."]
    m = re.search(r"Python\s+(\d+)\.(\d+)(?:\.(\d+))?", raw)
    if not m:
        return WARN, [f"Python for hooks: WARNING: unreadable version from `{exe}` ({raw})."]
    ver, shown = (int(m.group(1)), int(m.group(2))), ".".join(x for x in m.groups() if x is not None)
    if ver < MIN_PYTHON:
        return WARN, [f"Python for hooks: WARNING: `{exe}` is Python {shown}, needs 3.9 or newer."]
    return OK, [f"Python for hooks: `python3` ({exe}), Python {shown}: ok."]


def _check_hooks(session, beats):
    if fwlib.data_dir() is None:
        return INFO, ["Hooks: plugin data folder is not set; run inside Claude Code to verify heartbeats."]
    data = json.loads((fwlib.plugin_root() / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    lines, status, now = ["Hooks:"], OK, time.time()
    for event, groups in (data.get("hooks") or {}).items():
        for group in groups:
            matcher = group.get("matcher")
            for hook in group.get("hooks", []):
                name = Path(hook.get("command", "").strip().rstrip('"').split()[-1].strip('"')).stem
                label = f"{name} ({event}{' ' + matcher if matcher else ''})"
                rec = beats.get(name)
                if not rec:
                    lines.append(f"  {label}: never ran")
                    status = WARN if event == "SessionStart" else status
                elif session and rec.get("session_id") == session:
                    lines.append(f"  {label}: ok, fired this session")
                else:
                    age = max(0, int(now - float(rec.get("time") or now)))
                    lines.append(f"  {label}: last ran {age}s ago (not yet this session)")
                    status = WARN if (event == "SessionStart" and session) else status
    return status, lines


def _check_policy(installed):
    lines, status = [], OK
    try:
        n = len(policy.assemble(installed))
        over = n > policy.HOOK_LIMIT or n > POLICY_BUDGET
        tag = "too long" if n > policy.HOOK_LIMIT else ("over budget" if n > POLICY_BUDGET else "ok")
        lines.append(f"Policy: {n:,} chars (budget {POLICY_BUDGET:,}, hook limit {policy.HOOK_LIMIT:,}): {tag}.")
        status = WARN if over else status
    except Exception as exc:  # noqa: BLE001
        lines.append(f"Policy: could not assemble ({exc}).")
        status = WARN
    parts = []
    for label, path in (("user", fwlib.user_config_dir() / "policy.md"), ("project", fwlib.project_folder() / "policy.md")):
        if path.is_file() and (size := len(path.read_text(encoding="utf-8").strip())):
            over = " (over the cap)" if size > addenda.ADDENDA_CAP else ""
            status = WARN if over else status
            parts.append(f"{label} {size:,} chars{over}")
    lines.append(f"Addenda: {', '.join(parts)}." if parts else "Addenda: none.")
    for label, path in (("user", fwlib.user_config_dir() / "taste.md"), ("project", fwlib.project_folder() / "taste.md")):
        if path.is_file() and (size := len(path.read_text(encoding="utf-8").strip())) > TASTE_CAP:
            lines.append(f"Taste ({label}): {size:,} chars, over {TASTE_CAP:,}-char cap.")
            status = WARN
    proj_mem = fwlib.project_folder() / fwlib.PROJECT_MEMORY_FILE
    if proj_mem.is_file() and (size := len(proj_mem.read_text(encoding="utf-8").strip())) > PROJECT_CAP:
        lines.append(f"Project memory: {size:,} chars, over {PROJECT_CAP:,}-char cap.")
        status = WARN
    warn = policy.tracker_warning(installed)
    lines.append(warn or f"Tracker: {fwlib.option('tracker')}: ok.")
    status = WARN if warn else status
    slot_warns = [w for role in fwlib.load_roles()["roles"] for s in slotlib.resolve(role, installed) for w in s["warnings"]]
    lines.extend([f"  warning: {w}" for w in slot_warns] if slot_warns else ["Skill slots: ok."])
    return (WARN if slot_warns else status), lines


def _load_options(beats, session):
    """Export the options a hook last recorded: skill commands do not get them from Claude Code."""
    chosen = [r for r in beats.values() if session and r.get("session_id") == session] or list(beats.values())
    latest = max(chosen, key=lambda r: float(r.get("time") or 0), default={})
    for k, v in (latest.get("options") or {}).items():
        os.environ.setdefault(f"CLAUDE_PLUGIN_OPTION_{k.upper()}", str(v))


def _check_options():
    lines, status = ["Options:"], OK
    for key, spec in fwlib.load_roles()["options"].items():
        raw = os.environ.get(f"CLAUDE_PLUGIN_OPTION_{key.upper()}")
        if raw is None:
            lines.append(f"  {key}: {fwlib._shown(spec['default'])} (default)")
        else:
            try:
                lines.append(f"  {key}: {fwlib._shown(fwlib._parse_option(raw, spec))}")
            except ValueError:
                status = WARN
                lines.append(f"  {key}: {fwlib._shown(spec['default'])} (default; invalid value '{' '.join(raw.split())}')")
    lines.append("  Change with /plugin configure firstwright@firstwright (/plugin, Installed tab, firstwright, Configure; also in /config).")
    return status, lines


def main(argv=None):
    p = argparse.ArgumentParser(prog="doctor.py", description="Check the firstwright install.")
    p.add_argument("--session", help="Session id (defaults to CLAUDE_CODE_SESSION_ID).")
    p.add_argument("--transcript", help="Session transcript path.")
    p.add_argument("--claude-version", help="Override `claude --version` output.")
    p.add_argument("--data-dir", help="Plugin data folder (CLAUDE_PLUGIN_DATA).")
    p.add_argument("--json", action="store_true", help="Print JSON output.")
    args = p.parse_args(argv)
    sid = args.session if args.session and "$" not in args.session else (os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("CLAUDE_SESSION_ID"))
    session = sid if sid and "$" not in sid else None
    if args.data_dir and "$" not in args.data_dir:
        os.environ["CLAUDE_PLUGIN_DATA"] = args.data_dir
    elif (not os.environ.get("CLAUDE_PLUGIN_DATA") or "$" in os.environ["CLAUDE_PLUGIN_DATA"]) and (found := default_data_dir()):
        os.environ["CLAUDE_PLUGIN_DATA"] = str(found)
    beats, installed = fwlib.read_heartbeats(), slotlib.Installed(args.transcript)
    _load_options(beats, session)
    version = json.loads((fwlib.plugin_root() / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")).get("version", "unknown")
    specs = [("claude_version", _check_claude(args.claude_version)), ("python", _check_python()),
             ("hooks", _check_hooks(session, beats)), ("policy", _check_policy(installed)), ("options", _check_options())]
    checks = [{"id": cid, "status": st, "lines": lines} for cid, (st, lines) in specs]
    print(json.dumps({"plugin_version": version, "checks": checks}, indent=2) if args.json else
          "\n\n".join("\n".join(lines) for lines in [[f"firstwright doctor (plugin {version})"]] + [c["lines"] for c in checks]))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"error": f"firstwright doctor hit an error: {exc}", "checks": []}) if "--json" in sys.argv else f"firstwright doctor hit an error: {exc}")
        raise SystemExit(0) from None

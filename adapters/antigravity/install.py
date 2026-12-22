#!/usr/bin/env python3
"""Generate Google Antigravity subagent Markdown files and hook configs from roles.json.

Usage:
  python3 adapters/antigravity/install.py --target /path/to/repo --with-agents-md
  python3 adapters/antigravity/install.py --scope user   # writes to ~/.gemini/config/
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
from collections.abc import Mapping
from pathlib import Path

ADAPTER_DIR = Path(__file__).resolve().parent
REPO_ROOT = ADAPTER_DIR.parents[1]
PLUGIN_ROOT = REPO_ROOT / "plugins" / "firstwright"
SCRIPTS_DIR = PLUGIN_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import policy  # noqa: E402
import portable  # noqa: E402
import role_files  # noqa: E402
import shared_files  # noqa: E402

AGY_ROLE_PREFIX = "fw-"

VALID_MODEL_TIERS = ("inherit", "flash_lite", "flash", "pro")
VALID_MODEL_PRESETS = ("inherit", "tiers")
_TIER_MAP = {
    "opus": "pro",
    "sonnet": "flash",
}

READONLY_TOOLS = ("read_file", "run_command", "send_message")
EDIT_TOOLS = ("read_file", "edit_file", "write_file", "run_command", "send_message")

PRETOOL_MATCHER = (
    "run_command|edit_file|write_file|replace_file_content|"
    "multi_replace_file_content|write_to_file|run_terminal_command"
)

_FRONTMATTER = re.compile(r"^---\n(.*?)\n---\n?", re.DOTALL)
_DESC_LINE = re.compile(r"^description:\s*(.*?)\s*$", re.MULTILINE)
_MODEL_LINE = re.compile(rf"^model: (?:{'|'.join(VALID_MODEL_TIERS)})$".encode(), re.MULTILINE)

# SHA-256 of every role file released without a marker (kept in tests/fixtures/unmarked_antigravity_installs),
# with "model: inherit" as its model line.
_OLD_ROLES = frozenset(
    (
        "c051becc591eaf6edef6f4a3499c8e868e5ba80bf1a5b4179f65654d9b58e605",
        "1fbea60a142dfc7ae223cfd2b690f7cca164d3f2bb3f10439e6532fe3eec4c55",
        "8a210fa89eafb4737d2c73d83347da73a6e8c1fca2b9262f1fefb186eb0d3736",
        "959e73a93eb01fcc76dcefbb5342b478ae319d9e098b8ba8b372fed9307a5b48",
        "80fb209f23b07c380e98589129e10f5f74052037c6a2686869932f284e8e8715",
        "5da93bc968f0653a914dc50aa10eb6238b9dd0a7f4c79fa79371106554a9ac9f",
        "40286a4fb83d667a77fe853e855b03f84345944796dd7baaf9ad1ae0a394d2f3",
        "7954e5b55acb70cf59f4676b7c091b9597d12c8e4f7d129df349da41f436568b",
        "d8e66514d3f42430c3aea5e3ab02e79bda87d21531bf4ad57030880d579c127c",
        "e7c70696dbe4a915d5f248c89b0dd93962c7eda6d22600fe5b8fb220a5f73b1f",
    )
)


def _default_user_config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base else Path.home() / ".config") / "firstwright"


def agy_user_dir() -> Path:
    """The user's Antigravity folder."""
    override = os.environ.get("FIRSTWRIGHT_AGY_USER_DIR", "").strip()
    if override:
        folder = Path(override).expanduser()
        if not folder.is_absolute():
            raise ValueError(f"FIRSTWRIGHT_AGY_USER_DIR must be a full path, not {folder}.")
        return folder.resolve()
    return (Path.home() / ".gemini" / "config").resolve()


def _load_roles() -> dict[str, dict]:
    return json.loads((PLUGIN_ROOT / "roles.json").read_text(encoding="utf-8"))["roles"]


def parse_agent_markdown(path: Path) -> tuple[str, str]:
    raw = path.read_text(encoding="utf-8")
    desc = ""
    body = raw
    m = _FRONTMATTER.match(raw)
    if m:
        fm = m.group(1)
        body = raw[m.end() :].strip()
        dm = _DESC_LINE.search(fm)
        if dm:
            raw_desc = dm.group(1).strip()
            if len(raw_desc) >= 2 and raw_desc[0] == '"' and raw_desc[-1] == '"':
                try:
                    parsed = json.loads(raw_desc)
                    desc = parsed if isinstance(parsed, str) else raw_desc[1:-1]
                except ValueError:
                    desc = raw_desc[1:-1]
            elif len(raw_desc) >= 2 and raw_desc[0] == "'" and raw_desc[-1] == "'":
                desc = raw_desc[1:-1]
            else:
                desc = raw_desc
    return desc.strip(), body


def _normalize_role_name(raw: str, valid_roles: set[str], *, source: str) -> str:
    cleaned = raw.strip()
    if cleaned == "default":
        return "default"
    cleaned = cleaned.removeprefix(AGY_ROLE_PREFIX)
    if cleaned in valid_roles:
        return cleaned
    allowed = ", ".join(sorted(valid_roles))
    raise ValueError(f"Unknown role {raw!r} in {source}. Valid roles: {allowed} (or 'default').")


def _validate_tier(tier: object, *, role: str, source: str) -> str:
    if isinstance(tier, str) and tier.strip() in VALID_MODEL_TIERS:
        return tier.strip()
    valid_str = ", ".join(VALID_MODEL_TIERS)
    raise ValueError(
        f"Invalid Antigravity model tier {tier!r} for {role!r} in {source}. "
        f"Antigravity only accepts: {valid_str}."
    )


def parse_role_model_args(items: list[str], valid_roles: set[str]) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for item in items:
        if "=" not in item:
            raise ValueError(
                f"Invalid --role-model value {item!r}: expected ROLE=TIER "
                f"(e.g. fullstack-developer=pro)."
            )
        raw_role, raw_tier = item.split("=", 1)
        role = _normalize_role_name(raw_role, valid_roles, source="--role-model")
        tier = _validate_tier(raw_tier, role=role, source="--role-model")
        parsed[role] = tier
    return parsed


def _load_config_models(config_path: Path, valid_roles: set[str]) -> dict[str, str]:
    if not config_path.is_file():
        return {}
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(f"Invalid JSON in {config_path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Invalid config in {config_path}: expected a JSON object.")

    agy_cfg = data.get("antigravity")
    if agy_cfg is None:
        return {}
    if not isinstance(agy_cfg, dict):
        raise ValueError(f"Invalid 'antigravity' section in {config_path}: expected a JSON object.")

    models_cfg = agy_cfg.get("models")
    if models_cfg is None:
        return {}
    if not isinstance(models_cfg, dict):
        raise ValueError(f"Invalid 'antigravity.models' in {config_path}: expected a JSON object.")

    resolved: dict[str, str] = {}
    source = str(config_path)
    for raw_role, raw_tier in models_cfg.items():
        if not isinstance(raw_role, str):
            raise ValueError(f"Invalid role key {raw_role!r} in {source}.")
        role = _normalize_role_name(raw_role, valid_roles, source=source)
        tier = _validate_tier(raw_tier, role=role, source=source)
        resolved[role] = tier
    return resolved


def _preset_tier(role_spec: dict, model_preset: str) -> str:
    if model_preset == "tiers":
        return _TIER_MAP.get(str(role_spec.get("model") or ""), "inherit")
    return "inherit"


def resolve_role_models(
    roles_data: Mapping[str, dict],
    *,
    model_preset: str = "inherit",
    cli_role_models: Mapping[str, str] | None = None,
    project_dir: Path | None = None,
    user_config_dir: Path | None = None,
) -> dict[str, str]:
    if model_preset not in VALID_MODEL_PRESETS:
        raise ValueError(
            f"Invalid --model preset {model_preset!r}. Expected one of: {', '.join(VALID_MODEL_PRESETS)}."
        )

    valid_roles = set(roles_data.keys())

    cli_models: dict[str, str] = {}
    if cli_role_models:
        for raw_role, raw_tier in cli_role_models.items():
            role = _normalize_role_name(raw_role, valid_roles, source="role_models")
            tier = _validate_tier(raw_tier, role=role, source="role_models")
            cli_models[role] = tier

    u_dir = user_config_dir if user_config_dir is not None else _default_user_config_dir()
    user_models = _load_config_models(u_dir / "config.json", valid_roles)
    project_models = (
        _load_config_models(project_dir / ".firstwright" / "config.json", valid_roles)
        if project_dir is not None
        else {}
    )

    resolved: dict[str, str] = {}
    for role_key, spec in roles_data.items():
        tier = (
            cli_models.get(role_key)
            or cli_models.get("default")
            or project_models.get(role_key)
            or project_models.get("default")
            or user_models.get(role_key)
            or user_models.get("default")
            or _preset_tier(spec, model_preset)
        )
        resolved[role_key] = tier
    return resolved


def _tools_for_role(role_spec: dict) -> tuple[str, ...]:
    guard_spec = role_spec.get("guard") or {}
    if guard_spec.get("Edit") == "deny" and guard_spec.get("Write") == "deny":
        return READONLY_TOOLS
    return EDIT_TOOLS


def render_agent_markdown(
    role_key: str,
    role_spec: dict,
    agents_dir: Path,
    *,
    model_tier: str = "inherit",
) -> str:
    agent_md = agents_dir / f"{role_key}.md"
    roles = _load_roles()
    desc, body = (
        portable.portable_names(text, roles, AGY_ROLE_PREFIX) for text in parse_agent_markdown(agent_md)
    )
    name = f"{AGY_ROLE_PREFIX}{role_key}"
    desc = desc or f"firstwright {role_key} role"
    guard_spec = role_spec.get("guard") or {}
    tools = _tools_for_role(role_spec)

    boundary_note = (
        f"\n\nAntigravity role guard: this agent runs as `{name}` "
        f"(shell={guard_spec.get('Bash', 'readonly')}, edit={guard_spec.get('Edit', 'deny')}). "
        "Do not attempt git commits, pushes, PR mutations, or out-of-role edits."
    )

    lines = [
        "---",
        f"name: {name}",
        f"description: {json.dumps(desc)}",
        "subagent: true",
        "mainAgent: false",
        f"model: {model_tier}",
        "tools:",
        *(f"  - {tool}" for tool in tools),
        "hooks:",
        f"  - hooks/{name}.hooks.json",
        "---",
        "",
        body + boundary_note,
        "",
    ]
    return role_files.with_marker("\n".join(lines))


def role_texts(folder: Path) -> dict[Path, str]:
    """The path in folder and the current text of every role file, with the inherited model."""
    return {
        folder / f"{AGY_ROLE_PREFIX}{role}.md": render_agent_markdown(role, spec, PLUGIN_ROOT / "agents")
        for role, spec in _load_roles().items()
    }


def role_file_state(path: Path, text: str) -> str:
    """The state of the role file at path, as role_files.role_file_state describes it."""

    def is_released(data: bytes) -> bool:
        return role_files.sha256(_MODEL_LINE.sub(b"model: inherit", data, count=1)) in _OLD_ROLES

    return role_files.role_file_state(path, text, is_released)


def build_role_hooks_json(role_key: str, adapter_dir: Path | str = ADAPTER_DIR) -> dict:
    """Hooks for one role. adapter_dir goes into the commands as given, so it can be relative."""
    guard_script = os.path.join(adapter_dir, "agy_guard.py")
    hooks_script = os.path.join(adapter_dir, "agy_hooks.py")
    return {
        "firstwright-role-guard": {
            "PreToolUse": [
                {
                    "matcher": PRETOOL_MATCHER,
                    "hooks": [
                        {
                            "type": "command",
                            "command": shlex.join(["python3", guard_script, "--role", role_key]),
                            "timeout": 10,
                        }
                    ],
                }
            ],
            "Stop": [
                {
                    "type": "command",
                    "command": shlex.join(["python3", hooks_script, "subagent-stop", "--role", role_key]),
                    "timeout": 10,
                }
            ],
        }
    }


def build_root_firstwright_hooks(adapter_dir: Path | str = ADAPTER_DIR) -> dict:
    """Hooks for the main session. adapter_dir goes into the commands as given."""
    hooks_script = os.path.join(adapter_dir, "agy_hooks.py")
    return {
        "SessionStart": [
            {
                "type": "command",
                "command": shlex.join(["python3", hooks_script, "session-start"]),
                "timeout": 15,
            }
        ],
        "PreToolUse": [
            {
                "matcher": "invoke_subagent",
                "hooks": [
                    {
                        "type": "command",
                        "command": shlex.join(["python3", hooks_script, "subagent-start"]),
                        "timeout": 10,
                    }
                ],
            }
        ],
    }


def merge_root_hooks_json(hooks_path: Path, adapter_dir: Path | str = ADAPTER_DIR) -> dict:
    existing: dict = {}
    if hooks_path.exists():
        try:
            loaded = json.loads(
                hooks_path.read_text(encoding="utf-8"), object_pairs_hook=shared_files.unique_keys
            )
        except ValueError as exc:
            raise ValueError(
                f"Existing {hooks_path} contains invalid JSON ({exc}); refusing to overwrite."
            ) from exc
        if not isinstance(loaded, dict):
            raise ValueError(
                f"Existing {hooks_path} must contain a JSON object at top level; refusing to overwrite."
            )
        existing = loaded

    merged = dict(existing)
    merged["firstwright"] = build_root_firstwright_hooks(adapter_dir)
    return merged


def install(
    agy_dir: Path,
    *,
    include_designer: bool = True,
    include_security: bool = True,
    write_agents_md: bool = False,
    model_preset: str = "inherit",
    role_models: Mapping[str, str] | None = None,
    project_dir: Path | None = None,
    user_config_dir: Path | None = None,
    adapter_dir: Path | None = None,
) -> list[Path]:
    adapter_dir = (adapter_dir or ADAPTER_DIR).resolve()
    roles_data = _load_roles()
    resolved_project_dir = (
        project_dir if project_dir is not None else (agy_dir.parent if agy_dir.name == ".agents" else None)
    )
    resolved_models = resolve_role_models(
        roles_data,
        model_preset=model_preset,
        cli_role_models=role_models,
        project_dir=resolved_project_dir,
        user_config_dir=user_config_dir,
    )

    hooks_path = agy_dir / "hooks.json"
    # Read and check the files the user also writes before writing anything.
    merged_root_hooks = merge_root_hooks_json(hooks_path, adapter_dir=adapter_dir)
    shared = {hooks_path: json.dumps(merged_root_hooks, indent=2, ensure_ascii=False) + "\n"}
    if write_agents_md:
        agents_md = (resolved_project_dir or agy_dir.parent) / "AGENTS.md"
        shared[agents_md] = shared_files.with_section(agents_md, policy.assemble_advisory())

    agents_out = agy_dir / "agents"
    role_hooks_out = agents_out / "hooks"
    agents_out.mkdir(parents=True, exist_ok=True)
    role_hooks_out.mkdir(parents=True, exist_ok=True)

    written: list[Path] = []
    for role_key, spec in roles_data.items():
        opt = spec.get("optional")
        if opt == "designer" and not include_designer:
            continue
        if opt == "security_reviewer" and not include_security:
            continue

        md_path = agents_out / f"{AGY_ROLE_PREFIX}{role_key}.md"
        md_path.write_text(
            render_agent_markdown(
                role_key,
                spec,
                PLUGIN_ROOT / "agents",
                model_tier=resolved_models[role_key],
            ),
            encoding="utf-8",
        )
        written.append(md_path)

        role_hook_path = role_hooks_out / f"{AGY_ROLE_PREFIX}{role_key}.hooks.json"
        role_hook_path.write_text(
            json.dumps(build_role_hooks_json(role_key, adapter_dir=adapter_dir), indent=2) + "\n",
            encoding="utf-8",
        )
        written.append(role_hook_path)

    for path, text in shared.items():
        shared_files.write_through(path, text)
        written.append(path)

    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Install firstwright's Google Antigravity Full adapter.")
    parser.add_argument(
        "--target",
        help="Project directory (writes into <target>/.agents/). Defaults to cwd.",
    )
    parser.add_argument(
        "--scope",
        choices=("project", "user"),
        default="project",
        help="Install in project .agents/ or ~/.gemini/config/ (or $FIRSTWRIGHT_AGY_USER_DIR).",
    )
    parser.add_argument("--no-designer", action="store_true", help="Omit fw-ui-designer.md and its hooks.")
    parser.add_argument("--no-security", action="store_true", help="Omit fw-security-reviewer.md and its hooks.")
    parser.add_argument(
        "--with-agents-md",
        action="store_true",
        help="Also add the policy to AGENTS.md in the target project root (--scope project only).",
    )
    parser.add_argument(
        "--model",
        choices=VALID_MODEL_PRESETS,
        default="inherit",
        help="Default model tier preset: 'inherit' (all inherit) or 'tiers' (opus->pro, sonnet->flash).",
    )
    parser.add_argument(
        "--role-model",
        action="append",
        default=[],
        metavar="ROLE=TIER",
        help="Override model tier for a role (repeatable; accepts inherit, flash_lite, flash, pro).",
    )
    args = parser.parse_args(argv)

    try:
        roles_data = _load_roles()
        cli_role_models = parse_role_model_args(args.role_model, set(roles_data.keys()))

        if args.scope == "user":
            agy_dir = agy_user_dir()
            project_dir = None
            write_agents_md = False
        else:
            project_dir = Path(args.target or ".").resolve()
            agy_dir = project_dir / ".agents"
            write_agents_md = args.with_agents_md

        written = install(
            agy_dir,
            include_designer=not args.no_designer,
            include_security=not args.no_security,
            write_agents_md=write_agents_md,
            model_preset=args.model,
            role_models=cli_role_models,
            project_dir=project_dir,
        )
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    print(f"Installed firstwright Antigravity adapter into {agy_dir} ({len(written)} files):")
    for p in written:
        print(f"  - {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

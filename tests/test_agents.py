"""The five firstwright agents (P4): frontmatter, slots wording, and no personal or unscoped content."""

import json
import re
import sys

import pytest

from conftest import PLUGIN_ROOT, SCRIPTS_DIR

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import guard_core

AGENTS_DIR = PLUGIN_ROOT / "agents"
SKILLS_DIR = PLUGIN_ROOT / "skills"
ROLES = json.loads((PLUGIN_ROOT / "roles.json").read_text())["roles"]
AGENT_NAMES = sorted(r["agent"].split(":", 1)[1] for r in ROLES.values())
FORBIDDEN = (
    "/Users/", "krish", "~/.claude", "agentfw", "mintask",
    "${user_config", "—",
)
MODELS = {"opus", "sonnet", "haiku"}


def frontmatter(text):
    match = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    assert match, "agent file must start with a frontmatter block"
    fields = {}
    for line in match.group(1).splitlines():
        key, sep, value = line.partition(":")
        if sep and not line.startswith(" "):
            fields[key.strip()] = value.strip()
    return fields, match.end()


def firstwright_names():
    names = {p.name for p in SKILLS_DIR.iterdir() if p.is_dir()}
    names |= {p.stem for p in AGENTS_DIR.glob("*.md")}
    return names


def bare_references(text, names, own_slots=()):
    """Names used without the `firstwright:` scope.

    Hyphenated names count anywhere; one-word names (grill, retro, ...) are
    plain English, so they count only inside a code span.
    A slot that shares a skill's name may be named as "`<slot>` slot".
    """
    for slot in own_slots:
        text = text.replace(f"`{slot}` slot", "slot")
    spans = re.findall(r"`([^`\n]+)`", text)
    found = []
    for name in sorted(names):
        bare = re.compile(r"(?<![\w:-])" + re.escape(name) + r"(?![\w-])")
        haystacks = [text] if "-" in name else spans
        if any(bare.search(h) for h in haystacks):
            found.append(name)
    return found


def load(name):
    text = (AGENTS_DIR / f"{name}.md").read_text(encoding="utf-8")
    fields, end = frontmatter(text)
    return text, fields, text[end:]


def test_exactly_the_five_agents():
    assert sorted(p.name for p in AGENTS_DIR.iterdir()) == [f"{n}.md" for n in AGENT_NAMES]


@pytest.mark.parametrize("name", AGENT_NAMES)
def test_frontmatter(name):
    _, fields, _ = load(name)
    for key in ("name", "description", "tools", "model", "maxTurns"):
        assert fields.get(key), f"{name}: missing {key}"
    assert fields["name"] == name
    assert "hooks" not in fields
    assert fields["model"] in MODELS
    role = next(r for r in ROLES.values() if r["agent"] == f"firstwright:{name}")
    assert fields["model"] == role["model"]
    tools = {t.strip() for t in fields["tools"].split(",") if t.strip()}
    if role["slots"]:
        assert "Skill" in tools, f"{name}: has slots in roles.json but lacks Skill tool"
    turns = int(fields["maxTurns"])
    min_turns = 35 if "reviewer" in name else 55
    assert turns >= min_turns, f"{name}: maxTurns {turns} < {min_turns}"


@pytest.mark.parametrize("name", AGENT_NAMES)
def test_no_forbidden_strings(name):
    text, _, _ = load(name)
    for bad in FORBIDDEN:
        assert bad not in text, f"{name}: contains {bad!r}"
    assert not re.search(r"^model:\s*inherit", text, re.MULTILINE)


@pytest.mark.parametrize("name", AGENT_NAMES)
def test_no_bare_references(name):
    text, _, _ = load(name)
    text = re.sub(r"^name:.*$", "", text, count=1, flags=re.MULTILINE)
    role = next(r for r in ROLES.values() if r["agent"] == f"firstwright:{name}")
    own_slots = [s["name"] for s in role["slots"]]
    assert bare_references(text, firstwright_names(), own_slots) == []


@pytest.mark.parametrize("name", AGENT_NAMES)
def test_loads_slot_skills_at_start(name):
    _, _, body = load(name)
    assert "firstwright start context" in body
    assert ".firstwright/project.md" in body
    assert "`taste.md`" in body
    assert "`builtin`" in body
    role = next(r for r in ROLES.values() if r["agent"] == f"firstwright:{name}")
    for slot in role["slots"]:
        assert f"`{slot['name']}` slot" in body, f"{name}: slot {slot['name']} not described"


def test_designer_has_builtin_guidance_and_no_hardcoded_impeccable():
    _, _, body = load("ui-designer")
    assert "## Built-in design guidance" in body
    for line in body.splitlines():
        if "impeccable" in line.lower():
            assert "slot" in line and "for example" in line, f"impeccable outside a slot example: {line}"
    for item in ("Hierarchy", "Spacing scale", "Type scale", "Colour and contrast",
                 "Empty", "Loading", "Error", "Disabled", "Focus",
                 "Responsive breakpoints", "Accessibility", "Motion restraint"):
        assert f"**{item}**" in body or f"{item}:" in body, f"designer checklist lacks {item}"


def test_tester_follows_its_skill_and_reports_missing_tooling():
    _, _, body = load("test-automator")
    assert "`testing` slot (default `firstwright:test-run`)" in body and "follow it step by step" in body
    assert "only a fallback" in body and "one MCP tester at a time" in body
    assert "missing tooling" in body and "npm init playwright@latest" in body and "never install it" in body
    assert "playwright.config.ts" in body
    assert "check_port.py" in body


PERSONAL = re.compile(r"/Users/|krish|\beza\b|`mt\b|\bmt (?:ready|show|move|note|import)\b", re.IGNORECASE)


@pytest.mark.parametrize("name", AGENT_NAMES)
def test_structural_agent_contracts(name):
    _, _, body = load(name)
    lower = body.lower()
    assert "## report format" in lower or "## spec format" in lower
    assert "status: partial" in lower
    assert "inline scripts are blocked" not in lower


def test_security_reviewer_threat_model_and_loosened_settings():
    _, _, body = load("security-reviewer")
    assert "OUTSIDE THREAT MODEL" in body
    assert "threat model" in body.lower()
    assert "loosened security settings" in body.lower()


@pytest.mark.parametrize("name", ["surgeon-reviewer", "security-reviewer", "test-automator"])
def test_the_temp_folder_an_agent_is_told_to_use_passes_the_guard(name):
    text = (PLUGIN_ROOT / "agents" / f"{name}.md").read_text(encoding="utf-8")
    assert "TMPDIR" not in text  # the guard cannot read shell variables
    folder = re.search(r"such as `(/tmp/[^`]+)`", text)[1]
    for command, allowed in ((f"mkdir -p {folder} && echo x > {folder}/a.txt", True), ("echo x > $TMPDIR/a.txt", False)):
        event = guard_core.NormalizedEvent(tool_kind="shell", role=name, is_subagent=True, command=command, cwd=str(PLUGIN_ROOT), host="claude")
        assert guard_core.decide(event).allowed is allowed, command


def test_developer_uses_port_check_and_early_write():
    _, _, body = load("fullstack-developer")
    assert "check_port.py" in body
    assert "early" in body.lower()


@pytest.mark.parametrize("name", AGENT_NAMES)
def test_no_personal_content(name):
    text, _, _ = load(name)
    assert not PERSONAL.search(text), f"{name}: personal content {PERSONAL.search(text).group(0)!r}"

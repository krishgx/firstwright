"""The five firstwright agents (P4): frontmatter, slots wording, and no personal or unscoped content."""

import json
import re

import pytest

from conftest import PLUGIN_ROOT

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
    for key in ("name", "description", "tools", "model"):
        assert fields.get(key), f"{name}: missing {key}"
    assert fields["name"] == name
    assert "hooks" not in fields
    assert fields["model"] in MODELS
    role = next(r for r in ROLES.values() if r["agent"] == f"firstwright:{name}")
    assert fields["model"] == role["model"]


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


def test_tester_prefers_playwright_test_and_reports_missing_tooling():
    _, _, body = load("test-automator")
    assert body.index("Playwright Test") < body.index("Playwright MCP")
    assert "only a fallback" in body
    assert "one MCP tester at a time" in body
    assert "missing tooling" in body and "npm init playwright@latest" in body


PERSONAL = re.compile(r"/Users/|krish|\beza\b|`mt\b|\bmt (?:ready|show|move|note|import)\b", re.IGNORECASE)

# Retro rules (M2): one key phrase per rule, per agent file.
FINAL_REPORT = ("last call, alone", "after every tool result")
CALL_BUDGET = ("`status: partial`", "hard cap is counted in turns")
SCREENSHOTS = ("scroll the page", "wait for animations to finish")
WEAK_TESTS = ("degenerate results", "realistic seed data")
RETRO_RULES = {
    "fullstack-developer": FINAL_REPORT + CALL_BUDGET + SCREENSHOTS + (
        "about 30 tool calls",
        "keep the test prompt as a user would write it",
    ),
    "test-automator": FINAL_REPORT + CALL_BUDGET + SCREENSHOTS + WEAK_TESTS + (
        "about 30 tool calls",
        "outside the milestone's files",
        "in the foreground with the exit code printed",
        "background only for servers",
        "dev server the brief names",
        "sign in once",
        "no pipe in between",
        "hint the behaviour under test",
    ),
    "surgeon-reviewer": FINAL_REPORT + CALL_BUDGET + WEAK_TESTS + (
        "about 18 tool calls",
        "hardcoded host, port or container name",
        "stays on opus",
        "tool budget",
        "hinted tests",
        "existing tests",
    ),
    "security-reviewer": FINAL_REPORT + CALL_BUDGET + (
        "about 18 tool calls",
        "threat model",
        "outside threat model",
        "without changing the verdict",
        "existing tests",
        "under the system temp folder",
    ),
    "ui-designer": FINAL_REPORT + SCREENSHOTS + (
        "written decisions are fixed",
        "decisions to confirm",
    ),
}


@pytest.mark.parametrize("name", AGENT_NAMES)
def test_retro_rules(name):
    _, _, body = load(name)
    flat = " ".join(body.lower().split())
    missing = [p for p in RETRO_RULES[name] if p not in flat]
    assert missing == [], f"{name}: missing retro rules {missing}"


@pytest.mark.parametrize("name", AGENT_NAMES)
def test_no_personal_content(name):
    text, _, _ = load(name)
    assert not PERSONAL.search(text), f"{name}: personal content {PERSONAL.search(text).group(0)!r}"

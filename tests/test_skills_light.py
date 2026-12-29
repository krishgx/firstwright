"""Light workflow skills (P6): frontmatter, bundled files, and no personal or unscoped content."""

import json
import re

import pytest

from conftest import PLUGIN_ROOT

SKILLS_DIR = PLUGIN_ROOT / "skills"
AGENTS_DIR = PLUGIN_ROOT / "agents"
LIGHT_SKILLS = ("grill", "grill-docs", "make-spec", "handoff", "test-first")
REFERENCE_FILES = {"test-first": ("tests.md", "mocking.md")}
FORBIDDEN = (
    "/Users/", "~/.claude", "krish", "—",
    "agentfw", "mintask", "nodeterm", "eza", "/bin/ls",
)
# The personal tracker CLI, matched as a command so words like "format" pass.
PERSONAL_COMMAND = re.compile(r"(?<![\w-])mt (?:ready|import|move|note|list|show)\b|`mt`")

# The workflow skills the spec moves into the plugin, so references to pieces
# built in parallel are caught before they are merged into this tree.
SPEC_SKILLS = {
    "grill", "grill-docs", "make-spec", "make-tickets", "test-first",
    "handoff", "retro", "wayfinder", "research", "founder-research",
}


def firstwright_names():
    names = set(SPEC_SKILLS)
    if SKILLS_DIR.is_dir():
        names |= {p.name for p in SKILLS_DIR.iterdir() if p.is_dir()}
    if AGENTS_DIR.is_dir():
        names |= {p.stem for p in AGENTS_DIR.glob("*.md")}
    roles = json.loads((PLUGIN_ROOT / "roles.json").read_text(encoding="utf-8"))["roles"]
    names |= set(roles)
    names |= {r["agent"].split(":", 1)[1] for r in roles.values()}
    return names


def frontmatter(text):
    match = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    assert match, "SKILL.md must start with a frontmatter block"
    fields = {}
    for line in match.group(1).splitlines():
        key, sep, value = line.partition(":")
        if sep and not line.startswith(" "):
            fields[key.strip()] = value.strip()
    return fields, match.end()


def bare_references(text, names):
    """Names used without the `firstwright:` scope.

    Hyphenated names are unambiguous, so they count anywhere in the text.
    One-word names (grill, handoff, retro, ...) are also plain English words,
    so they count only when written as a reference: inside a code span.
    """
    found = []
    spans = re.findall(r"`([^`\n]+)`", text)
    for name in sorted(names):
        bare = re.compile(r"(?<![\w:/.-])" + re.escape(name) + r"(?![\w/.-])")
        haystacks = [text] if "-" in name else spans
        if any(bare.search(h) for h in haystacks):
            found.append(name)
    return found


def skill_files(skill):
    return sorted((SKILLS_DIR / skill).glob("*.md"))


@pytest.mark.parametrize("skill", LIGHT_SKILLS)
def test_skill_has_name_and_description(skill):
    fields, _ = frontmatter((SKILLS_DIR / skill / "SKILL.md").read_text(encoding="utf-8"))
    assert fields.get("name") == skill
    assert fields.get("description")


@pytest.mark.parametrize("skill", LIGHT_SKILLS)
def test_skill_keeps_license_and_reference_files(skill):
    folder = SKILLS_DIR / skill
    assert "Matt Pocock" in (folder / "LICENSE").read_text(encoding="utf-8")
    for ref in REFERENCE_FILES.get(skill, ()):
        assert (folder / ref).is_file()
        assert f"]({ref})" in (folder / "SKILL.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("skill", LIGHT_SKILLS)
def test_skill_has_no_personal_content(skill):
    for path in skill_files(skill):
        text = path.read_text(encoding="utf-8")
        for needle in FORBIDDEN:
            assert needle not in text, f"{path.name} contains {needle!r}"
        assert not PERSONAL_COMMAND.search(text), f"{path.name} names the personal tracker CLI"


def handoff_body():
    text = (SKILLS_DIR / "handoff" / "SKILL.md").read_text(encoding="utf-8")
    return text[frontmatter(text)[1]:]


def test_handoff_records_checks_as_exact_rerunnable_commands():
    body = handoff_body()
    assert "exact rerunnable command" in body
    assert "no extra flags" in body


def test_handoff_names_approvals_to_ask_again():
    body = handoff_body()
    assert "Approvals do not carry into a new session" in body
    assert "starts with that question" in body


def test_handoff_writes_suggested_skills_condition_first():
    body = handoff_body()
    assert "Suggested skills" in body
    assert "condition first" in body
    # The template and its example both put the condition before the skill.
    assert re.search(r"When <condition>: `<skill>`", body)
    assert re.search(r"When [^:\n]+: `firstwright:[\w-]+`", body)


def test_make_tickets_takes_a_merge_as_the_approval():
    """A project rule like "done only after the user approves" made the agent ask again after every merge."""
    text = (SKILLS_DIR / "make-tickets" / "SKILL.md").read_text(encoding="utf-8")
    step = text[text.index("### 6. Work the frontier"):]
    assert "A yes to merging a pull request, or the user merging it, is that approval" in step
    assert "also where the project's own instructions ask for one" in step
    assert "A ticket with work left, such as a deployment, stays open" in step
    assert "Without a merge" in step and "ask before you move tickets to `done`" in step


@pytest.mark.parametrize("skill", LIGHT_SKILLS)
def test_skill_scopes_every_firstwright_reference(skill):
    names = firstwright_names()
    for path in skill_files(skill):
        text = path.read_text(encoding="utf-8")
        if path.name == "SKILL.md":
            # The skill's own name may appear in its frontmatter (name and trigger text).
            _, body_start = frontmatter(text)
            head = text[:body_start]
            assert bare_references(head, names - {skill}) == [], f"{path.name} frontmatter"
            text = text[body_start:]
        assert bare_references(text, names) == [], f"{skill}/{path.name}"


def test_bare_reference_detector():
    names = {"grill", "grill-docs", "make-tickets", "fullstack-developer"}
    assert bare_references("then run `firstwright:make-tickets`", names) == []
    assert bare_references("then run make-tickets", names) == ["make-tickets"]
    assert bare_references("call `grill` first", names) == ["grill"]
    assert bare_references("grill the user", names) == []
    assert bare_references("use `firstwright:grill-docs`", names) == []
    assert bare_references("brief a fullstack-developer", names) == ["fullstack-developer"]

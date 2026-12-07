"""Research skills and retro: frontmatter, no personal content, scoped cross-references, licenses."""

import json
import re

import pytest

from conftest import PLUGIN_ROOT

SKILLS_DIR = PLUGIN_ROOT / "skills"
AGENTS_DIR = PLUGIN_ROOT / "agents"
OWNED = ("wayfinder", "research", "founder-research", "retro")
LICENSED = ("wayfinder", "research", "retro")
FORBIDDEN = ("/Users/", "krish", "agentfw", "mintask", "nodeterm", "eza", "Notion", "\u2014")
# Personal content as patterns: any `~/.claude` path except Claude Code's own transcript
# folder (which retro reads), and `mt` used as a command.
FORBIDDEN_PATTERNS = (
    r"~/\.claude(?!/projects/)",
    r"(?<![\w./-])mt(?=\s+[a-z-]+|`)",
)
# The spec's workflow skills, so the check holds even before every piece has landed.
WORKFLOW = {
    "grill", "grill-docs", "make-spec", "make-tickets", "test-first", "handoff",
    "retro", "wayfinder", "research", "founder-research",
}


def firstwright_names():
    """Every firstwright skill and agent short name a skill could refer to."""
    names = set(WORKFLOW)
    if SKILLS_DIR.is_dir():
        names |= {p.name for p in SKILLS_DIR.iterdir() if p.is_dir()}
    if AGENTS_DIR.is_dir():
        names |= {p.stem for p in AGENTS_DIR.glob("*.md")}
    roles = json.loads((PLUGIN_ROOT / "roles.json").read_text())["roles"]
    names |= set(roles)
    names |= {r["agent"].split(":", 1)[1] for r in roles.values()}
    return names


def skill_files(name):
    folder = SKILLS_DIR / name
    return sorted(p for p in folder.rglob("*") if p.is_file() and p.name != "LICENSE")


def frontmatter(text):
    match = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
    assert match, "SKILL.md must start with a frontmatter block"
    fields = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


def bare_references(text, names):
    """Mentions of a firstwright name that are not scoped as `firstwright:<name>`.

    A mention is the name as a whole token in a code span or quotes (any name), or, for
    hyphenated names that are not ordinary words, anywhere as a whole token.
    Path segments (`notes/research/`, `roles/<x>.md`) are not mentions.
    """
    found = []
    for name in sorted(names):
        n = re.escape(name)
        quoted = rf"(?<![\w:/.-])([`\"']){n}\1"
        found += [name for _ in re.finditer(quoted, text)]
        if "-" in name:
            token = rf"(?<![\w:/.-]){n}(?![\w-])(?!/)"
            found += [name for _ in re.finditer(token, text)]
    return found


@pytest.mark.parametrize("name", OWNED)
def test_skill_has_name_and_description(name):
    fields = frontmatter((SKILLS_DIR / name / "SKILL.md").read_text())
    assert fields.get("name") == name
    assert len(fields.get("description", "")) > 20


@pytest.mark.parametrize("name", OWNED)
def test_skill_has_no_personal_content(name):
    for path in skill_files(name) + [SKILLS_DIR / name / "LICENSE"]:
        if not path.exists():
            continue
        text = path.read_text()
        for bad in FORBIDDEN:
            assert bad not in text, f"{path.name} contains {bad!r}"
        for pattern in FORBIDDEN_PATTERNS:
            match = re.search(pattern, text)
            assert match is None, f"{path.name} contains {match.group(0)!r}"


def test_personal_patterns_catch_and_ignore_the_right_forms():
    def hits(text):
        return [p for p in FORBIDDEN_PATTERNS if re.search(p, text)]

    assert hits("back up to `~/.claude/agentfw-backups/`") == [FORBIDDEN_PATTERNS[0]]
    assert hits("edit `~/.claude/skills/retro`") == [FORBIDDEN_PATTERNS[0]]
    assert hits("transcripts are at `~/.claude/projects/<slug>/`") == []
    assert hits("list the frontier with `mt ready --project KEY`") == [FORBIDDEN_PATTERNS[1]]
    assert hits("run mt import tickets.json") == [FORBIDDEN_PATTERNS[1]]
    assert hits("a format like .mt files or the word smt") == []


@pytest.mark.parametrize("name", OWNED)
def test_skill_references_are_scoped(name):
    names = firstwright_names()
    for path in skill_files(name):
        text = path.read_text()
        if path.name == "SKILL.md":
            text = re.sub(rf"^name: {re.escape(name)}$", "", text, count=1, flags=re.MULTILINE)
        assert bare_references(text, names) == [], f"{path.name} has bare references"


@pytest.mark.parametrize("name", LICENSED)
def test_adapted_skill_has_mit_license_and_credit(name):
    license_text = (SKILLS_DIR / name / "LICENSE").read_text()
    assert "MIT License" in license_text
    assert "Matt Pocock" in license_text
    assert "Matt Pocock" in (SKILLS_DIR / name / "SKILL.md").read_text()


def test_bare_reference_detector_catches_and_ignores_the_right_forms():
    names = {"research", "make-spec", "surgeon-reviewer"}
    assert bare_references("call `research` then make-spec", names) == ["make-spec", "research"]
    assert bare_references("see `firstwright:research` and firstwright:make-spec", names) == []
    assert bare_references("save in `notes/research/` or `roles/surgeon-reviewer.md`", names) == []
    assert bare_references("Research the topic first.", names) == []

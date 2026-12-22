"""Repo-wide content scan (P11): every skill, agent, policy and tracker Markdown file.

The per-piece tests scan only their own files; this one covers them all, so a
reference added in one piece to another piece's skill or agent is still caught.
"""

import json
import re

import pytest

from conftest import PLUGIN_ROOT

SKILLS_DIR = PLUGIN_ROOT / "skills"
AGENTS_DIR = PLUGIN_ROOT / "agents"
ROLES = json.loads((PLUGIN_ROOT / "roles.json").read_text(encoding="utf-8"))["roles"]
FORBIDDEN = ("/Users/", "krish", "~/.claude/skill-sources", "\u2014")
SLOT_NAMES = {slot["name"] for role in ROLES.values() for slot in role["slots"]}


def content_files():
    files = sorted(SKILLS_DIR.glob("*/*.md")) + sorted(AGENTS_DIR.glob("*.md"))
    for folder in ("policy", "trackers"):
        files += sorted((PLUGIN_ROOT / folder).glob("*.md"))
    return files


def firstwright_names():
    names = {p.name for p in SKILLS_DIR.iterdir() if p.is_dir()}
    names |= {p.stem for p in AGENTS_DIR.glob("*.md")}
    names |= set(ROLES)
    names |= {r["agent"].split(":", 1)[1] for r in ROLES.values()}
    return names


def own_name(path):
    """The name a file may use for itself in its frontmatter, or None."""
    if path.parent == AGENTS_DIR:
        return path.stem
    if path.name == "SKILL.md":
        return path.parent.name
    return None


def bare_references(text, names):
    """Mentions of a firstwright name that are not scoped as `firstwright:<name>`.

    Hyphenated names count anywhere as a whole word; one-word names (grill,
    retro, ...) are plain English, so they count only in a code span or quotes.
    Path segments (`notes/research/`, `roles/<x>.md`), file names
    (`skills.json`) and the "`<slot>` slot" form (a slot sharing a skill's
    name) are not mentions.
    """
    for slot in SLOT_NAMES:
        text = text.replace(f"`{slot}` slot", "slot")
    spans = re.findall(r"`([^`\n]+)`", text)
    quotes = re.findall(r"\"([^\"\n]+)\"|(?<!\w)'([^'\n]+)'(?!\w)", text)
    quoted = spans + [a or b for a, b in quotes]
    found = []
    for name in sorted(names):
        token = re.compile(rf"(?<![\w:/.-]){re.escape(name)}(?![\w-])(?!/)(?!\.\w)")
        haystacks = [text] if "-" in name else quoted
        found += [name] * sum(len(token.findall(h)) for h in haystacks)
    return found


def allowed_text_removed(path, text):
    """Drop what may name a firstwright role or skill unscoped.

    The quotes YAML needs around a description do not quote a name. A skill or
    agent may use its own name anywhere in its frontmatter, and the
    data rows of `policy/roles.md` are keyed by role key (the policy hook reads
    them and renders scoped names).
    """
    if rel(path) == "policy/roles.md":
        keys = "|".join(re.escape(k) for k in ROLES)
        return re.sub(rf"^- (?:{keys}) \|", "-", text, flags=re.MULTILINE)
    if rel(path) == "policy/core.md":
        # policy/core.md is intentionally tool-neutral (no Claude-specific `firstwright:` prefix).
        return ""
    name = own_name(path)
    match = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    if name is None or not match:
        return text
    head = re.sub(r'^description: "(.*)"$', r"description: \1", match.group(0), flags=re.MULTILINE)
    head = re.sub(rf"(?<![\w:/.-]){re.escape(name)}(?![\w-])", "", head)
    return head + text[match.end():]


def rel(path):
    return path.relative_to(PLUGIN_ROOT).as_posix()


@pytest.mark.parametrize("path", content_files(), ids=rel)
def test_no_personal_content(path):
    text = path.read_text(encoding="utf-8")
    for needle in FORBIDDEN:
        assert needle not in text.lower() if needle == "krish" else needle not in text, (
            f"{rel(path)} contains {needle!r}"
        )


@pytest.mark.parametrize("path", content_files(), ids=rel)
def test_no_bare_references(path):
    text = allowed_text_removed(path, path.read_text(encoding="utf-8"))
    assert bare_references(text, firstwright_names()) == [], rel(path)


def test_scan_covers_every_kind_of_content_file():
    kinds = {rel(p).split("/", 1)[0] for p in content_files()}
    assert kinds == {"skills", "agents", "policy", "trackers"}
    assert len([p for p in content_files() if p.name == "SKILL.md"]) == len(
        [p for p in SKILLS_DIR.iterdir() if p.is_dir()]
    )


def test_bare_reference_detector():
    names = {"grill", "grill-docs", "make-tickets", "fullstack-developer", "research", "test-first"}
    assert bare_references("then run `firstwright:make-tickets`", names) == []
    assert bare_references("then run make-tickets", names) == ["make-tickets"]
    assert bare_references("call `grill` first", names) == ["grill"]
    assert bare_references('call "research" first', names) == ["research"]
    assert bare_references("grill the user", names) == []
    assert bare_references("brief a fullstack-developer", names) == ["fullstack-developer"]
    assert bare_references("save in `notes/research/` or `roles/fullstack-developer.md`", names) == []
    assert bare_references("the `test-first` slot", names) == []
    assert bare_references("edit `research.json` or 'grill-docs.md'", names) == []
    assert bare_references("use the test-first skill", names) == ["test-first"]

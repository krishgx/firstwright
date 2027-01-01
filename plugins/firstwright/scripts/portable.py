"""The skills that work outside Claude Code, and the names skills and roles have there."""

import re

PORTABLE_SKILLS = (
    "design-research",
    "founder-research",
    "grill",
    "grill-docs",
    "handoff",
    "make-spec",
    "make-tickets",
    "merge-worktree",
    "research",
    "retro",
    "test-first",
    "test-run",
    "wayfinder",
)

_NS_SKILL = re.compile(r"\bfirstwright:(" + "|".join(re.escape(s) for s in PORTABLE_SKILLS) + r")\b")


def replace_each(text: str, edits) -> str:
    """Apply (old, new) pairs. Each old part must be there exactly once, so a changed source cannot skip its edit."""
    for old, new in edits:
        if text.count(old) != 1:
            raise ValueError(f"expected this text once, found it {text.count(old)} times: {old!r}")
        text = text.replace(old, new)
    return text


def portable_skill_names(text: str) -> str:
    """Drop Claude Code's `firstwright:` prefix from every portable skill name in text."""
    return _NS_SKILL.sub(r"\1", text)


def portable_names(text: str, roles, role_prefix: str) -> str:
    """Portable skill names, and roles as `<role_prefix><role>` instead of `firstwright:<role>`."""
    names = "|".join(re.escape(role) for role in roles)
    return re.sub(rf"\bfirstwright:({names})\b", rf"{role_prefix}\1", portable_skill_names(text))

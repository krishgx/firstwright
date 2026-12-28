"""Every SKILL.md header must be YAML that strict readers such as `npx skills` accept.

PyYAML is not a test dependency, so this checks a narrow, stricter rule: each header line is
`key: value`, and a value that YAML would misread is quoted.
"""

import json
import re

import pytest

from conftest import REPO_ROOT

_LINE = re.compile(r"(?P<key>[A-Za-z][\w-]*): (?P<value>\S.*)")
_SINGLE_QUOTED = re.compile(r"'(?:[^']|'')*'")
# A plain value may not start with a YAML indicator, hold ": " or " #", or end with ":".
_NOT_PLAIN = re.compile(r"[\[\]{},&*!|>%@`\"'#]|[-?:](?:\s|$)|.*(?::(?:\s|$)|\s#)")

# The folders that ship skills. A scan of the whole root would also read worktrees inside it.
SKILL_FILES = sorted(
    path.relative_to(REPO_ROOT)
    for folder in (".agents", "adapters", "plugins")
    for path in (REPO_ROOT / folder).rglob("SKILL.md")
)


def _header_problems(text):
    match = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    if not match:
        return ["no header between two --- lines"]
    problems = []
    keys = []
    for line in match.group(1).split("\n"):
        parts = _LINE.fullmatch(line)
        if not parts:
            problems.append(f"not `key: value`: {line}")
            continue
        keys.append(parts["key"])
        value = parts["value"].rstrip()
        if value.startswith('"'):
            try:
                json.loads(value)
            except ValueError:
                problems.append(f"broken double quotes: {line}")
        elif value.startswith("'"):
            if not _SINGLE_QUOTED.fullmatch(value):
                problems.append(f"broken single quotes: {line}")
        elif _NOT_PLAIN.match(value):
            problems.append(f"needs quotes: {line}")
    problems += [f"missing or repeated key: {key}" for key in ("name", "description") if keys.count(key) != 1]
    return problems


@pytest.mark.parametrize("path", SKILL_FILES, ids=str)
def test_skill_header_is_valid_yaml(path):
    assert _header_problems((REPO_ROOT / path).read_text(encoding="utf-8")) == []


@pytest.mark.parametrize(
    ("value", "ok"),
    [
        ("Runs /firstwright:setup, then stops.", True),
        ('"Set up: roles, \\"guard\\" and policy."', True),
        ("'It''s set up: done'", True),
        ("Walk through setup: Python 3.9+", False),
        ("Ends with a colon:", False),
        ("Cut off here #1", False),
        ("[a, b]", False),
        ("- item", False),
        ('"unescaped " quote"', False),
        ('"closed" too early', False),
        ("'it's broken'", False),
    ],
)
def test_header_rule(value, ok):
    problems = _header_problems(f"---\nname: x\ndescription: {value}\n---\n")
    assert (problems == []) is ok


@pytest.mark.parametrize("text", ["# no header\n", "---\nname: x\n---\n", "---\nname: x\ndescription: a\n  b\n---\n"])
def test_header_rule_needs_both_keys_on_single_lines(text):
    assert _header_problems(text)


CLAUDE_ONLY = [f"firstwright/skills/{name}" for name in ("setup", "doctor", "skills", "fleet", "autopilot")]
CLAUDE_ONLY += [f"firstwright-{tracker}/skills/tracker" for tracker in ("mintask", "github")]


@pytest.mark.parametrize("name", CLAUDE_ONLY)
def test_a_skill_that_only_works_in_claude_code_says_so(name):
    """`npx skills` offers these to every tool, where their scripts are missing."""
    text = (REPO_ROOT / "plugins" / name / "SKILL.md").read_text(encoding="utf-8")
    [description] = [line for line in text.splitlines() if line.startswith("description: ")]
    assert description.startswith('description: "For Claude Code only: ')

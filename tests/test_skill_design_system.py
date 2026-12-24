"""Design research skill, lock and handover (M11-3): the chosen direction becomes DESIGN.md and later work follows it."""

import re
import sys

import pytest

from test_skill_design_research import SKILL, flat, read, section

sys.path.insert(0, str(SKILL / "scripts"))

import join_design

GUIDE = "references/design-system.md"
# The order the open DESIGN.md format requires.
SECTIONS = ["Overview", "Colors", "Typography", "Layout", "Elevation & Depth", "Shapes",
            "Motion & Micro-interaction", "Voice & Content Strategy", "Components", "Do's and Don'ts"]


def test_sections_are_listed_in_the_format_order():
    table = section(read(GUIDE), "What it contains")
    places = [table.index(f"| {name} |") for name in SECTIONS]
    assert places == sorted(places)


@pytest.mark.parametrize("rule", [
    "never replace an existing `design.md` without the user's yes",
    "from the chosen mockup",
    "contrast warning counts as a failure",
    "source library",
    "disabled",
    "asks the user to approve",
    "main session runs the checker",
    "without being told",
])
def test_lock_rules_are_stated(rule):
    assert rule in flat(GUIDE)


def test_checker_is_optional():
    assert "node is missing" in flat(GUIDE) and "@google/design.md lint" in read(GUIDE)


def test_handover_leads_to_spec_tickets_and_a_final_comparison():
    handover = section(read(GUIDE), "Hand over").lower()
    order = ["screen spec", "`firstwright:make-spec`", "`firstwright:make-tickets`", "compare"]
    places = [handover.index(step) for step in order]
    assert places == sorted(places)
    assert ".firstwright/project.md" in handover and "1280" in handover and "375" in handover


def test_design_changes_go_through_the_system_first():
    changes = section(read(GUIDE), "Later changes").lower()
    assert "design.md" in changes and "first" in changes


def test_main_file_hands_the_last_steps_to_the_guide():
    main = read()
    assert GUIDE in main[re.search(r"^## 8\. Lock", main, re.MULTILINE).start():]


MAIN = "---\nname: Acme\ncolors:\n  primary: \"#111111\"\n---\n\n## Components\n\n| Buttons | docs/design/actions.md |\n"
PART = "---\ncomponents:\n  button:\n    textColor: \"{colors.primary}\"\n---\n\n### Button\n"


def _system(root, main=MAIN, **parts):
    (root / "docs" / "design").mkdir(parents=True)
    (root / "DESIGN.md").write_text(main)
    for name, text in (parts or {"actions": PART}).items():
        (root / "docs" / "design" / f"{name}.md").write_text(text)
    return root


def test_design_system_is_split_into_small_files():
    split = section(read(GUIDE), "One short file")
    assert "20,000 characters" in split and "12,000" in split
    for name in ("actions.md", "forms.md", "navigation.md", "messages.md"):
        assert name in split
    assert "scripts/join_design.py" in read(GUIDE)


def test_join_puts_every_component_in_the_checked_text(tmp_path):
    root = _system(tmp_path, MAIN + "docs/design/forms.md", actions=PART, forms=PART.replace("button:", "field:"))
    joined, components, parts, _ = join_design.join(root)
    front, prose = join_design.split_front(joined, "joined")
    assert components == ["button", "field"] and len(parts) == 2
    assert "primary:" in front and front.count("components:") == 1 and front.endswith('  field:\n    textColor: "{colors.primary}"')
    assert "## Components" in prose


def test_join_leaves_out_other_design_documents_and_says_so(tmp_path):
    root = _system(tmp_path, actions=PART, checkout="# An older screen spec\n")
    assert join_design.join(root)[3] == ["docs/design/checkout.md"]


FORMS = MAIN + "docs/design/forms.md"


@pytest.mark.parametrize("main, parts, message", [
    (MAIN, {"actions": PART, "forms": PART}, "does not name docs/design/forms.md"),
    (FORMS, {"actions": PART, "forms": PART}, "button is defined in both"),
    (FORMS, {"actions": PART}, "docs/design/forms.md, which is not a part file"),
    (MAIN + "docs/design/data/table.md", {"actions": PART}, "docs/design/data/table.md, which is not a part file"),
    (MAIN.replace("docs/design/", ""), {}, "names no part files by path"),
    (MAIN, {"actions": "### Button\n"}, "does not start with a block"),
    (MAIN, {"actions": "components:\n" + PART}, "does not start with a block"),
    (MAIN.replace("---\n\n##", "components:\n  a:\n---\n\n##"), {"actions": PART}, "holds component values"),
    # Both of these hid the next file's components from the checker, which then passed.
    (MAIN, {"actions": PART.replace("---\n\n###", "sizes:\n  s: 4px\n---\n\n###")}, "may hold only components:"),
    (MAIN, {"actions": PART.replace("  button:\n    text", "    button:\n      text")}, "exactly two spaces"),
])
def test_join_stops_on_a_broken_split(tmp_path, main, parts, message):
    root = _system(tmp_path, main, **parts) if parts else tmp_path
    (root / "DESIGN.md").write_text(main)
    with pytest.raises(ValueError, match=re.escape(message)):
        join_design.join(root)


def test_finish_and_lock_ask_for_the_same_states():
    states = "normal, hover, focus, pressed, disabled, loading, empty, error and success"
    assert states in read(GUIDE) and states in read("references/mockups.md")


def test_screen_specs_stay_apart_from_the_part_files():
    assert "docs/design/screens/" in section(read(GUIDE), "Hand over")

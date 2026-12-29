"""The autopilot pages for users: they name every way to call the command, and other tools do not get the skill."""

import re

import pytest

from conftest import REPO_ROOT

SKILL = (REPO_ROOT / "plugins/firstwright/skills/autopilot/SKILL.md").read_text(encoding="utf-8")
GUIDE = (REPO_ROOT / "docs/autopilot.md").read_text(encoding="utf-8")
WAYS = re.search(r'^argument-hint: "\[(.+)\]"$', SKILL, re.MULTILINE)[1].split(" | ")


@pytest.mark.parametrize("way", WAYS)
def test_the_guide_names_every_way_to_call_it(way):
    assert f"| `/firstwright:autopilot {way}` |" in GUIDE


@pytest.mark.parametrize("page", ["README.md", "docs/configuration.md", "docs/guard.md", "docs/support.md"])
def test_the_other_pages_lead_to_the_guide(page):
    assert re.search(r"\]\((docs/)?autopilot\.md\)", (REPO_ROOT / page).read_text(encoding="utf-8"))


def test_setup_offers_the_stop_time():
    assert "`autopilot.stop_at`" in (REPO_ROOT / "plugins/firstwright/skills/setup/SKILL.md").read_text(encoding="utf-8")


def test_other_tools_do_not_get_the_skill():
    portable = REPO_ROOT / ".agents/skills"
    assert not (portable / "autopilot").exists()
    assert [path for path in portable.rglob("*.md") if "autopilot" in path.read_text(encoding="utf-8")] == []

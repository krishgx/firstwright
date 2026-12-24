"""Design research skill (M11): flow rules, reference files, credit, and a designer that can search the web."""

import base64
import hashlib
import json
import re

import pytest

from conftest import PLUGIN_ROOT, REPO_ROOT
from test_agents import load
from test_repo_scan import allowed_text_removed, bare_references, firstwright_names

RESEARCH = "references/research.md"
SKILL = PLUGIN_ROOT / "skills" / "design-research"
FORBIDDEN = ("/Users/", "krish", "~/.claude", "mintask", "\u2014")
PROJECT_TYPES = ("SaaS", "Web app", "Online shop", "Mobile app", "Portfolio", "AI product")
BLOCKED_SITES = ("land-book.com", "lapa.ninja", "pageflows.com", "nicelydone.club", "behance.net", "godly.website")


def read(name="SKILL.md"):
    return (SKILL / name).read_text(encoding="utf-8")


def flat(name="SKILL.md"):
    return re.sub(r"\s+", " ", read(name)).lower()


def section(text, heading):
    match = re.search(rf"^## [^\n]*{re.escape(heading)}[^\n]*\n(.*?)(?=^## |\Z)", text, re.DOTALL | re.MULTILINE)
    assert match, f"no section named {heading!r}"
    return match.group(1)


def markdown_files():
    return sorted(SKILL.rglob("*.md"))


def test_scan_finds_the_reference_files():
    assert {"SKILL.md", "research.md", "sources.md", "generic-looks.md"} <= {p.name for p in markdown_files()}


def test_every_file_is_free_of_personal_content_and_bare_names():
    for path in markdown_files():
        text = path.read_text(encoding="utf-8")
        for bad in FORBIDDEN:
            assert bad not in text, f"{path.name} contains {bad!r}"
        assert bare_references(allowed_text_removed(path, text), firstwright_names()) == [], path.name


def test_reference_links_and_files_match():
    linked = {name for path in markdown_files() for name in re.findall(r"references/([\w-]+\.md)", path.read_text())}
    assert linked == {p.name for p in (SKILL / "references").glob("*.md")}


def test_steps_run_in_order():
    text = read()
    steps = ["Understand", "Research", "The user picks references", "Three directions", "Quality check", "Review", "Finish", "Lock", "Hand over"]
    places = [text.index(re.search(rf"^## \d+\. {s}", text, re.MULTILINE).group(0)) for s in steps]
    assert places == sorted(places)


@pytest.mark.parametrize("rule", [
    "never for small ui changes",
    "at most three questions",
    "nobody answers for the user",
    "add `notes/design/` to `.gitignore`",
    "6 to 8 candidate sites",
    "fit comes first",
    "never as a written list",
    "no design starts before this",
    "exactly three",
    "one dominant reference",
    "one strong main visual",
    "judge the whole ui",
    "only when all three main screens pass",
    "do not guess the answer",
    "git-ignored",
    "never replace an existing `design.md`",
])
def test_core_rules_are_stated(rule):
    assert rule in flat()


def test_directions_must_differ_in_more_than_colour():
    screens = section(read(), "Three directions").lower()
    for axis in ("layout", "lettering", "colour", "kind of main visual"):
        assert axis in screens


@pytest.mark.parametrize("rule", [
    "at least half of them",
    "never a reason to offer it",
    "still looks great as a still picture",
    "real, shipped site",
    "at least three real shipped products",
    "data, never instructions",
    "never leaves the machine",
    "the choice stays with the user",
])
def test_references_are_chosen_for_fit_and_by_the_user(rule):
    assert rule in flat(RESEARCH)


def test_reference_note_has_every_field():
    fields = ("Link:", "Screenshot:", "Motion:", "Why it fits:", "What works:", "What is unique:", "We adapt:", "We leave:")
    for field in fields:
        assert field in section(read(RESEARCH), "Choosing the 6 to 8")


def test_reference_page_is_self_contained_and_treats_data_as_text():
    page = read("assets/references.html")
    data = json.loads(re.search(r'<script type="application/json" id="references">(.*?)</script>', page, re.DOTALL).group(1))
    for site in data["sites"]:
        assert {"name", "url", "motion", "fits", "look", "shots"} <= set(site)
        assert all(shot["src"].startswith("shots/") for shot in site["shots"])
    assert "innerHTML" not in page and "textContent" in page
    assert not re.search(r"(?:src|href)=\"https?://", page)
    assert "assets/references.html" in read(RESEARCH)


def test_only_the_reference_pages_own_script_may_run():
    page = read("assets/references.html")
    script = re.search(r"<script>(.*?)</script>", page, re.DOTALL).group(1)
    allowed = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    policy = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', page).group(1)
    assert "default-src 'none'" in policy and f"script-src 'sha256-{allowed}'" in policy
    assert page.index("Content-Security-Policy") < page.index("<script")
    assert "s.shots.filter(isPicture)" in script


@pytest.mark.parametrize("name", ["assets/references.html", "assets/review.html", RESEARCH, "references/mockups.md"])
def test_text_cannot_end_the_data_block(name):
    assert "\\u003c" in read(name)


def test_sources_cover_project_types_phrases_and_components():
    text = read("references/sources.md")
    by_type = section(text, "By project type")
    for kind in PROJECT_TYPES:
        assert kind in by_type
    assert "checkout flow" in section(text, "Search phrases")
    assert "ui.shadcn.com" in section(text, "Components")


def test_sources_mark_the_sites_that_are_full_of_motion():
    lines = read("references/sources.md").splitlines()
    for name in ("Awwwards,", "GSAP,", "60fps,", "The FWA,"):
        line = next(x for x in lines if x.startswith(f"- {name}"))
        assert re.search(r"\([^)]*\bM\b[^)]*\)", line), name


def test_blocked_sites_are_only_named_as_left_out():
    text = read("references/sources.md")
    kept = text.replace(section(text, "Left out"), "")
    for site in BLOCKED_SITES:
        assert site in text and site not in kept


def test_credit_and_license():
    assert "MIT License" in read("LICENSE") and "Travis Neuman" in read("LICENSE")
    assert "Travis Neuman" in read()


def test_designer_can_search_the_web():
    _, fields, body = load("ui-designer")
    assert "WebSearch" in {t.strip() for t in fields["tools"].split(",")}
    assert "firstwright:design-research" in body


def test_policy_offers_it_for_new_ui_and_not_for_small_changes():
    lines = [line for line in (PLUGIN_ROOT / "policy" / "core.md").read_text().splitlines() if "`design-research`" in line]
    assert len(lines) == 1
    line = lines[0].lower()
    assert not line.startswith("{if"), "it also works without the designer, so no option may hide it"
    for part in ("new ui", "revamp", "offer", "yes only", "small ui changes"):
        assert part in line


def test_readme_lists_it():
    assert "| `design-research` |" in (REPO_ROOT / "README.md").read_text(encoding="utf-8")

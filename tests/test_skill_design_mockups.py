"""Design research skill, mockup rounds (M11-2): the mockup guide and the ready-made review page."""

import json
import re
import subprocess
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import pytest

from test_skill_design_research import SKILL, flat, read, section

GUIDE = "references/mockups.md"
NATIVE = "references/native-apps.md"


def review_page():
    return (SKILL / "assets" / "review.html").read_text(encoding="utf-8")


def review_data():
    match = re.search(r'<script type="application/json" id="directions">(.*?)</script>', review_page(), re.DOTALL)
    assert match, "review page has no directions block"
    return json.loads(match.group(1))


@pytest.mark.parametrize("rule", [
    "one designer builds all three",
    "enough to judge the whole ui",
    "two stages, two runs",
    "no hero",
    "only the picture shows how good it has to be",
    "the user's picks decide the direction",
    "use one design skill",
    "1280",
    "375",
    "real product text",
    "placeholder",
    "at most 10 words",
    "good standing still",
    "with another logo",
    "before the user sees",
])
def test_guide_states_the_mockup_rules(rule):
    assert rule in flat(GUIDE)


def test_the_two_checks_stay_separate():
    check = section(read(GUIDE), "Check before the user sees it").lower()
    assert "**does it work?**" in check and "**is it beautiful?**" in check
    assert "dominant reference" in check and "same size" in check


def test_main_visual_starts_from_the_real_product():
    visual = section(read(GUIDE), "The main visual")
    order = ["The real product at work", "The project's own photos", "drawn in code", "licence allows it", "Lettering"]
    places = [visual.index(part) for part in order]
    assert places == sorted(places)


def test_inner_screens_and_kits_wait_for_stage_two():
    stage_two = section(read(GUIDE), "Stage 2").lower()
    for part in ("inner.html", "parts.html", "colours", "lettering", "buttons", "menu", "tabs", "form fields", "card or table", "popup", "library"):
        assert part in stage_two
    stage_one = section(read(GUIDE), "Stage 1")
    assert "home.html" in stage_one and "inner.html" not in stage_one and "parts.html" not in stage_one


def test_only_the_chosen_direction_is_finished_with_motion_and_every_state():
    finish = section(read(GUIDE), "Finish the chosen one").lower()
    for part in ("only the chosen direction", "chooses early", "its own designer run", "the inner screen", "motion last", "error", "empty", "loading"):
        assert part in finish


def test_taste_is_saved_only_after_a_yes():
    review = flat(GUIDE)
    assert "taste.md" in review and "save only after a yes" in review


def test_review_offers_all_four_answers_and_logs_them():
    review = section(read(GUIDE), "Review with the user").lower()
    for answer in ("pick", "mix", "adjust", "reject all"):
        assert f"**{answer}" in review
    assert "decisions.md" in review and "new references" in review


def test_private_pictures_never_reach_the_published_copy():
    publish = section(read(GUIDE), "Show it").lower()
    assert "only the round folder" in publish and "shots/" in publish and "private" in publish
    assert "only after the user's yes" in publish and "files/" in publish


def test_main_file_hands_the_mockup_steps_to_the_guide():
    assert GUIDE in read() and "assets/review.html" in read(GUIDE)


def test_review_page_has_exactly_three_directions_with_reasons_and_links():
    directions = review_data()["directions"]
    assert [d["key"] for d in directions] == ["a", "b", "c"]
    for d in directions:
        assert {"name", "idea", "why", "risk", "references"} <= set(d)
        assert all(r["url"].startswith("https://") for r in d["references"])


def test_review_page_is_self_contained_and_treats_data_as_text():
    page = review_page()
    assert "innerHTML" not in page and "textContent" in page
    assert not re.search(r"(?:src|href)=\"https?://", page)
    assert 'name="viewport"' in page and "\u2014" not in page


def test_an_empty_switch_group_takes_no_space():
    assert "fieldset:not(:has(button)) { display: none; }" in review_page()


# --- native mobile apps (M11-7) -------------------------------------------------


@pytest.mark.parametrize("rule", [
    "at least one of the 6 to 8 candidates is the platform's own guidance",
    "a home screen is not a landing page",
    "44 x 44",
    "48 x 48",
    "3 to 5 places",
    "floats above the content",
    "no hover",
    "under the camera area",
    "never copy apple's fonts or symbols",
    "the user still picks the look",
])
def test_native_guide_states_the_platform_rules(rule):
    assert rule in flat(NATIVE)


def test_native_directions_show_a_home_and_an_inner_screen():
    shown = section(read(NATIVE), "What each direction shows")
    for page in ("home.html", "inner.html", "parts.html"):
        assert f"`{page}`" in shown


def test_every_step_that_differs_points_to_the_native_guide():
    assert "PLATFORM: web | iPhone | Android" in read()
    for name in ("SKILL.md", GUIDE, "references/research.md", "references/design-system.md"):
        assert NATIVE in read(name), name


def test_review_page_knows_the_sizes_the_native_guide_names():
    assert review_data()["sizes"] == ["desktop", "phone"]
    page, guide = review_page(), read(NATIVE)
    for key, width, height in (("iphone", 402, 874), ("android", 412, 915)):
        assert f"{key}: [{width}, {height}, " in page
        assert f"{width} x {height}" in guide and f'["{key}"]' in guide


# --- after the full phone app test (M11-8) ----------------------------------------


@pytest.mark.parametrize("rule", [
    "print, signs and objects still help",
    "colours are counted from the picture",
    'motion is "not seen"',
    "take a screenshot of the element",
    "camera cut-out",
    "never touches the gesture line",
    "may sit right above the bar",
    "keeps the tab bar",
    "the kit is a sheet, not a screen",
    "do not apply",
    "very large figures may stay",
])
def test_native_guide_covers_what_the_phone_test_missed(rule):
    assert rule in flat(NATIVE)


@pytest.mark.parametrize("rule", [
    "in its hardest case",
    "used, expired, empty or no network",
    "a code to scan",
    "at most half of what it has on the main screen",
    "open the main screen again afterwards",
    "as fixed pictures",
    "look at all three side by side",
    "in the round folder they would be published",
    "do not count for mockups",
])
def test_mockup_guide_covers_what_the_phone_test_missed(rule):
    assert rule in flat(GUIDE)


def test_the_platform_is_asked_when_nothing_says_it():
    understand = re.sub(r"\s+", " ", section(read(), "Understand"))
    order = ["own words decide first", "then the project", "a website, or an app people install?", "Never assume one"]
    places = [understand.index(part) for part in order]
    assert places == sorted(places)


def test_pick_page_can_show_phone_screens_large():
    page = read("assets/references.html")
    assert '"screens": "wide"' in page and 'data.screens === "phone"' in page and '"not seen":' in page
    assert '`"screens"` to `"phone"`' in read("references/research.md")
    assert "not seen" in section(read("references/research.md"), "Choosing the 6 to 8")


def test_check_page_runs_only_pages_below_its_folder():
    page = read("assets/check.html")
    pattern = re.search(r"isLocal = \(p\) => /(.*?\$)/\.test\(p\)", page).group(1)
    for good in ("shots/a.png", "round-1/a/home.html"):
        assert re.search(pattern, good)
    for bad in ("https://example.com/a.png", "//example.com/a.png", "/etc/hosts", "javascript:x"):
        assert not re.search(pattern, bad)
    assert '!p.includes("..")' in page
    assert 'list("pages").filter(isLocal)' in page and 'list("pictures").filter(isPicture)' in page
    assert "innerHTML" not in page and "textContent" in page and "\u2014" not in page
    assert not re.search(r"(?:src|href)=\"https?://", page)


def test_pick_page_never_cuts_a_tall_phone_screen():
    assert ".phones .main { aspect-ratio: auto;" in read("assets/references.html")


def test_native_guide_finds_apps_in_both_stores():
    research = section(read(NATIVE), "Research")
    for part in ("itunes.apple.com/search", "play.google.com/store/search", "1206x2622bb.png", "=w1440", "check.html?crop="):
        assert part in research


@pytest.fixture
def design_server(tmp_path):
    """The real command on a free port, with one picture to ask for."""
    (tmp_path / "a.png").write_bytes(b"x" * 200_000)
    command = [sys.executable, str(SKILL / "scripts" / "serve.py"), str(tmp_path), "0"]
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as process:
        yield process.stdout.readline().strip()
        process.terminate()


def test_server_drops_nothing_when_a_page_asks_for_many_pictures(design_server):
    assert design_server.startswith("http://127.0.0.1:")

    def ask(_):
        with urllib.request.urlopen(design_server + "a.png", timeout=10) as answer:
            return len(answer.read()), answer.headers["Cache-Control"]

    with ThreadPoolExecutor(40) as pool:
        assert set(pool.map(ask, range(200))) == {(200_000, "no-store")}


def test_server_refuses_a_missing_folder(tmp_path):
    command = [sys.executable, str(SKILL / "scripts" / "serve.py"), str(tmp_path / "none"), "0"]
    result = subprocess.run(command, capture_output=True, text=True, timeout=20, check=False)
    assert result.returncode == 2 and result.stderr.startswith("error: ")


def test_guides_start_our_own_server():
    assert "scripts/serve.py" in read("references/research.md")
    assert "-m http.server" not in read("references/research.md") + read(GUIDE)


def test_guides_say_how_to_use_the_check_page():
    for name in (GUIDE, NATIVE, "references/research.md"):
        assert "check.html?" in read(name), name
    assert "`assets/check.html`" in read(GUIDE)


@pytest.mark.parametrize("rule", [
    "64 high above the gesture line",
    "a pill of 56 x 32",
    "on inner screens an arrow",
    "means back or menu",
    "never just stretched",
    "do the same with the inner screens and the kit",
])
def test_native_guide_covers_the_second_platform(rule):
    assert rule in flat(NATIVE)


def test_review_page_shows_both_phones_of_one_direction():
    page = review_page()
    assert "shown.length === 1 && native ? versions(state.screen) : [state.screen]" in page
    assert "sizes[stage.dataset.size]" in page


def test_check_page_picks_the_android_size_and_says_when_it_is_ready():
    page = read("assets/check.html")
    assert r'/-android\.html$/.test(path) ? "412x915" : "402x874"' in page
    assert '<p id="state">' in page and 'getElementById("state").textContent = "ready"' in page

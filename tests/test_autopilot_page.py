"""The morning page: what it says, in which order, that nothing in it runs or loads, and when it opens."""
# ruff: noqa: F811 - the fixtures come from the other autopilot tests

import json
import sys
from html.parser import HTMLParser

import pytest

from conftest import SCRIPTS_DIR
from test_autopilot import (  # noqa: F401
    DAY,
    NOW,
    call,
    change,
    ended,
    git,
    home,
    night,
    plan,
    read,
    repo,
    save,
    sealed,
    ticket,
)
from test_autopilot_finish import begin, proof, review, work  # noqa: F401
from test_autopilot_next import board, clock  # noqa: F401
from test_autopilot_report import tree  # noqa: F401

sys.path.insert(0, str(SCRIPTS_DIR))

import autopilot_page
import autopilot_run

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 40


@pytest.fixture
def seen(repo):
    return lambda: autopilot_page.look(autopilot_run.Project(repo), read(repo), NOW + 60)


@pytest.fixture
def html(repo, call):
    """The page as `report` writes it."""

    def make():
        assert call("report")[0] == 0
        return (home(repo) / DAY / "report.html").read_text(encoding="utf-8")

    return make


def finish(tree, call, clock, ref="a", *more, text="one\n"):
    work(tree, text)
    review(agent=f"r{ref}")
    assert call("finish", ref, *more)[0] == 0
    clock.now += 60
    call("next")


def over(repo, state="ended"):
    change(repo, state=state, **{state: NOW + 60}, reason="the user asked for it")


class Page(HTMLParser):
    """The text of each section, all tags, and whether every tag is closed."""

    def __init__(self, text):
        super().__init__()
        self.open, self.tags, self.parts, self.title, self.in_title = [], [], {"": ""}, "", False
        self.feed(text)
        assert not self.open

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag not in ("meta", "img", "link"):
            self.open.append(tag)

    def handle_endtag(self, tag):
        assert self.open.pop() == tag

    def handle_data(self, data):
        if self.open and self.open[-1] == "h2":
            self.title = data
            self.parts[data] = ""
        elif "style" not in self.open:
            self.parts[self.title] += data


def test_the_page_starts_with_what_needs_the_user(repo, tree, call, clock, html):
    finish(tree, call, clock, "a", "--summary", "Nobody sees\nold bills", "--as", "fix")
    call("note", "todo", "Drop the old index", "--more", "Else it fails.", "--run", "db.drop()")
    call("note", "try", "Open the file in Excel")
    call("note", "weak", "Search is narrow on a phone", "--more", "The sidebar covers it.")
    call("park", "b", "--question", "Blue or red?")
    over(repo)
    page = Page(html())
    assert [name for name in page.parts if name] == ["Needs you", "Finished", "Went wrong", "Still open"]
    needs = page.parts["Needs you"]
    assert [needs.index(text) for text in ("Merge the night", "Blue or red?", "Drop the old index", "db.drop()", "Open the file in Excel")] == sorted(needs.index(text) for text in ("Merge the night", "Blue or red?", "Drop the old index", "db.drop()", "Open the file in Excel"))
    assert "Search is narrow on a phone" in page.parts["Went wrong"] and "the user asked for it" in page.parts["Went wrong"]
    assert "Bugs fixed" in page.parts["Finished"] and "Nobody sees old bills" in page.parts["Finished"] and page.parts["Finished"].index("Nobody sees") < page.parts["Finished"].index("Title of a")
    assert "Waits for b" in page.parts["Still open"] and "Not started" in page.parts["Still open"]
    assert "1 of 4 tickets is finished. 4 things need you." in page.parts[""]


def test_only_important_notes_are_open(tree, call, html, repo):
    for number in range(5):
        call("note", "found", f"Finding {number}", *(["--top"] if number else []))
    over(repo)
    text = html()
    before, _, folded = text[text.index("<h2>Worth doing next"):].partition("<details class=\"rest\"")
    assert [n for n in range(5) if f"Finding {n}" in before] == [1, 2, 3] and [n for n in range(5) if f"Finding {n}" in folded] == [0, 4]
    assert "2 smaller findings" in folded


def test_nothing_in_the_page_runs_or_loads(repo, tree, call, clock, html, tmp_path):
    evil = '<script>alert(1)</script><img src=x onerror=alert(1)>"\''
    (tmp_path / "a.png").write_bytes(PNG)
    assert call("picture", str(tmp_path / "a.png"), "--caption", evil)[0] == 0
    for kind in ("choice", "todo", "weak", "found", "untested", "try"):
        assert call("note", kind, evil, "--more", evil, "--run", evil, "--top")[0] == 0
    finish(tree, call, clock, "a", "--summary", evil)
    call("park", "b", "--question", evil)
    over(repo)
    page = Page(html())
    assert not [tag for tag, _ in page.tags if tag in ("script", "iframe")]
    assert all(attrs["rel"] == "icon" and attrs["href"].startswith("data:image/webp;base64,") for tag, attrs in page.tags if tag == "link")
    assert all(attrs["src"].startswith(("data:image/png;base64,", "data:image/webp;base64,")) for tag, attrs in page.tags if tag == "img")
    assert not [name for _, attrs in page.tags for name in attrs if name.startswith("on")]
    assert next(attrs["content"] for tag, attrs in page.tags if attrs.get("http-equiv")).startswith("default-src 'none'")


def test_pictures_belong_to_finished_tickets(repo, tree, call, clock, tmp_path, seen):
    (tmp_path / "a.PNG").write_bytes(PNG)
    for caption in ("first", "second", "third"):
        assert call("picture", str(tmp_path / "a.PNG"), "--caption", caption)[0] == 0
    finish(tree, call, clock)
    call("picture", str(tmp_path / "a.PNG"), "--caption", "of b")
    call("park", "b", "--question", "Why?")
    assert [caption for caption, _ in seen()["pictures"]] == ["second", "third"]
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    (tmp_path / "big.png").write_bytes(b"0" * (autopilot_page.LARGEST + 1))
    assert "is no picture" in call("picture", str(tmp_path / "a.txt"), "--caption", "x")[2] or "no ticket" in call("picture", str(tmp_path / "a.txt"), "--caption", "x")[2]


def test_a_picture_is_checked(tree, call, tmp_path):
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    (tmp_path / "big.png").write_bytes(b"0" * (autopilot_page.LARGEST + 1))
    assert "is no picture" in call("picture", str(tmp_path / "a.txt"), "--caption", "x")[2]
    assert "is no picture" in call("picture", str(tmp_path / "gone.png"), "--caption", "x")[2]
    assert "larger than 3 MB" in call("picture", str(tmp_path / "big.png"), "--caption", "x")[2]


def test_the_merge_is_asked_until_it_is_done(repo, tree, call, clock, seen):
    finish(tree, call, clock)
    over(repo)
    assert seen()["needs"][0]["text"] == "Merge the night's work?" and "uncommitted" not in seen()["needs"][0]["more"]
    changed = git(repo, "diff", "--name-only", read(repo)["base"], read(repo)["last"]).splitlines()[0]
    (repo / changed).write_text("mine\n", encoding="utf-8")
    git(repo, "add", "-N", changed)
    assert f"uncommitted work in {changed}" in seen()["needs"][0]["more"]
    git(repo, "rm", "-q", "--cached", changed)
    (repo / changed).unlink()
    git(repo, "merge", "-q", read(repo)["branch"])
    git(repo, "worktree", "remove", "--force", str(tree))
    git(repo, "branch", "-D", read(repo)["branch"])
    assert not [item for item in seen()["needs"] if "Merge" in item["text"]] and "merged into your checkout" in seen()["where"]
    assert not [item for item in seen()["wrong"] if "not where" in item["text"]]


def test_a_ticket_that_was_sent_back_is_named(repo, tree, call, clock, seen):
    work(tree, "bad\n")
    review("DO NOT SHIP", agent="r1")
    clock.now += 60
    work(tree, "good\n")
    review(agent="r2")
    assert call("finish", "a")[0] == 0
    assert seen()["back"] == [("a", 1)]


def test_a_night_without_anything(repo, tree, html, seen):
    change(repo, state="stopped", stopped=NOW, reason="")
    page = Page(html())
    assert "Nothing is finished. Nothing needs you." in page.parts[""] and "Nothing. Enjoy your coffee." in page.parts["Needs you"] and "Not started" in page.parts["Still open"]
    assert "ended before everything was built" in page.parts["Went wrong"]


def test_tickets_that_were_not_planned_are_folded(repo, tree, html, seen):
    later = [
        {"ref": "x", "title": "Reminders", "group": "decision", "reason": "It is open.", "question": "By mail or in the app?"},
        {"ref": "y", "title": "Live data", "group": "not_tonight", "reason": "It changes live data."},
        {"ref": "z", "title": "Old plan", "group": "decision", "reason": "No question yet."},
    ]
    change(repo, later=later, tickets=[])
    over(repo)
    assert seen()["needs"] == [{"kind": "Decide", "text": "By mail or in the app?", "more": "x, Reminders. It is open."}, {"kind": "Decide", "text": "Old plan", "more": "No question yet."}]
    before, _, folded = html().partition('id="left"')[2].partition("<details")
    assert "Everything that was planned is built." in before and "Live data" not in before
    assert "3 tickets were not planned for this night" in folded and "Live data: It changes live data." in folded and "Reminders: waits for your answer above." in folded


def test_the_page_opens_once_the_night_is_over(repo, tree, call, monkeypatch):
    opened = []
    monkeypatch.delenv("FIRSTWRIGHT_OPEN_REPORT")
    monkeypatch.setattr(autopilot_page, "MAC", True)
    monkeypatch.setattr(autopilot_page, "launch", opened.append)
    call("report")
    assert not opened, "the night is still on"
    over(repo)
    call("report")
    assert opened == [["open", str(home(repo) / DAY / "report.html")]]
    (repo / ".firstwright" / "firstwright.conf").write_text("[autopilot]\nopen_report = no\n", encoding="utf-8")
    call("report")
    assert len(opened) == 1


def test_notes_keep_only_what_was_given(repo, tree, call):
    call("note", "choice", "Blue")
    call("note", "todo", "Restart it", "--run", "npm start", "--top")
    lines = [json.loads(line) for line in (home(repo) / DAY / "notes.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [{k: v for k, v in line.items() if k != "time"} for line in lines] == [{"kind": "choice", "text": "Blue", "ticket": "a"}, {"kind": "todo", "text": "Restart it", "ticket": "a", "run": "npm start", "top": True}]


def test_no_ticket_finishes_without_a_sentence_for_the_user(tree, call):
    work(tree)
    review()
    code, out, err = call("finish", "a", "--summary", " ")
    assert code == 1 and "one short sentence" in err and "running:" not in out


def test_finished_work_that_is_gone_is_said(repo, tree, call, clock, seen):
    finish(tree, call, clock)
    over(repo)
    git(repo, "worktree", "remove", "--force", str(tree))
    git(repo, "branch", "-D", read(repo)["branch"])
    assert "is gone" in next(item["more"] for item in seen()["wrong"] if "not where" in item["text"])


def test_only_the_first_question_and_problem_are_open(repo, tree, call, clock, html):
    finish(tree, call, clock)
    call("park", "b", "--question", "Blue or red?")
    call("note", "weak", "Search is slow", "--more", "Two seconds.")
    over(repo)
    drops = [attrs for tag, attrs in Page(html()).tags if tag == "details"]
    assert [[("open" in attrs) for attrs in drops if attrs.get("name") == group] for group in ("need", "problem", "ticket")] == [[True, False], [True, False, False], [False]]


def test_the_verdict_comes_from_the_facts():
    done, weak, other = [{"title": "x"}], [{"text": "slow"}], [{"text": "slow"}, {"text": "gone"}]
    given = ((True, done, [], [], []), (False, [], [], [], []), (False, done, [1], [], []), (False, done, [], other, weak), (False, done, [], weak, weak), (False, done, [], [], []))
    assert [autopilot_page.verdict(*facts) for facts in given] == [
        ("care", "clock", ""), ("bad", "alert", ""), ("care", "clock", ""), ("bad", "alert", ", but something went wrong"), ("care", "done", ", with 1 weak spot"), ("good", "done", ""),
    ]


def test_the_summary_is_the_last_one_that_the_session_wrote(repo, tree, call, clock, html, seen):
    finish(tree, call, clock, "a", "--summary", "Nobody sees old bills", "--as", "fix")
    assert seen()["summary"] == ("Nobody sees old bills.", "") and seen()["counts"] == [("fix", "1 fixed")]
    call("note", "summary", "First try.")
    call("note", "summary", "Old bills are\nprivate now.", "--more", "They were open to everybody.")
    over(repo)
    said = "Old bills are private now. They were open to everybody."
    top = Page(html()).parts[""]
    assert "1 of 4 tickets is finished." in top and "Old bills are private now.They were open to everybody." in top
    assert said in call("report")[1] and said in (home(repo) / DAY / "report.md").read_text(encoding="utf-8").split("##")[0]


def test_a_night_without_a_written_summary_gets_one():
    done = [{"title": f"Title {n}", "summary": f"Better {n}."} for n in range(5)]
    assert autopilot_page.sum_up(done) == ("Better 0.", "Better 1. Better 2. There are 2 more under Finished.")
    assert autopilot_page.sum_up([]) == ("There is nothing new to look at.", "")


def test_lines_of_code_look_like_on_github():
    def blocks(added, removed):
        text = autopilot_page.diff(added, removed, blocks=True)
        return text.count('class="p"'), text.count('class="m"'), text.count("<i></i>")

    assert '<span class="plus">+2,154</span><span class="minus">&minus;91</span>' in autopilot_page.diff(2154, 91)
    assert [blocks(*size) for size in ((2154, 91), (10, 0), (0, 10), (0, 0), (1, 900), (50, 50))] == [(4, 1, 0), (5, 0, 0), (0, 5, 0), (0, 0, 5), (1, 4, 0), (2, 2, 1)]


def test_the_numbers_come_from_git_and_the_reviews(repo, tree, call, clock, seen):
    finish(tree, call, clock, text="one\ntwo\n")
    over(repo)
    files, added, removed = seen()["sizes"]["a"]
    assert files >= 1 and added >= 1 and removed == 0 and seen()["reviews"] == 1

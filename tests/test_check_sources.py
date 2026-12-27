"""Tests for scripts/check_sources.py. No test asks a real site: answers are made up or come from a local server."""

import importlib.util
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from conftest import REPO_ROOT

SCRIPT = REPO_ROOT / "scripts" / "check_sources.py"


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("check_sources", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_sources"] = module
    spec.loader.exec_module(module)
    yield module
    del sys.modules["check_sources"]


@pytest.fixture(autouse=True)
def not_in_ci(monkeypatch):
    monkeypatch.delenv("CI", raising=False)


@pytest.fixture
def server():
    """A site with one page for each kind of answer."""

    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            code = int(self.path.split("/")[1])
            self.send_response(code)
            if code in (301, 308):
                self.send_header("Location", "/200/new")
            self.end_headers()
            self.wfile.write(b"<html><title>A &amp; B\x1b[31m\n  site</title>")

        def log_message(self, *args):
            pass

    site = HTTPServer(("127.0.0.1", 0), Site)
    threading.Thread(target=site.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{site.server_port}"
    site.shutdown()
    site.server_close()


def source(tool, address="example.com", marks=""):
    return tool.Source("Example", address, frozenset(marks))


# --- the list -----------------------------------------------------------------


def test_reads_names_addresses_and_marks(tool):
    text = """## Whole sites
- Saaspo, saaspo.com (B), and SaaS Landing Page, saaslandingpage.com: see other.com too.
- Apple, developer.apple.com/design (B); Fluent, fluent2.microsoft.design (B)
- GSAP, gsap.com, and its showcase, gsap.com/showcase (M): motion.
- 21st.dev
## Left out
- Block agents: land-book.com
- gone.example
"""
    assert [(s.name, s.address, "".join(sorted(s.marks))) for s in tool.read_sources(text)] == [
        ("Saaspo", "saaspo.com", "B"),
        ("SaaS Landing Page", "saaslandingpage.com", ""),
        ("Apple", "developer.apple.com/design", "B"),
        ("Fluent", "fluent2.microsoft.design", "B"),
        ("GSAP", "gsap.com", ""),
        ("showcase", "gsap.com/showcase", "M"),
        ("21st.dev", "21st.dev", ""),
    ]


def test_no_bullet_of_the_real_list_is_missed(tool):
    text = tool.SOURCES.read_text(encoding="utf-8")
    checked = re.sub(r"^## Left out\n.*?(?=^## |\Z)", "", text, flags=re.DOTALL | re.MULTILINE)
    addresses = {s.address for s in tool.read_sources(text)}
    for line in checked.splitlines():
        if line.startswith("- ") and re.search(r"\w\.[a-z]{2,}", line):
            assert any(a in line for a in addresses), line
    assert len(addresses) > 50 and "land-book.com" not in addresses


# --- judging ------------------------------------------------------------------


@pytest.mark.parametrize(("address", "marks", "status", "final", "state"), [
    ("example.com", "", 200, "https://www.example.com/en", "open"),
    ("example.com/Docs", "", 200, "https://example.com/docs/", "open"),
    ("example.com", "", 200, "https://other.com/", "moved"),
    ("example.com/docs", "", 200, "https://example.com/", "moved"),
    ("example.com/docs", "", 200, "https://example.com/docs-old", "moved"),
    ("example.com", "", 403, "https://other.com/", "moved"),
    ("example.com", "B", 403, "https://example.com/", "blocked"),
    ("example.com", "", 404, "https://example.com/", "gone"),
    ("example.com", "", 503, "https://example.com/", "unclear"),
])
def test_judges_each_answer(tool, address, marks, status, final, state):
    result = tool.judge(source(tool, address, marks), tool.Answer(status, final))
    assert result.state == state
    if state == "moved":
        assert final in result.detail


def test_an_address_that_no_longer_exists_is_gone_and_a_timeout_is_not(tool):
    assert tool.judge(source(tool), tool.Answer(0, "", error="no name", unknown_host=True)).state == "gone"
    assert tool.judge(source(tool), tool.Answer(0, "", error="timed out")).state == "unclear"


def test_an_unclear_answer_gets_one_more_try(tool):
    answers = [tool.Answer(0, "", error="timed out"), tool.Answer(200, "https://example.com/", "Hello")]
    assert tool.check(source(tool), lambda url: answers.pop(0)).state == "open"
    assert answers == []


# --- asking -------------------------------------------------------------------


@pytest.mark.parametrize("code", [301, 308])
def test_follows_redirects_on_every_python(tool, server, code):
    answer = tool.fetch(f"{server}/{code}/old")
    assert (answer.status, answer.address) == (200, f"{server}/200/new")


def test_reads_the_title_without_control_characters(tool, server):
    assert tool.fetch(f"{server}/200/page").title == "A & B[31m site"


def test_reports_an_error_page_and_a_closed_door(tool, server):
    assert tool.fetch(f"{server}/404/page").status == 404
    closed = tool.fetch("http://127.0.0.1:1/")
    assert closed.status == 0 and closed.error and not closed.unknown_host


# --- command ------------------------------------------------------------------


def test_prints_every_source_and_says_which_need_a_look(tool, tmp_path, capsys):
    listed = tmp_path / "sources.md"
    listed.write_text("## Sites\n- One, one.com\n- Two, two.com (B)\n- Three, three.com\n", encoding="utf-8")
    answers = {
        "https://one.com": tool.Answer(200, "https://one.com/", "One"),
        "https://two.com": tool.Answer(403, "https://two.com/"),
        "https://three.com": tool.Answer(200, "https://new.com/"),
    }
    assert tool.main(["--file", str(listed)], ask=answers.get) == 1
    out = capsys.readouterr().out
    assert out.startswith("moved") and "now https://new.com/" in out and "expected, marked B" in out
    assert "3 sources: 1 open, 1 blocked, 1 moved. 1 to look at." in out
    del answers["https://three.com"]
    listed.write_text("## Sites\n- One, one.com\n- Two, two.com (B)\n", encoding="utf-8")
    assert tool.main(["--file", str(listed)], ask=answers.get) == 0


def test_no_connection_is_not_reported_as_dead_sources(tool, capsys):
    assert tool.main([], ask=lambda url: tool.Answer(0, url, error="no network", unknown_host=True)) == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "no network" in captured.err


def test_never_runs_in_ci(tool, monkeypatch, capsys):
    monkeypatch.setenv("CI", "true")
    assert tool.main([], ask=lambda url: pytest.fail("asked a site")) == 2
    assert "never runs in CI" in capsys.readouterr().err
    for workflow in (REPO_ROOT / ".github" / "workflows").glob("*.yml"):
        assert "check_sources" not in workflow.read_text(encoding="utf-8")


def test_a_missing_or_empty_list_is_an_error(tool, tmp_path, capsys):
    assert tool.main(["--file", str(tmp_path / "none.md")]) == 2
    (tmp_path / "empty.md").write_text("nothing\n", encoding="utf-8")
    assert tool.main(["--file", str(tmp_path / "empty.md")]) == 2
    assert capsys.readouterr().err.count("error: ") == 2

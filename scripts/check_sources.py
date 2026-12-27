#!/usr/bin/env python3
"""Check that the design sources listed in the design-research skill still open (on demand, never in CI).

  python3 scripts/check_sources.py [--file FILE]

It asks every listed address once, a second time when the answer is unclear, and prints one line for each:

open     It answers. Read the page title too: an expired address often shows another owner's page.
moved    It leads to another address, which is printed.
blocked  It refuses scripts. That is expected for a source marked B; open it in a real browser.
gone     The page or the whole address no longer exists.
unclear  It timed out or failed. Try again later, or open it in a browser.

The sites under "Left out" are not checked. Nothing is changed: edit the list by hand.
Exit codes: 0 nothing to look at; 1 at least one source needs a look; 2 it could not run.
"""

from __future__ import annotations

import argparse
import html
import http.client
import os
import re
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

REPO = Path(__file__).resolve().parent.parent
SOURCES = REPO / "plugins/firstwright/skills/design-research/references/sources.md"
SKIPPED_SECTION = "Left out"
TIMEOUT = 12  # seconds for one try
WORKERS = 16
PAGE_START = 65536  # bytes, enough to find the title
BLOCKED = {401, 403, 405, 406, 429, 451, 999}
GONE = {404, 410}
ORDER = ("gone", "moved", "unclear", "blocked", "open")

ADDRESS = r"(?:[A-Za-z0-9-]+\.)+[a-z]{2,}(?:/[\w./-]*)?"
ENTRY = re.compile(rf"(?:(?P<name>[^,;()]+), )?(?P<address>{ADDRESS})(?: \((?P<marks>[A-Z, ]+)\))?")


class Source(NamedTuple):
    name: str
    address: str
    marks: frozenset


class Answer(NamedTuple):
    status: int  # 0 when no page came back
    address: str  # where it ended, after redirects
    title: str = ""
    error: str = ""
    unknown_host: bool = False


class Result(NamedTuple):
    source: Source
    state: str
    detail: str


# --- the list -----------------------------------------------------------------


def read_sources(text):
    """Every address in the bullets. What follows the first colon is a comment."""
    found, section = [], ""
    for line in text.splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
        elif line.startswith("- ") and section != SKIPPED_SECTION:
            for match in ENTRY.finditer(line[2:].split(": ")[0]):
                name = re.sub(r"^\s*(?:and )?(?:its )?", "", match["name"] or match["address"])
                marks = frozenset(re.findall(r"[A-Z]", match["marks"] or ""))
                found.append(Source(name, match["address"], marks))
    return found


# --- asking -------------------------------------------------------------------


def page_title(start):
    match = re.search(r"<title[^>]*>(.*?)</title>", start, re.DOTALL | re.IGNORECASE)
    text = " ".join(html.unescape(match[1]).split()) if match else ""
    # The title is a stranger's text, so nothing in it may steer the terminal.
    return "".join(c for c in text if c.isprintable())[:70]


class Follow308(urllib.request.HTTPRedirectHandler):
    """Python before 3.11 stops at a 308, which means the same as a 307 here."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, 307 if code == 308 else code, msg, headers, newurl)

    http_error_308 = urllib.request.HTTPRedirectHandler.http_error_302


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; link-check)", "Accept": "text/html,*/*"})
    try:
        with urllib.request.build_opener(Follow308).open(request, timeout=TIMEOUT) as page:
            start = page.read(PAGE_START).decode("utf-8", "replace")
            return Answer(page.status, page.url, page_title(start))
    except urllib.error.HTTPError as error:
        with error:
            return Answer(error.code, error.url or url)
    except (OSError, http.client.HTTPException, ValueError) as error:
        reason = getattr(error, "reason", error)
        unknown = isinstance(reason, socket.gaierror) and reason.errno == socket.EAI_NONAME
        return Answer(0, url, error=str(reason) or type(reason).__name__, unknown_host=unknown)


# --- judging ------------------------------------------------------------------


def plain(url):
    """Host and path without what does not matter: https, www, a last slash, capitals in the host."""
    parts = urllib.parse.urlsplit(url if "://" in url else "https://" + url)
    host = (parts.hostname or "").lower()
    return host.removeprefix("www."), parts.path.rstrip("/")


def has_moved(listed, final):
    (old_host, old_path), (new_host, new_path) = plain(listed), plain(final)
    # A bare address may open on /en or /home. A listed page that lands elsewhere has moved.
    return old_host != new_host or (old_path != "" and not (new_path + "/").lower().startswith(old_path.lower() + "/"))


def judge(source, answer):
    if answer.unknown_host:
        return Result(source, "gone", "the address no longer exists")
    if answer.status in GONE:
        return Result(source, "gone", f"answer {answer.status}")
    if answer.status and has_moved(source.address, answer.address):
        return Result(source, "moved", f"now {answer.address}")
    if answer.status in BLOCKED:
        note = "expected, marked B" if "B" in source.marks else "not marked B"
        return Result(source, "blocked", f"answer {answer.status}, {note}")
    if 200 <= answer.status < 300:
        return Result(source, "open", answer.title)
    return Result(source, "unclear", answer.error or f"answer {answer.status}")


def check(source, ask=fetch):
    result = judge(source, ask("https://" + source.address))
    if result.state == "unclear":
        result = judge(source, ask("https://" + source.address))
    return result


def needs_a_look(result):
    return result.state not in ("open", "blocked") or (result.state == "blocked" and "B" not in result.source.marks)


# --- command ------------------------------------------------------------------


def report(results):
    width = max(len(r.source.address) for r in results)
    for r in sorted(results, key=lambda r: ORDER.index(r.state)):
        print(f"{r.state:<8} {r.source.address:<{width}}  {r.source.name}{': ' + r.detail if r.detail else ''}")
    counts = Counter(r.state for r in results)
    looks = sum(map(needs_a_look, results))
    print(f"\n{len(results)} sources: " + ", ".join(f"{counts[s]} {s}" for s in reversed(ORDER) if counts[s]) + f". {looks} to look at.")
    return 1 if looks else 0


def main(argv=None, ask=fetch):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--file", type=Path, default=SOURCES, help="another source list in the same format")
    args = parser.parse_args(argv)
    if os.environ.get("CI"):
        print("error: this check asks other people's sites, so it never runs in CI", file=sys.stderr)
        return 2
    if ask is fetch and not hasattr(http.client, "HTTPSConnection"):
        print(f"error: {sys.executable} has no HTTPS support, so run this with another Python", file=sys.stderr)
        return 2
    try:
        sources = read_sources(args.file.read_text(encoding="utf-8"))
    except OSError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if not sources:
        print(f"error: no sources found in {args.file}", file=sys.stderr)
        return 2
    with ThreadPoolExecutor(WORKERS) as pool:
        answers = {}

        def remember(url):
            answers[url] = ask(url)
            return answers[url]

        results = list(pool.map(lambda s: check(s, remember), sources))
    if all(a.status == 0 for a in answers.values()):
        print(f"error: no source answered, so the connection is the likely cause ({next(iter(answers.values())).error})", file=sys.stderr)
        return 2
    return report(results)


if __name__ == "__main__":
    sys.exit(main())

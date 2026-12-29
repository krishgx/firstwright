"""The morning page: what needs the user, what went wrong and what is finished, to understand at one glance.

`look` collects it from the files of the run and git, `page` makes one HTML file without anything from the internet,
and `brief` says the same in a few lines for the chat. The long version is report.md (autopilot_report.py).
"""

from __future__ import annotations

import base64
import os
import re
import shutil
import sys
from html import escape
from pathlib import Path

import autopilot_report
import night_reviews
import settings
from autopilot_plan import Refused, one_line
from autopilot_run import MAC, git, launch

ASSETS = Path(__file__).resolve().parent.parent / "assets"
GROUPS = {"fix": ("Bugs fixed", "bug"), "new": ("New for your users", "new"), "care": ("Clean-up", "care"), "": ("Finished tickets", "done")}
ASKS = {"todo": "Do", "try": "Try"}
ASK_ICONS = {"Decide": "ask", "Do": "do", "Try": "try"}
DONE = {"fix": "fixed", "new": "new", "care": "clean-up"}
MERGE = "/firstwright:autopilot report"
TOP, PICTURES, PER_TICKET = 3, 6, 2
TYPES = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".webp": "webp"}
LARGEST = 3_000_000  # bytes of a picture


def file_of(project, run):
    return project.runs / run["id"] / "report.html"


# --- pictures ------------------------------------------------------------------------


def keep_picture(project, run, ref, file, caption):
    """Copy a screenshot to the run's folder. Returns its line for `notes.jsonl`."""
    source = Path(file)
    if source.suffix.lower() not in TYPES or not source.is_file():
        raise Refused(f"{file} is no picture. Use a PNG, JPEG or WebP file")
    if source.stat().st_size > LARGEST:
        raise Refused(f"{file} is larger than 3 MB. Take a smaller screenshot, such as only the visible part or as JPEG")
    folder = project.runs / run["id"] / "pictures"
    folder.mkdir(exist_ok=True)
    target = folder / f"{len(list(folder.iterdir())) + 1}{source.suffix.lower()}"
    shutil.copyfile(source, target)
    return {"kind": "picture", "text": one_line(caption), "file": target.name, "ticket": ref}


def pictures(project, run, notes):
    """[(caption, data address)] of finished tickets, the newest of each ticket first."""
    done, taken, found = {t["ref"] for t in run["tickets"] if t["state"] == "finished"}, {}, []
    for note in reversed([n for n in notes if n["kind"] == "picture" and n.get("ticket") in done]):
        file = project.runs / run["id"] / "pictures" / Path(str(note.get("file"))).name
        if taken.get(note["ticket"], 0) < PER_TICKET and len(found) < PICTURES and file.is_file():
            taken[note["ticket"]] = taken.get(note["ticket"], 0) + 1
            found.append((note["text"], f"data:image/{TYPES.get(file.suffix, 'png')};base64,{base64.b64encode(file.read_bytes()).decode()}"))
    return found[::-1]


# --- what the page says ----------------------------------------------------------------


def changed_too(project, run):
    """Whether files that the user changed and did not commit are also changed by the night."""
    own = {row[3:] for row in git(project.main, "status", "--porcelain", "-z", "--untracked-files=no", check=False).split("\0") if row[3:]}
    night = git(project.main, "diff", "--name-only", "-z", run["base"], run["last"], check=False).split("\0")
    return sorted(own.intersection(night))


def is_merged(project, run):
    """Whether the finished work is in the branch that the user's checkout is on."""
    return bool(run.get("last")) and git(project.main, "merge-base", run["last"], "HEAD", check=False) == run["last"]


def merge(project, run):
    """What the user decides about the finished work, or None when it is merged already or nothing is finished."""
    if not run.get("last") or is_merged(project, run):
        return None
    number = sum(t["state"] == "finished" for t in run["tickets"])
    more = f"{autopilot_report.plural(number, 'finished ticket')} {'waits' if number == 1 else 'wait'} on a branch of {'its' if number == 1 else 'their'} own."
    if both := changed_too(project, run):
        more += f" You have uncommitted work in {both[0] if len(both) == 1 else f'{len(both)} files'} that the night changed too, so commit it first, or let me set it aside."
    return {"kind": "Decide", "text": "Merge the night's work?", "more": more, "run": MERGE}


def rounds(ticket, reviews):
    """How often a finished ticket was sent back."""
    bad = {r["end"] for r in reviews if ticket["started"] <= r["time"] <= ticket["time"] and r["verdict"] and r["verdict"] != night_reviews.GOOD[r["role"]]}
    return len(bad.union(ticket.get("refused", ()))) + len(ticket.get("failed", ()))


def look(project, run, now):
    """Everything that the page and the chat say. Changes nothing."""
    broke = autopilot_report.broke_off(project, run, now)
    on = run["state"] == "running" and not broke
    tickets, reviews = run["tickets"], night_reviews.read(project.reviews(run), 0)
    notes = [note for note in night_reviews.lines(project.runs / run["id"] / "notes.jsonl") if isinstance(note.get("text"), str)]
    of = {kind: [note for note in notes if note.get("kind") == kind] for kind in ("choice", "found", "untested", "weak", "summary")}
    done = [t for t in tickets if t["state"] == "finished"]
    parked = [t for t in tickets if t["state"] == "parked" and "waits_for" not in t]

    needs = [item for item in [None if on else merge(project, run)] if item]
    for ticket in parked:
        where = f"Its work so far is kept on the branch {ticket['branch']}." if ticket.get("branch") else "There is no work yet."
        needs.append({"kind": "Decide", "text": one_line(ticket["question"]), "more": f"{ticket['ref']}, {one_line(ticket['title'])}. {where}"})
    for ticket in run.get("later", ()):
        if ticket["group"] == "decision":
            asked = ticket.get("question")  # plans of earlier versions have none
            needs.append({"kind": "Decide", "text": one_line(asked or ticket["title"]), "more": f"{ticket['ref']}, {one_line(ticket['title'])}. {one_line(ticket['reason'])}" if asked else one_line(ticket["reason"])})
    needs += [{"kind": ASKS[n["kind"]], "text": n["text"], "more": n.get("more", ""), "run": n.get("run", "")} for n in notes if n.get("kind") in ASKS]

    wrong = [{"text": n["text"], "more": n.get("more", "")} for n in of["weak"]]
    if parked:
        wrong.insert(0, {"text": f"{autopilot_report.plural(len(parked), 'ticket')} could not be finished.", "more": f"{', '.join(t['ref'] for t in parked)}: see the questions above."})
    if broke or (run["state"] in ("ended", "stopped") and any(t["state"] in ("building", "waiting") for t in tickets)):
        reason = one_line(run.get("reason") or "no reason was noted")
        wrong.insert(0, {"text": "The night broke off." if broke else "The night ended before everything was built.", "more": autopilot_report.ending(run, broke, now).replace("`", "") if broke else f"Why: {reason}."})
    where = "The finished work is merged into your checkout." if is_merged(project, run) else autopilot_report.result(project, run, broke).replace("`", "")
    if done and not is_merged(project, run) and not where.startswith("The finished work is on the branch"):  # it is gone, or somebody moved it
        wrong.insert(0, {"text": "The finished work is not where it should be.", "more": where})

    left = [(one_line(t["title"]), f"Waits for {t['waits_for']}") for t in tickets if "waits_for" in t]
    left += [(one_line(t["title"]), "Being built now" if on else "Begun, not finished") for t in tickets if t["state"] == "building"]
    left += [(one_line(t["title"]), "Not started yet" if on else "Not started") for t in tickets if t["state"] == "waiting"]
    later = [{"ticket": t["ref"], "text": f"{one_line(t['title'])}:", "more": "waits for your answer above." if t["group"] == "decision" else one_line(t["reason"])} for t in run.get("later", ())]

    def split(kind):
        top = [n for n in of[kind] if n.get("top")][:TOP]
        return top, [n for n in of[kind] if n not in top]

    number = len(done)
    tone, picture, rest = verdict(on, done, parked or left, wrong, of["weak"])
    head = "The night is still on. " if on else ""
    head += (f"All {number} tickets are finished" if number > 1 else "The ticket is finished") if number and number == len(tickets) else (
        f"{number} of {len(tickets)} tickets {'is' if number == 1 else 'are'} finished" if number else "Nothing is finished yet" if on else "Nothing is finished")
    state = f"{head}{rest}."
    count = len(needs)
    head = f"{state} {count} {'things need' if count > 1 else 'thing needs'} you." if count else f"{state} Nothing needs you."
    counts = [(kind, f"{n} {word}") for kind, word in DONE.items() if (n := sum(t.get("kind") == kind for t in done))]
    said = (of["summary"][-1]["text"], of["summary"][-1].get("more", "")) if of["summary"] else sum_up(done)
    return {
        "mark": (tone, picture), "state": state, "counts": counts, "summary": said, "sizes": {t["ref"]: changed(project, f"{t['commit']}^", t["commit"]) for t in done},
        "project": project.main.name, "head": head, "needs": needs, "wrong": wrong, "weak": len(of["weak"]), "left": left, "later": later, "done": done, "parked": len(parked),
        "back": [(t["ref"], n) for t in done if (n := rounds(t, reviews))],
        "secure": sum(any(r["role"] == "security-reviewer" and t["started"] <= r["time"] <= t["time"] for r in reviews) for t in done),
        "choice": split("choice"), "found": split("found"), "untested": of["untested"], "pictures": pictures(project, run, notes),
        "where": where, "reviews": sum(bool(r["verdict"]) for r in reviews),
        **span(run, now if on else run.get(run["state"]) or broke or now, on), "checks": run.get("checks", []),
    }


def verdict(on, done, missing, wrong, weak):
    """(its colour, its icon, how the sentence about the tickets ends). It comes from the facts, so the session cannot praise itself."""
    if not done and not on:
        return "bad", "alert", ""
    if on or missing:
        return "care", "clock", ""
    if len(wrong) > len(weak):
        return "bad", "alert", ", but something went wrong"
    if weak:
        return "care", "done", f", with {autopilot_report.plural(len(weak), 'weak spot')}"
    return "good", "done", ""


def sum_up(done):
    """(headline, story) when the session wrote none, such as after the night broke off."""
    if not done:
        return "There is nothing new to look at.", ""
    first = [f"{one_line(t.get('summary') or t['title']).rstrip('.')}." for t in done[:3]]
    more = [f"There {'is' if len(done) == 4 else 'are'} {len(done) - 3} more under Finished."] if len(done) > 3 else []
    return first[0], " ".join([*first[1:], *more])


def changed(project, before, after):
    """(files, lines added, lines removed) between two commits."""
    rows = [row.split("\t") for row in git(project.main, "diff", "-M", "--numstat", before, after, check=False).splitlines()]
    return len(rows), *(sum(int(row[at]) for row in rows if row[at].isdigit()) for at in (0, 1))  # "-" for a picture


def span(run, end, on):
    """The day and the two times of the night."""
    (day, first), (other, last) = (autopilot_report.clock(when).split(", ") for when in (run.get("started") or end, end))
    return {"day": day if day == other else f"{day} to {other}", "when": f"{first} to {'now' if on else last}"}


# --- the chat --------------------------------------------------------------------------


def brief(project, run, now):
    seen = look(project, run, now)
    lines = [f"**{seen['head']}**", "", ' '.join(filter(None, seen['summary']))]
    if seen["needs"]:
        lines += ["", *(f"{n}. **{item['kind']}:** {item['text']}" for n, item in enumerate(seen["needs"], 1))]
    if seen["wrong"]:
        lines += ["", *(f"- {' '.join(filter(None, (item['text'], item['more'])))}" for item in seen["wrong"])]
    return "\n".join([*lines, "", f"The page: {file_of(project, run)}"])


# --- the page --------------------------------------------------------------------------

STYLE = """
:root{color-scheme:light;--ink:#1f120b;--paper:#fffbf4;--orange:#ff6b0f;--soft:#6d5a4d;--mute:#806d5e;--line:#ecdfcb;--edge:#d5c1a4;--rust:#b23c00;--plus:#1a7f37;--minus:#cf222e;--none:#d8cfc3;--tile:148px}
*{box-sizing:border-box}
body,p,ul,ol,figure,h1,h2,h3{margin:0;padding:0;list-style:none}
body{background:var(--paper);color:var(--ink);font:14px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;overflow-wrap:break-word;-webkit-font-smoothing:antialiased}
a{color:inherit;text-underline-offset:3px}img{display:block}
main{display:grid;grid-template-rows:auto minmax(0,1fr) auto;height:100vh;height:100dvh;min-height:560px}
.i{width:18px;height:18px;flex:none;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}

header{display:grid;grid-template-columns:var(--tile) minmax(0,1fr) auto;grid-template-rows:auto 1fr;background:#fff5e8;border-bottom:1px solid var(--ink)}
.smith{grid-row:1/3;display:flex;align-items:flex-end;justify-content:center;background:var(--orange);overflow:hidden}.smith img{width:calc(var(--tile) - 12px);margin-top:8px}
.said{min-width:0;padding:16px 20px 0}
.state{position:relative;padding-left:28px;font-size:14px;color:var(--soft)}.state b{color:var(--ink);font-weight:600}.state span{display:inline-block}.state .i{position:absolute;left:0;top:calc((1lh - 18px)/2);stroke-width:2}
.state.good .i{color:var(--plus)}.state.care .i{color:#d9730d}.state.bad .i{color:var(--minus)}
h1{margin-top:4px;font-size:20px;line-height:1.3;font-weight:700;letter-spacing:-.02em;text-wrap:balance}
.story{grid-column:2/4;padding:8px 20px 14px;columns:2;column-gap:40px;color:#4b392d}.story li{position:relative;break-inside:avoid;padding:2px 0 2px 28px;text-wrap:pretty}.story li:before{content:"";position:absolute;left:6px;top:calc(.5lh - 1px);width:6px;height:6px;background:var(--orange)}
.pills{grid-row:1;grid-column:3;display:flex;flex-direction:column;gap:8px;padding:16px 20px 0 0}.pills ul{display:flex;gap:8px}
.pills li{flex:1 0 auto;display:flex;align-items:center;justify-content:center;gap:6px;height:28px;padding:0 10px 0 8px;border-radius:5px;font-size:13px;font-weight:600;white-space:nowrap;font-variant-numeric:tabular-nums}.pills .i{width:15px;height:15px}
.fix{color:var(--rust);background:#ffdfc4}.new{color:#17652d;background:#d5efdb}.care-up{color:#36506d;background:#dce6f1}.checks{color:#115c5c;background:#d0ecea}.reviews{color:#553a8c;background:#e7dff6}.time{color:#5f4a35;background:#efe2cd}.pills .code{padding:0 10px;background:#fff;box-shadow:inset 0 0 0 1px var(--edge)}
.diff{display:inline-flex;align-items:center;gap:6px;white-space:nowrap;font-size:13px;font-weight:600;font-variant-numeric:tabular-nums}
.plus{color:var(--plus)}.minus{color:var(--minus)}
.blocks{display:inline-flex;gap:2px}.blocks i{width:8px;height:8px;background:var(--none)}.blocks .p{background:#1f883d}.blocks .m{background:var(--minus)}
header:not(:has(.story)) :is(.said,.pills){grid-row:1/3;align-self:center;padding-top:0}

.cols{display:grid;grid-template-columns:1.15fr 1.25fr 1fr;min-height:0}.cols.four{grid-template-columns:1.15fr 1.25fr 1fr .95fr}
.col{display:flex;flex-direction:column;min-width:0;min-height:0;border-left:1px solid var(--edge)}.col:first-child{border-left:0}
section{display:flex;flex-direction:column;min-height:0}.stack section{flex:none;border-top:1px solid var(--edge)}.stack section:first-child{border-top:0}
.top{display:flex;align-items:center;gap:10px;min-height:46px;padding:0 20px;border-bottom:1px solid var(--edge)}
h2{font-size:15px;font-weight:700;letter-spacing:-.005em}.top .i{color:var(--rust)}
.count{margin-left:auto;font-size:18px;font-weight:700;letter-spacing:-.02em;font-variant-numeric:tabular-nums}
.none .count,.none .top .i{color:var(--mute)}.wrong:not(.none) .count,.wrong:not(.none) .top .i{color:var(--minus)}
.you .top{background:var(--ink);color:var(--paper);border-color:var(--ink)}.you .top .i,.you .count{color:#ff8a3d}.you.none .top .i,.you.none .count{color:#a08f80}
.in{flex:1;min-height:0;padding:4px 20px 0}.stack .in{padding-bottom:4px}
.col:not(.stack) .in,.stack{overflow:auto;scrollbar-width:none}.in::-webkit-scrollbar,.stack::-webkit-scrollbar{display:none}
.col:not(.stack) .in:after,.stack:after{content:"";position:sticky;bottom:0;z-index:2;display:block;flex:none;height:24px;background:linear-gradient(#fffbf400,var(--paper));pointer-events:none}
.in>p{padding:10px 0;color:var(--soft)}

summary{display:flex;align-items:center;gap:10px;cursor:pointer;list-style:none}summary::-webkit-details-marker{display:none}summary:hover{color:var(--rust)}
.down{width:15px;height:15px;margin-right:-3px;color:var(--mute);transition:transform .18s}details[open]>summary>.down{transform:rotate(180deg)}
.list>li{border-top:1px solid var(--line)}.list>li:first-child{border-top:0}
.list summary,.rest summary{align-items:baseline;padding:10px 0;font-weight:500;line-height:1.43}.list summary>span:first-of-type,.rest summary>span{flex:1;min-width:0}
.list .down,.rest .down{align-self:flex-start;margin-top:calc((1lh - 15px)/2)}.short{padding:10px 0;font-weight:500}
.done summary{gap:8px}.done summary .diff{gap:4px}.done summary .minus{min-width:3.2ch;text-align:right}
.more{padding:0 25px 13px 0;color:var(--soft)}.more p+p{margin-top:5px}
.more .fact{display:flex;align-items:center;gap:7px;margin-top:4px;font-size:13px}.more p:not(.fact)+.fact{margin-top:10px}.fact .i{width:15px;height:15px;color:var(--mute)}
.asks summary{font-size:15px}.asks summary>.i:first-child{align-self:flex-start;margin-top:calc((1lh - 18px)/2);color:var(--rust)}.asks .t b{display:block;font-weight:600}.asks .t small{display:block;font-size:13px;font-weight:600;color:var(--rust)}.asks .more{padding-left:28px}
code{display:inline-block;margin-top:8px;padding:5px 9px;border:1px solid var(--edge);border-radius:4px;background:#f8eedf;color:var(--ink);font:13px/1.45 ui-monospace,Menlo,Consolas,monospace;overflow-wrap:break-word;user-select:all}
.done .in{padding-top:0}.done .in>p{padding-top:14px}
h3{position:sticky;top:0;z-index:1;display:flex;align-items:center;gap:10px;margin:0 -20px;padding:8px 20px;font-size:14px;font-weight:700;color:var(--rust);background:#ffe6d1}h3 span{margin-left:auto;font-variant-numeric:tabular-nums}
h3.new{color:#17652d;background:#def2e2}h3.care{color:#36506d;background:#e4ebf3}.list+h3{margin-top:6px}
.open>li{display:flex;align-items:baseline;justify-content:space-between;gap:14px;padding:10px 0}.open b{font-weight:500}.open span{color:var(--soft);font-size:13px;white-space:nowrap}
.rest{border-top:1px solid var(--line)}.rest li{padding:5px 0;color:var(--soft)}.rest li:last-child{padding-bottom:12px}.in>.rest:first-child{border-top:0}.ref{font-weight:600}
.fold>summary{border-bottom:0}.fold[open]>summary{border-bottom:1px solid var(--edge)}.fold .top:hover{background:#fbf1e2}.fold .top .count{order:1}.fold .top .down{margin:0 0 0 -2px;color:var(--mute)}
.pics{display:grid;gap:16px;align-content:start;padding-top:10px}figure img{max-width:100%;max-height:320px;border:1px solid var(--edge);border-radius:4px}figcaption{margin-top:6px;font-size:13px;color:var(--soft)}
figure a{display:block;cursor:zoom-in}figure a:hover img{border-color:var(--rust)}
.big{position:fixed;inset:0;z-index:9;display:none;place-items:center;padding:28px;background:#1f120bf0;cursor:zoom-out}.big:target{display:grid}.big img{max-width:100%;max-height:calc(100vh - 56px)}
footer{display:flex;align-items:center;gap:8px 24px;min-height:38px;padding:8px 20px;border-top:1px solid var(--edge);font-size:13px;color:var(--soft)}footer>*{display:flex;align-items:center;gap:10px}footer a{margin-left:auto;white-space:nowrap}footer a:hover{color:var(--rust)}footer .i{width:16px;height:16px;margin:0 1px}
a:focus-visible,summary:focus-visible{outline:2px solid var(--rust);outline-offset:-2px}.list summary:focus-visible,.rest summary:focus-visible{outline-offset:2px;border-radius:2px}
@media(min-width:1181px){main:has(.four) .story{column-gap:calc(10.345vw + 42px - var(--tile))}} /* its second column starts where the third section does: 1.15 + 1.25 of 4.35 parts */
@media(min-width:1700px) and (min-height:900px){:root{--tile:168px}body,.state{font-size:16px}h1{font-size:24px}h2,.asks summary{font-size:17px}.top{min-height:54px}.count{font-size:21px}.pills li,.diff,.more .fact,h3,figcaption,footer,.open span,.asks .t small,code{font-size:15px}.pills li{height:32px}}
@media(max-width:1180px){:root{--tile:120px}.cols.four{grid-template-columns:1.1fr 1.2fr 1fr;grid-template-rows:minmax(0,1fr) fit-content(36%)}.four .col{grid-row:1/3}.four .stack{grid-row:1}.four .col:last-child{grid-row:2;grid-column:3;border-top:1px solid var(--edge)}.pics{grid-template-columns:1fr 1fr;gap:10px}}
@media(max-width:900px){:root{--tile:92px}main{display:block;height:auto}.cols,.cols.four{display:block}.col,.stack section{border-left:0;border-top:1px solid var(--edge)}.col:first-child,.stack section:first-child{border-top:0}.col:not(.stack) .in,.stack{overflow:visible}.col:not(.stack) .in:after,.stack:after{content:none}.in{padding-bottom:12px}
header{grid-template-columns:var(--tile) minmax(0,1fr);grid-template-rows:auto}.smith{grid-row:1}.said{padding:12px 16px}h1{font-size:17px}.story{grid-column:1/3;columns:1;padding:12px 16px 4px;border-top:1px solid var(--edge)}.pills{grid-row:auto;grid-column:1/3;flex-flow:row wrap;padding:8px 16px 16px}.pills ul{display:contents}.pills li{flex:none}header:not(:has(.story)) :is(.said,.pills){grid-row:auto}
.top,.in,footer,h3{padding-left:16px;padding-right:16px}.top{min-height:48px}h3{margin-left:-16px;margin-right:-16px;position:static}.list summary,.rest summary,.short{padding:12px 0}.pics{grid-template-columns:1fr}footer{flex-wrap:wrap}footer a{margin:0;padding:12px 0}}
@media(prefers-reduced-motion:reduce){*{transition:none!important}}
@media print{main{height:auto}.in,.stack{overflow:visible}details::details-content{content-visibility:visible;height:auto}}
"""
ICONS = {  # from Lucide, see assets/LICENSE-lucide
    "merge": '<circle cx="18" cy="18" r="3"/><circle cx="6" cy="6" r="3"/><path d="M6 21V9a9 9 0 0 0 9 9"/>',
    "branch": '<circle cx="18" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M6 3v12"/><path d="M18 9a9 9 0 0 1-9 9"/>',
    "bug": '<path d="m8 2 1.88 1.88"/><path d="M14.12 3.88 16 2"/><path d="M9 7.13v-1a3 3 0 1 1 6 0v1"/><path d="M12 20c-3.3 0-6-2.7-6-6v-3a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v3c0 3.3-2.7 6-6 6"/><path d="M12 20v-9"/><path d="M6.53 9C4.6 8.8 3 7.1 3 5"/><path d="M6 13H2"/><path d="M3 21c0-2.1 1.7-3.9 3.8-4"/><path d="M20.97 5c0 2.1-1.6 3.8-3.5 4"/><path d="M22 13h-4"/><path d="M17.2 17c2.1.1 3.8 1.9 3.8 4"/>',
    "alert": '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
    "image": '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.09-3.09a2 2 0 0 0-2.82 0L6 21"/>',
    "clock": '<circle cx="12" cy="12" r="9.5"/><path d="M12 6.5V12l3.5 2"/>',
    "ask": '<circle cx="12" cy="12" r="9.5"/><path d="M9.1 9a3 3 0 0 1 5.82 1c0 2-3 3-3 3"/><path d="M12 17h.01"/>',
    "do": '<path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/>',
    "try": '<path d="M7 4.5v15l12-7.5z"/>',
    "done": '<circle cx="12" cy="12" r="9.5"/><path d="m8 12.3 2.8 2.8L16.2 9.5"/>',
    "shield": '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/><path d="m9 12 2 2 4-4"/>',
    "eye": '<path d="M2.06 12.35a1 1 0 0 1 0-.7 10.75 10.75 0 0 1 19.88 0 1 1 0 0 1 0 .7 10.75 10.75 0 0 1-19.88 0"/><circle cx="12" cy="12" r="3"/>',
    "next": '<path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5"/><path d="M9 18h6"/><path d="M10 22h4"/>',
    "choice": '<path d="m16 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1Z"/><path d="m2 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1Z"/><path d="M7 21h10"/><path d="M12 3v18"/><path d="M3 7h2c2 0 5-1 7-2 2 1 5 2 7 2h2"/>',
    "care": '<path d="m14.62 17.9-10.68-2.92"/><path d="M18.38 2.62a1 1 0 1 1 3 3l-4.02 4.02a.5.5 0 0 0 0 .7l.95.95a2.41 2.41 0 0 1 0 3.41l-.95.94a.5.5 0 0 1-.7 0l-8.3-8.29a.5.5 0 0 1 0-.71l.94-.94a2.41 2.41 0 0 1 3.41 0l.94.94a.5.5 0 0 0 .71 0z"/><path d="M9 8c-1.8 2.71-3.97 3.46-6.58 3.95a.51.51 0 0 0-.3.82l7.32 8.88a1 1 0 0 0 1.18.2C12.74 20.4 16 16.8 16 15"/>',
    "new": '<circle cx="12" cy="12" r="9.5"/><path d="M8 12h8"/><path d="M12 8v8"/>',
    "code": '<path d="m16 18 6-6-6-6"/><path d="m8 6-6 6 6 6"/>',
    "file": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M8 13h8"/><path d="M8 17h5"/>',
    "down": '<path d="m6 9 6 6 6-6"/>',
}


def tag(name, *inside, **attributes):
    """An element. `inside` is HTML; `tag("b", escape(text))` for text."""
    given = "".join(f' {key.rstrip("_").replace("_", "-")}="{escape(str(value))}"' for key, value in attributes.items() if value)
    return f"<{name}{given}>{''.join(inside)}</{name}>"


def words(name, text, **attributes):
    return tag(name, escape(text), **attributes) if text else ""


def icon(name, style=""):
    return f'<svg class="{f"i {style}".strip()}" viewBox="0 0 24 24" aria-hidden="true">{ICONS[name]}</svg>'


def drop(group, line, *inside, is_open=False, **attributes):
    """A line to click. Of those with the same `group`, only one is open."""
    top = {"class_": "top"} if attributes.get("class_") == "fold" else {}
    return tag("details", tag("summary", *line, icon("down", "down"), **top), *inside, name_=group, open_="open" if is_open else "", **attributes)


def part(key, title, picture, number, *body, folded=False):
    """A section of the page with its icon and how much is in it."""
    line = (icon(picture), words("h2", title), words("span", str(number), class_="count"))
    inside = tag("div", *body, class_="in", id=key)
    return tag("section", drop("notes", line, inside, class_="fold") if folded else tag("div", *line, class_="top") + inside, class_=f"{key}{'' if number else ' none'}")


def fold(notes, title):
    """Small notes, one line each, behind a line to click."""
    rows = [tag("li", words("span", note.get("ticket") or "", class_="ref"), " ", escape(" ".join(filter(None, (note["text"], note.get("more")))))) for note in notes]
    return drop("", (words("span", f"{len(notes)} {title}"),), tag("ul", *rows), class_="rest") if notes else ""


def lines(group, notes, first=False):
    """Notes that say more when they are clicked."""
    rows = [
        tag("li", drop(group, (words("span", note["text"]),), words("div", note["more"], class_="more"), is_open=first and not at) if note.get("more") else words("p", note["text"], class_="short"))
        for at, note in enumerate(notes)
    ]
    return tag("ul", *rows, class_="list") if rows else ""


def highlights(group, parts, one, many):
    """The few important notes, and the others folded."""
    top, rest = parts
    return lines(group, top) + fold(rest, f"{'smaller ' if top else ''}{one if len(rest) == 1 else many}")


def diff(added, removed, blocks=False):
    """Added and removed lines the way GitHub shows them."""
    total, squares = added + removed, ""
    if blocks:
        green = min(5 - bool(removed), max(int(bool(added)), round(5 * added / total))) if total else 0
        red = min(5 - green, max(1, round(5 * removed / total))) if removed else 0
        squares = tag("span", '<i class="p"></i>' * green, '<i class="m"></i>' * red, "<i></i>" * (5 - green - red), class_="blocks", aria_hidden="true")
    return tag("span", tag("span", f"+{added:,}", class_="plus"), tag("span", f"&minus;{removed:,}", class_="minus"), squares, class_="diff")


def asks(needs):
    rows = []
    for number, item in enumerate(needs, 1):
        line = (icon("merge" if item.get("run") == MERGE else ASK_ICONS[item["kind"]]), tag("span", words("b", item["text"]), words("small", item["kind"]), class_="t"))
        rows.append(tag("li", drop("need", line, tag("div", words("p", item.get("more", "")), words("code", item.get("run", "")), class_="more"), is_open=number == 1)))
    return tag("ol", *rows, class_="list asks") if rows else tag("p", "Nothing. Enjoy your coffee.")


def finished(seen):
    def row(ticket):
        files, added, removed = seen["sizes"][ticket["ref"]]
        passed = len(ticket.get("results", ()))
        minutes = max(1, round((ticket["time"] - ticket["started"]) / 60))
        facts = (
            ("shield", f"{autopilot_report.plural(passed, 'check')} and a review passed"),
            ("clock", f"{minutes} min"),
            ("code", f"{ticket['ref']}, commit {ticket['commit'][:10]}, {autopilot_report.plural(files, 'file')}"),
        )
        more = tag("div", words("p", one_line(ticket["title"])), words("p", one_line(ticket["goal"])), *(tag("p", icon(name), words("span", text), class_="fact") for name, text in facts), class_="more")
        return tag("li", drop("ticket", (words("span", one_line(ticket.get("summary") or ticket["title"])), diff(added, removed)), more))

    body = []
    for kind, (title, picture) in GROUPS.items():
        if rows := [row(t) for t in seen["done"] if t.get("kind", "") == kind]:
            body += [tag("h3", icon(picture), escape(title), " ", words("span", str(len(rows))), class_=kind), tag("ul", *rows, class_="list")]
    return "".join(body) or tag("p", "Nothing.")


def problems(seen):
    body = lines("problem", seen["wrong"], first=True) or tag("p", "Nothing went wrong.")
    if seen["back"]:
        again = ", ".join(ref if number == 1 else f"{ref} ({number} times)" for ref, number in seen["back"])
        body += words("p", f"A review or a check sent this back, and it was good in the end: {again}.")
    number = len(seen["untested"])
    return body + fold(seen["untested"], "thing was not tested" if number == 1 else "things were not tested")


def still_open(seen):
    rows = [tag("li", words("b", title), words("span", why)) for title, why in seen["left"]]
    unplanned = "ticket was not planned for this night" if len(seen["later"]) == 1 else "tickets were not planned for this night"
    return (tag("ul", *rows, class_="list open") if rows else tag("p", "Everything that was planned is built.")) + fold(seen["later"], unplanned)


def asset(name):
    """A picture of firstwright as a data address."""
    return f"data:image/webp;base64,{base64.b64encode((ASSETS / name).read_bytes()).decode()}"


def top(seen):
    """The night at one glance: how it went, what it comes to, and the numbers."""
    tone, picture = seen["mark"]
    headline, story = seen["summary"]
    points = [words("li", sentence) for sentence in re.split(r"(?<=[.!?])\s+(?=[^a-z])", story)] if story else []
    said = tag(
        "div", tag("p", icon(picture), words("b", seen["state"]), " ", words("span", f"{seen['project']}, night of {seen['day']}"), class_=f"state {tone}"),
        words("h1", headline), class_="said",
    )
    kinds = [tag("li", icon(GROUPS[kind][1]), escape(text), class_={"care": "care-up"}.get(kind, kind)) for kind, text in seen["counts"]]
    facts = [tag("li", icon("clock"), escape(seen["when"]), class_="time")]
    if seen["done"]:
        added, removed = (sum(size[at] for size in seen["sizes"].values()) for at in (1, 2))
        checks = sum(len(t.get("results", ())) for t in seen["done"])
        kinds.append(tag("li", diff(added, removed, blocks=True), class_="code"))
        facts = [
            tag("li", icon("shield"), escape(f"{autopilot_report.plural(checks, 'check')} passed"), class_="checks"),
            tag("li", icon("eye"), escape(autopilot_report.plural(seen["reviews"], "review")), class_="reviews"), *facts,
        ]
    pills = tag("div", tag("ul", *kinds) if kinds else "", tag("ul", *facts), class_="pills")
    return tag("header", tag("div", f'<img src="{asset("smith.webp")}" alt="">', class_="smith"), said, tag("ul", *points, class_="story") if points else "", pills)


def page(seen):
    shots, large, notes = [], [], []
    for number, (caption, data) in enumerate(seen["pictures"], 1):
        shot = f'<img src="{data}" alt="{escape(caption)}">'
        shots.append(tag("figure", tag("a", shot, href=f"#picture{number}"), words("figcaption", caption)))
        large.append(tag("a", shot, href="#pictures", id=f"picture{number}", class_="big", aria_label="Close the picture"))
    for key, title, picture, one, many in (("choice", "Decided for you", "choice", "decision", "decisions"), ("found", "Worth doing next", "next", "finding", "findings")):
        if any(seen[key]):
            notes.append(part(key, title, picture, sum(map(len, seen[key])), highlights(key, seen[key], one, many), folded=True))
    main = tag(
        "main", top(seen),
        tag(
            "div",
            tag("div", part("you", "Needs you", "ask", len(seen["needs"]), asks(seen["needs"])), class_="col"),
            tag("div", part("done", "Finished", "done", len(seen["done"]), finished(seen)), class_="col"),
            tag("div", part("wrong", "Went wrong", "alert", len(seen["wrong"]), problems(seen)), part("left", "Still open", "clock", len(seen["left"]), still_open(seen)), *notes, class_="col stack"),
            tag("div", part("pictures", "Pictures", "image", len(shots), tag("div", *shots, class_="pics")), class_="col") if shots else "",
            class_="cols four" if shots else "cols",
        ),
        tag("footer", tag("p", icon("branch"), words("span", seen["where"])), tag("a", icon("file"), "Read the long version", href="report.md")),
    )
    policy = "default-src 'none'; img-src data:; style-src 'unsafe-inline'"  # the page loads nothing from anywhere
    return (
        f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="{policy}">'
        f"{words('title', seen['project'] + ': ' + seen['head'])}<link rel=\"icon\" href=\"{asset('shield.webp')}\"><style>{STYLE}</style></head><body>{main}{''.join(large)}</body></html>\n"
    )


def show(project, file):
    """Open the page in the user's browser, unless they switched that off or this computer has no screen."""
    with project.main_settings():
        wanted = next(used.value for used in settings.effective("autopilot") if used.setting.key == "open_report")
    if not wanted or os.environ.get("FIRSTWRIGHT_OPEN_REPORT") == "no":
        return
    try:
        if MAC:
            launch(["open", str(file)])
        elif sys.platform == "win32":
            os.startfile(file)
        elif os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
            launch(["xdg-open", str(file)])
    except OSError:
        pass  # the chat names the file

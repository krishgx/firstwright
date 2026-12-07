---
name: founder-research
description: Research any tool, vendor, data source, API, workflow, integration, infrastructure or pricing question the way a founding engineer would, to find the best deal for the product, not just collect facts. Sweeps every way to do it, what competitors use, what fits the team's real constraints (size, budget, what it will not build or run), real quality and real cost at our volume, the integration path and a fallback, then recommends. Use when the user asks "how can we get X", "what is the best way/tool for X", "what do competitors use", "should we buy or build", "compare these tools", or asks to research anything that ends in a choice for the product. For plain fact gathering with no choice to make, use firstwright:research instead.
---

# Founder research

Research like a founding engineer who has to live with the choice.
The goal is the best deal for this product and this team, not a list of facts.
Every topic is a decision: what do we use, how do we plug it in, what does it cost, and what do we do when it breaks.

## 1. Frame the decision before searching

Write down, in one short block:
- **The decision:** restate the topic as a choice ("How should we get search-ranking data for weekly reports?").
- **What good looks like:** the data or capability we need, the quality bar, and how we will know a source is good enough.
- **Constraints:** team size and skills, monthly budget, volume now and in a year, regions or compliance, what the team will not build or run (for example scrapers, proxy fleets, code on customers' sites), and decisions already made.

Find the constraints yourself first: the project's instruction files (CLAUDE.md, AGENTS.md or similar), specs, plans, READMEs, decision logs and memory.
If a constraint that could change the answer is missing, ask the user (at most 3 short questions), or state the assumption plainly and continue.

## 2. Write the question chain

Before any search, write the questions this topic raises, adapted to it.
Use these lenses; skip none without saying why:
1. **All the ways:** official APIs, vendors and resellers, marketplaces (for example ready-made scraper or integration marketplaces), open source, partnerships, manual or semi-manual workflows, and doing without.
2. **The best way in principle:** which route gives the most faithful data or result, ignoring cost for a moment.
3. **Competitors:** what do direct competitors and adjacent tools use? Look at their docs, pricing pages, changelogs, job posts, engineering blogs, GitHub, status pages, talks and founder posts. What does their choice tell us?
4. **Fit for this team:** which routes the team can set up and keep running alone, within budget, without building what it said it will not build. Rule out the rest, with the reason.
5. **Shortlist:** the 3 to 5 tools or workflows that survive.
6. **Real quality:** does each actually work today and return what we need? Check changelogs, status and outage history, GitHub issues, reviews on community forums (such as Reddit, Hacker News and X), and whether a recent shutdown or block affects it.
7. **Real cost:** price at our volume now and at the next scale step, minimums, overages, free tiers, setup time and maintenance hours. Does it fit the budget?
8. **Cost comparison:** the shortlist side by side at the same volume.
9. **Integration:** the best way to plug it in (API, SDK, webhook, export, MCP), auth, rate limits, data format, failure modes, the fallback, and switching cost or lock-in.
10. **Terms and risk:** terms of service, data rights, compliance, and vendor risk, framed as product risks, not legal gates.
11. **Recommendation:** a main choice, a fallback, and what would make us switch.

## 3. Research loop

- Answer each question from primary sources: official docs, pricing pages, changelogs, terms, source code, first-party APIs. Follow every number to the source that owns it.
- **Follow-up rule:** every finding that raises a new question gets chased if its answer could change the decision. An unknown that could flip the recommendation is a task, not a footnote. Example: "the API may differ from the app" must be investigated until it is answered or proven unanswerable.
- Never trust a vendor's own claim about its quality without an independent signal (user reports, outage history, our own test).
- Where a small live test would settle a question (a free check, or a few cents to a few dollars), propose it with its exact cost. Run it only if the user has approved spending or it is free. Never create accounts or spend money without approval.
- Never read or print secrets (.env files, keys).
- Check today's date; flag anything older than a year and anything that changed recently.

Evidence labels on every claim: **verified** (read on a primary page), **vendor** (a company's claim about itself), **self-reported** (a practitioner about their own results), **third-party** (analyst, journalist, reviewer), **academic**, **estimate** (our own arithmetic or judgment). Mark "via a write-up" when only a secondary source was found.

## 4. How to run it

- Unless the topic is tiny (a handful of lookups), run the research in a **background agent** with a fresh context, so the main session keeps working.
- Its brief must hold: the decision frame (section 1), the full question chain (section 2), the rules (section 3), the output paths, and what is already known so it is not redone.
- Split independent sub-questions (for example "vendors" and "competitors") across up to 4 parallel sub-agents, each with a self-contained brief and its own notes file.
- When the agent reports back, spot-check the 2 or 3 claims the recommendation rests on yourself before telling the user.

## 5. Output

Save the report in the project's private notes folder as `notes/research/<topic>.md`, next to the notes from `firstwright:research`; sub-agent notes files go in `notes/research/<topic>/`.
When the project already keeps private research notes elsewhere, save there instead and match their naming and style.
With neither, ask the user once where private notes go and suggest a git-ignored folder.
The report never goes in a public docs folder.

Report structure:
1. **Recommendation first:** main choice, fallback, monthly cost at our volume, and the one-line reason.
2. **Decision and constraints** (section 1).
3. **Options considered:** a table of every route with the reason it was kept or ruled out.
4. **What competitors use**, and what it means for us.
5. **Shortlist deep-dive:** quality evidence, cost, integration, risks, per option.
6. **Cost comparison** table at the same volume, now and at the next scale step.
7. **Integration plan:** how it plugs in, what happens when it fails, and how we would switch.
8. **What would change the decision**, and the tests still worth running (with cost).
9. **Open decisions for the user**, each with a recommended answer, ready for `firstwright:grill`.
10. **Sources.**

Write in plain everyday words and follow the user's and the project's writing rules (for example punctuation or line-per-sentence rules in their instruction files).

## 6. Before calling it done

- Every lens in section 2 was answered or explicitly skipped with a reason.
- Every follow-up that could flip the decision was chased.
- Competitors' choices are covered, not just vendors' marketing.
- Costs are at real volume, compared side by side, and checked against the budget.
- The recommendation has a fallback and a switch trigger.
- Claims carry labels and dates; the key ones were spot-checked.

Tell the user in plain words: the pick, its cost, the runner-up, what is still unverified, and any test waiting on their approval.

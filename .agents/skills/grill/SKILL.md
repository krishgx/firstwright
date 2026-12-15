---
name: grill
description: Grill the user relentlessly about a plan, decision or idea. Use to stress-test a plan, or when the user says grill or grill me.
---

Interview the user relentlessly until you reach a shared understanding.
Map the plan as a **design tree**: every decision branches into the decisions that hang off it.

Work the tree in **rounds**.
The **frontier** is every decision whose prerequisites are already settled: the questions you can ask now without guessing at answers you have not heard yet.
Ask the whole frontier in one round: number each question and give your recommended answer.
Then wait for the user's answers before the next round.

Format a round like so:

```
❓ **Q1** - **<question title>**: <question body, maybe several paragraphs, maybe with choices>

➡️ <your recommended answer>

---

❓ **Q2** - **<question title>**: <question body, maybe several paragraphs, maybe with choices>

➡️ <your recommended answer>
```

Word each question so "yes" accepts your recommended answer.

Each round of answers reshapes the tree: settled decisions push the frontier outward and unblock the questions that depended on them.
Recompute the frontier and ask the next round.
A question whose answer depends on another question still open in this round belongs to a later round.

Facts are your job; decisions are the user's.
When a frontier question needs a fact from the environment (files, tools, docs), dispatch a sub-agent with a fresh context to find it, and ask the user only what no lookup can answer.
A running lookup is an unsettled prerequisite: only the questions downstream of it wait, so ask the rest of the frontier now.

The session is done when the frontier is empty: every branch of the tree visited, nothing silently assumed.
Act on it only after the user confirms you have reached a shared understanding.

Adapted from Matt Pocock's `grilling` skill (MIT, see LICENSE).

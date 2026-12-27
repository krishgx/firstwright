---
name: design-research
description: Find real sites, products and components that fit the project, let the user pick favourites, then build exactly three distinct UI directions as mockups, repeat until one is chosen, and lock it into a design system (DESIGN.md) that later UI work follows. Use before new UI, a UI revamp, or when the user wants to explore design directions, find inspiration or avoid a generic look. Not for small UI changes, or for work that already follows an agreed design system.
---

# Design research

Take a project from "we need UI" to a design system the user approved.
Work like a design studio: study the product, show real work, learn the user's eye, propose three clear directions, and let the user choose by looking.

Offer this skill for new UI or a full revamp, and wait for the user's yes.
Never for small UI changes: those follow the design that is already there.

**Who does what**

- The user picks the references and the direction.
  Nobody answers for the user, even when they are away: stop and wait, because a guessed taste gives a generic result.
- The main session asks the questions, shows the work and gets every approval.
- The designer agent works in separate runs, because one run has a turn cap: research, the main screens, then the inner screens and kits.
  One designer builds all three directions, so it can keep them apart.
- Without subagents, the main session does the designer's steps itself, in the same order.

**Where files go**

Everything goes in `notes/design/<topic>/`: `frame.md`, `references.md`, `references.html`, `directions.md`, `decisions.md`, a `shots/` folder for reference screenshots, one `round-<n>/` folder of mockups per round, and a `check/` folder for our own screenshots of them.
Before saving, check that the folder is git-ignored (`git check-ignore -q notes/design/<topic>/references.md`), because it holds pictures of other people's sites.
If it is not, ask the user for a yes to add `notes/design/` to `.gitignore`, and stop on a no.
Keep that folder name: the designer can write only in the design folders its role allows.

## 1. Understand

Read before asking: the project's instruction files, README, specs, `.firstwright/project.md`, any `taste.md`, `PRODUCT.md` or `DESIGN.md`, the UI code and its component library.
For a revamp, open the running product and take screenshots of the main screens.

Write `frame.md`:

```
PROJECT: what it is, and its type (see references/sources.md)
PLATFORM: web | iPhone | Android | both phones (for a native app, read references/native-apps.md now)
AUDIENCE: who uses it, where, and how skilled they are
MAIN ACTION: the one thing a visitor must do
NEW OR REVAMP: and what must stay (brand, logo, content, functions)
STACK: framework, styling, component library already in use
REAL MATERIAL: product screens and output, photos, artwork, text and numbers we may use
MOTION: none | light | strong, and why that suits the audience
SCREENS: the main screen, and the one inner screen that matters most (see references/mockups.md)
```

**Which platform.** The user's own words decide first, then the project: its code, its README, its store page.
If neither says, "a website, or an app people install?" is the first question, before any research. Never assume one.
A web app that people open in a phone's browser is web.

Ask the user at most three questions, only about what the files cannot answer and what would change the design.
Good ones: what the product should feel like, a site they admire or dislike and why, what must not change.
Never ask for colour codes or font names.

If a design system already exists and the user did not ask for a new look, stop and say so: use it instead.
If `decisions.md` exists from an earlier round, read it first.

## 2. Research

Read `references/research.md` now: it covers steps 2 and 3.
Brief the designer with `frame.md`, the answers, `decisions.md`, and the full paths of `references/research.md` and `references/sources.md`.
For a native app, this brief and every later one also gets `references/native-apps.md`.

It looks at competitors, the best work in other fields, work outside the web, and components.
Then it brings 6 to 8 candidate sites that fit this project, each opened fully and noted with real values.

- **Fit comes first.** At least half are the same type of product for a similar audience.
  An award, or a place on a list, is never a reason on its own.
- **Say how much each site moves.** Include calm ones, and no more heavy ones than the frame's motion level allows.
- **They differ clearly**, so the user's choice says something.

## 3. The user picks references

Show the candidates as screenshots on one page, never as a written list, each with one line on why it fits.
Ask which 2 or 3 feel right and what they like in each. Their own links are welcome.
If none fit, ask what is missing and research again.
Write the picks and the reasons in `decisions.md`. No design starts before this.
If a question from step 1 stays open, do not guess the answer: let the three directions show different answers to it.

## 4. Three directions

Read `references/mockups.md` now: it covers steps 4 to 7.
The user must be able to judge the whole UI, not only a nice opening.
So each direction, always exactly three, shows the main screen, one inner screen in real use, and a UI kit on one sheet, at desktop and phone width.
A native app is shown at phone size only, with the platform's own habits.

Build them in two stages:

1. A fresh designer run writes three short plans and builds the three main screens. Check them, and redo weak ones.
2. Only when all three main screens pass, another run adds the inner screens and the kits.

- Each direction has one dominant reference from the user's picks, or one the designer can tie to them, and borrows at most two details from others.
  Never blend references equally: the average of strong designs is a safe, generic one.
- Each has one strong main visual, made before the rest of the screen.
- They differ in layout, lettering, colour and kind of main visual.
- Each tells the product's story its own way, with few words.
- Follow common patterns for how things work. Break from them for how things look.
- Take principles, never another brand's logo, artwork, text or exact look.

The plans are the designer's own notes. The user judges pictures, so show the screens.

## 5. Quality check

Two separate checks after each stage, before the user sees anything: does it work, and is it beautiful?
Compare each screen side by side with its reference. Redo a weak one instead of showing it with an excuse.

## 6. Review

The user compares all three on the review page, then picks one, mixes parts, adjusts one or rejects all.
Log every answer with its reason in `decisions.md`, in the user's words.
Reject all goes back to step 2 or 3 for new references. Repeat until the user chooses.

## 7. Finish the chosen one

Only now build the rest of the chosen direction: the full main screen, every component in every state, then the motion.
Show it, and adjust until the user is happy.

## 8. Lock

Read `references/design-system.md` now: it covers steps 8 and 9.
A designer run turns the finished mockup into a short `DESIGN.md` with a small file per group of components in `docs/design/`: colours, type, spacing, components with their library and states, motion, and do's and don'ts.
Never replace an existing `DESIGN.md` without the user's yes.
Nothing is locked until the user approves it.

## 9. Hand over

Point `.firstwright/project.md` at `DESIGN.md`, so every later agent follows it.
The designer agent writes the screen spec for the full UI from it, then the work continues with `firstwright:make-spec` and `firstwright:make-tickets`.
Finished screens are compared with the approved mockup.

The search phrases, reference note and sources by project type are adapted from the ui-research skill by Travis Neuman (MIT, see LICENSE).

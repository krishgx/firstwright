# Mockups, quality check, review and finish

One designer builds all three directions, so it can keep them apart.
Each direction shows enough to judge the whole UI, and no more. The rest is built for the direction the user chooses.

## What each direction shows

| Project | Main screen | Inner screen | UI kit |
|---|---|---|---|
| Website or shop | top of the home page and one full content section | the page that explains or sells most | yes |
| Web app or dashboard | the screen people work in all day, full of believable data; no hero | a detail, form or settings screen | yes |
| Native mobile app | the home screen on an ordinary day | a detail, a form or a step of the main task | yes |

For a native app, read `references/native-apps.md` too: its sizes, platform rules and checks replace the ones here.

A strong opening can hide a design that fails on normal content.
The content section and the inner screen are there to show that, so give them real, ordinary material.

**Two stages, two runs.** Building everything at once spreads the effort thin.

1. **Main screens.** Plans, main visuals and the three main screens. Then both checks.
2. **Inner screens and kits.** Start only when the main session has passed all three main screens.

## Set up

The main session prepares the round:

1. Make `notes/design/<topic>/round-<n>/`, starting at 1. Keep earlier rounds.
2. Copy `assets/review.html` from this skill's folder into it as `index.html`.
3. The server from the reference step already serves the topic folder, so the round is at `/round-<n>/`.
4. Collect real material for the main visuals in `round-<n>/files/`: the logo, artwork, product screenshots, true output from the product.
   Product screens and output show made-up data, never real customers, keys or internal names.
   The designer cannot download files, so fetch what it lists, and record the licence and credit of anything not made for the project.
5. Copy `assets/check.html` into the topic folder, if it is not there yet. Its first lines explain how to use it.
6. Brief the designer with full paths: `frame.md`, `references.md`, `decisions.md`, the `shots/` folder, this file, `references/generic-looks.md`, the round folder and its local address.

Tell the designer that its shell is read-only: it changes files with the Write and Edit tools only.

Tell it how to use its design skill:

- The user's picks decide the direction. The design skill supplies the working process.
- Load the skill's guides for this kind of page and for new work, layout, lettering, colour and strong visuals before building, and its finishing guide before the check. One general page is not enough.
- Skip only its steps that choose a direction, ask the user or run its own review rounds. This skill has those.
- Its rules for finished code, such as no browser screenshots or no web icons in an app, do not count for mockups. Say so in the brief.
- Use one design skill. Several at once pull in different directions.

## Plan

First open every picture of the user's picks with the image reader, and keep opening them while building.
Notes describe a design. Only the picture shows how good it has to be.

Then write three plans in `directions.md`, at most ten short lines each:

```
### Direction <A|B|C>: <short name>
IDEA: one sentence that ties the look to this product and audience
DOMINANT REFERENCE: <name>, and the sharp traits we keep
BORROWED DETAILS: at most two, each with its source
STORY: what this screen says first, and why that angle
MAIN VISUAL: what it is, what it is made from, and how big it is on the screen
LAYOUT:
LETTERING:
COLOUR: which colour owns the screen, and what the others do
MOTION LATER: one line
RISK: the honest downside
```

- The three must differ in layout, lettering, colour and kind of main visual.
  Describe each in one line without naming colours. If two lines could swap places, replace one.
- Check each plan against `references/generic-looks.md`, and against every rejection in `decisions.md`.
- If a plan needs a file that is not there, return the list now with `STATUS: partial`, before building around a gap.

## The main visual

Most generic pages have nothing to look at: a headline, a few icons and a box.
Each direction gets one main visual that a visitor would remember, and it is made first, before the text around it.

Choose in this order, and use a different kind for each direction:

1. The real product at work: a true screen, true output, or a working part the visitor can use.
2. The project's own photos, artwork or logo, treated with ambition.
3. A picture drawn in code for this product: detailed illustration, pattern, texture or shader. Flat icons and box diagrams do not count.
4. Photos or artwork whose licence allows it, with the credit recorded.
5. Lettering so large and well set that it is the picture.

Machine-made images only when the user has agreed to them and a tool for it is already connected.
Never another site's pictures, never a grey box with a label.

Look at the visual alone, at full size. If it is thin, crude or could belong to any product, remake it before going on.

## Stage 1: the main screens

```
round-<n>/
  index.html            the review page
  files/                shared material: logo, product pictures, and code all three use, such as icons
  a/  b/  c/            one folder per direction
    style.css           every colour, size, space and time as a named variable on :root
    home.html           the main screen
    files/              its own fonts and pictures
```

- **Few words.** On the first screen: a headline of at most 10 words, one supporting line of at most 25, the main action, and what the visual needs. Everything else belongs further down.
- **One full section below the opening** of a website, on the same topic in all three, each designed its own way. That makes them fair to compare.
- **Each tells its own story.** The facts are the same and true. The angle, headline and order are not: one may lead with the result, one with the product at work, one with the problem.
- **Text:** use real product text and facts. Where a fact is missing, write a believable line and mark it as a placeholder in a small note.
  Never invent customers, reviews, awards or numbers that look like claims.
- **Good standing still.** Judge and show the design without movement. Motion comes after the choice, so it cannot hide a weak design.
- **Loading:** plain HTML, CSS and a little script. Fonts come from Google Fonts or from `files/`; everything else is in the round folder, so a published copy works too.
- **Sizes:** designed for 1280 px and for 375 px, not a shrunken desktop page. The main visual must also work on the phone.
  A native app has one size, the phone's.
- **Basics that no direction may skip:** readable contrast, visible keyboard focus, 44 px touch targets, labels on fields, and reduced motion respected.

Then fill in the `directions` block at the top of `index.html`: name, idea, why, risk and reference links.
Write every `<` in a value as `\u003c`, so no text can end the block and run as HTML.
Run the checks below, return, and stop. Stage 2 is another run.

## Stage 2: inner screens and kits

Open the finished main screens first. They set the level and the rules: use the same `style.css`, and add a value only when a new need appears.

```
  a/  b/  c/
    inner.html          the inner screen, in use, with believable data
    parts.html          the UI kit on one sheet
```

- **Inner screen:** the same topic in all three. It must work for reading and doing, so it is quieter than the opening, but anyone can tell it is the same product.
  Quieter means: what people came to read or do takes the most space, and a drawn visual takes at most half of what it has on the main screen.
- **Drawings may grow.** A script that draws the main visual may be extended for new states. Open the main screen again afterwards, because it uses the same script.
- **A code to scan** is dark on light, at least 240 px wide, with an empty edge of four of its small squares on every side.
  Try it: point a phone's camera at it, or use the browser's own `BarcodeDetector` where there is one.
- **UI kit:** one designed sheet, not a list of leftovers. Colours with their jobs, the lettering scale in real words, buttons, menu, tabs, form fields, a card or table, a message or popup, and the signature component.
  Show normal, hover, focus and disabled for the controls, as fixed pictures beside each other, so nobody has to touch them to see them.
  Show the signature component in its hardest case as well: the longest number, the longest name, the fullest list. A design that only works with one short value fails here, not after the choice.
  Show the inner screen's other states small, such as used, expired, empty or no network. A state that shows a code keeps the code at full size.
  The full versions come after the choice.
  Name the library that would build each part in small print.
- A stock part beside a strong opening is the usual way to look generic. Every part is drawn in the direction's own style.

Add the screens to `labels` in the review page, with the names this project uses, such as `"inner": "How it works", "parts": "UI kit"`.
Then run both checks again on the new pages.

## Check before the user sees it

Two checks, never merged. A page can pass the first and still be dull.

**Does it work?** For each screen at 1280 px and at 375 px: no sideways scroll, nothing cut off or overlapping, no missing font or picture, no script error, readable contrast.
If a screenshot is black or empty, wait and retake it.
Look at the full length of long pages, such as the kit: `check.html?pages=round-<n>/a/parts.html&size=1280x800` shows them one screen beside the next.
It reports sideways scrolling only, so look at every frame for cut or covered text.
Save our own screenshots in the topic folder's `check/`, named like `round-1-a-home.png`. In the round folder they would be published with it.

**Is it beautiful?** For each screen, open its screenshot and the screenshot of its dominant reference, one after the other, at the same size.
When the reference is cut off, compare the part that both show.

1. Would our screen look out of place in the same gallery? Name what is weaker: visual, lettering, space, colour or finish.
2. Is there one thing you would remember an hour later?
3. With another logo, could this be any competitor?
4. Do the sharp traits from its plan still show, or did they turn safe?
5. Go through `references/generic-looks.md` and answer its final questions.
6. Last, look at all three side by side in the review page. If two open the same way, or share the place and size of a big element, change one.

Fix the weakest thing first, and look again. If a direction still falls short after two repairs, start that screen again from a different layout or visual.
Do not polish a weak idea.

The designer returns, for each direction: which guides and pictures it opened, what is still weaker than the reference, anything left as a placeholder, and any check that still fails.

Then the main session does the beauty check itself with fresh eyes, on full-size screenshots at both sizes, and sends weak ones back with one precise reason each.
Do not show a direction you would have to apologise for.

## Show it

- Give the user the local address of the round. The local page is the source of truth.
- In Claude Code, offer a private artifact as well, and publish it only after the user's yes.
  First name what is in `files/`, because product screens leave the machine with it.
  Publish only the round folder, so `shots/`, `check/`, `references.md` and `decisions.md` stay here.
  Open the published copy once, and say so if anything looks different there.
- Say that every other page will be made from these parts, and that motion and the remaining pages come after the choice.
- Give one line per direction: its idea and its risk. Recommend one only when you can say why it is better for this audience.

## Review with the user

Ask one question with these four answers, and accept free text:

- **Pick one:** go to the Finish step.
- **Mix:** for example the layout of A with the lettering of B.
  Name which direction leads and what it borrows, then build that single version as the next round and show it beside the ones it came from.
- **Adjust one:** change only what the user named, and show it again.
- **Reject all:** ask what felt wrong, in one question. Then go back for new references when the taste was wrong, or build again from the same picks when the work was weak.

After every answer, add to `decisions.md`:

```
## Round <n>, <date>
A <name>: rejected | kept | mixed
Reason, in the user's words:
Avoid next time: the trait, not only the example
Keep: anything they liked
```

After a full rejection:

- No new plan may reuse a rejected layout, main visual or trait listed under "Avoid next time".
- Say in one line how each new direction answers the reasons given.
- After two full rejections in a row, stop building. Show new candidate sites, ask which feel right and why, and start again from those.

There is no limit on rounds. Only the user ends them.

**Learn the user's taste.** When a reason would hold for other projects too, offer to save it as one line in `taste.md`: the project's (`.firstwright/taste.md`) or the user's own.
Save only after a yes, keep the file under its size limit, and write the rule, not the story: "No text-only first screens", not "disliked round 1".

## Finish the chosen one

Copy only the chosen direction into the next round folder, keep its letter, and complete it there.
Give each part below its own designer run, in this order, and check it before the next one starts.

If the user chooses early, before stage 2, stop work on the other two at once. The inner screen is then built here.

- **The full main screen,** first to last section. The rest of the page keeps the level of the opening: each section gets its own reason, shape and rhythm.
- **The inner screen,** if it is not there yet, by the rules of stage 2.
- **The complete kit** in `parts.html`: every component the known screens need, in every state that applies to it: normal, hover, focus, pressed, disabled, loading, empty, error and success.
- **The inner screen's other states,** at full size.
- **Motion last,** within the level in `frame.md`. Each movement explains a change, answers an action or gives one good opening moment. It stops with reduced motion.
- List only this direction in the review page.

Run both checks again on every page, then show it to the user and adjust until they are happy.

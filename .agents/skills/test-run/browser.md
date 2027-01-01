# Browser tests

Saved tests first.
A saved test runs again tomorrow in seconds; clicking by hand is gone when you finish, and uses up your turns.

## Order

1. **Ready?** Check in this order, before anything else: the port is free or the right app answers, signing in works for a test user, and screenshots can be saved in your folder.
   Most lost runs stop here.
2. **Saved tests**: run the ones for the changed screens, then the whole browser suite.
3. **Gaps**: write a saved test for each acceptance check that has none.
4. **A short look**: open the changed screens yourself, for what a test cannot judge: spacing, cut text, odd motion.
   About 10 actions in the live browser for the whole run.
5. Every mistake you find by hand becomes a saved test.

When a web project has no saved browser tests, do not replace them with clicking.
Look at the main path, and report the setup as missing: a developer adds it with the first milestone that has screens.

## What to cover for a changed screen

- The main path, from the first click to the result, and the result again after a reload.
- Bad paths: an empty form, wrong input, a slow network, an error from the server, a double click, back.
- Widths: 375, 768 and 1280. Nothing scrolls sideways, nothing is cut off.
- Keyboard only: you can reach everything, see where you are, and leave every dialog.
- An automatic accessibility check, when the project has one.
- The console and failed requests: both are empty, or explained.
- Dark mode, when the project has one. For the main screens only.

## How to write a saved test

- Find things the way a user does: by role, label or visible text. A test id only when there is nothing better.
- Wait for something to happen, never for a number of seconds.
- Each test makes its own throwaway user and data, with a unique name, and deletes them afterwards, also when it fails.
- Desktop and phone for all tests, other variants only for the main ones.
- Each run has a results folder of its own. Keep traces and recordings only for failures.
- Run a new test 3 times before you trust it (Playwright: `--repeat-each=3`).

## Live browser

- One tester at a time: a second one changes the page under your hands. Is the page suddenly another one? Stop, and report it.
- Ask many things of a page in one call, instead of one by one.
- Scroll through the page and let motion end before a screenshot.
- Never build in the folder where the test server runs: the page can reload without end. Use the running server, or build in a copy.

## Looks

To say that a screen looks right, you need something to compare it with: an earlier picture, a design, or a rule in the brief.
Without one, give the picture and call the look "inconclusive".
That is not a PASS, and a mistake that anyone can see, such as overlapping text, is still a FAIL.

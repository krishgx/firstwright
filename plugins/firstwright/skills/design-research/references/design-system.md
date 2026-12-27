# Lock the design system and hand over

The chosen direction becomes `DESIGN.md` at the project root.
It follows the open DESIGN.md format (github.com/google-labs-code/design.md), so other design tools can read it too.

## Before writing

- Look for an existing `DESIGN.md`. Never replace an existing `DESIGN.md` without the user's yes: show what would change, and offer to replace, merge or keep it.
  When it is replaced, save the old one as `notes/design/<topic>/DESIGN-before.md` first.
- The chosen direction's `parts.html` must show every component below in every state. Complete it first if it does not: the user approves by looking at it.

Brief a designer run with the chosen round folder, its plan in `directions.md`, `decisions.md`, this file and any existing `DESIGN.md`.
If its design skill has its own way to write `DESIGN.md`, use it, as long as the result has everything below.

## One short file, and a small one per group

An agent reads `DESIGN.md` for every UI task, so it holds only what every task needs. A long file gets skimmed.

```
DESIGN.md             named values, main rules, and the list of parts
docs/design/
  actions.md          buttons, links, commands
  forms.md            fields, select, checkbox, switch
  navigation.md       menu, tabs, lists of links, footer
  messages.md         alerts, dialog, tooltip, loading, empty
  <more groups>       only when the project has them, such as data.md or mascot.md
```

- Aim for 20,000 characters in `DESIGN.md` and 12,000 in each part file. These are guides, not targets to hit.
  A little over is fine: do not spend time trimming sentences. Well over means a section belongs in a part file.
- Write the files split from the start. Splitting a finished long file later means writing everything twice.
- Each part file starts with its own `components:` block between `---` lines, then describes those components.
- Each component lives in exactly one file. Shared values stay in `DESIGN.md`; a part file only uses their names.
- The Components section of `DESIGN.md` is a table: what you are building, and which file to read first.
  Name each file by its path, `docs/design/<name>.md`. Put this line above it: "Read the file for every part you use before you build it."
- A small project with few components keeps everything in `DESIGN.md`, as long as it stays short.

## What it contains

Take every value from the chosen mockup's `style.css` and pages, never from memory.
If the mockup uses a one-off value, decide: make it a named value, or remove it.

First the named values, in the block between `---` lines at the top: `colors` (one must be called `primary`), `typography`, `rounded`, `spacing` and `motion`. The `components` are in the part files.
A component may use only names that are defined, written like `{colors.primary}`.
Write hover, focus and other states as their own entries, such as `button-primary-hover`.

Then these sections, in this order. Leave one out only when it does not apply.
For a native app, `references/native-apps.md` says what changes.

| Section | What it must settle |
|---|---|
| Overview | The idea, who it is for, the one thing people remember, and what it must never look like |
| Colors | Each colour's single job, which pairs may carry text, and dark mode if there is one |
| Typography | Families with fallbacks and licence, the scale, and the job of each size |
| Layout | Grid, widths, spacing rhythm, density, and what changes at 375, 768 and 1280 px |
| Elevation & Depth | How layers are shown, or that there are none |
| Shapes | Corners, borders and any recurring form |
| Motion & Micro-interaction | What moves, how long, which curve, and what happens with reduced motion |
| Voice & Content Strategy | Tone, button wording, errors and empty states, with one good and one bad example each |
| Components | The table of part files |
| Do's and Don'ts | Short rules, including the traits the user rejected |

**The part files.** Cover every part in `parts.html` and every part the known screens need.
For each one: its job, its source library or "own", variants, sizes, the states that apply to it (normal, hover, focus, pressed, disabled, loading, empty, error and success), keyboard use, and motion.
Name the one base library, and say how far its default look must change.

Write for someone who never saw the mockups: exact values, and a reason for each rule that is not obvious.
Do not name private paths, reference sites or other brands: this file is shared with the project.

## Check and approve

1. The main session runs the checker, because the designer cannot:
   `python3 <this skill's folder>/scripts/join_design.py . > <temp folder>/joined.md`, then `npx -y @google/design.md lint <temp folder>/joined.md`
   The first command joins the files, and stops when a part is missing, doubled, malformed or not named in `DESIGN.md`.
   It prints how many components it joined: compare that with the kit.
   With everything in `DESIGN.md`, check that file directly.
   It downloads a small tool from npm, so tell the user the first time.
   If Node is missing, or the user says no, skip it and check by hand that every name resolves and every text pair has enough contrast.
2. Fix every error.
   The checker lets weak contrast pass, so here a contrast warning counts as a failure: fix it.
   Fix a missing `primary` too. An unused name is fine when a section explains it.
3. Compare `DESIGN.md` with the mockup's `style.css`: no value may differ.
4. The main session asks the user to approve, showing `parts.html` and five plain lines: colours, type, spacing, components and motion.
   Nothing is locked until the user says yes. Log the approval in `decisions.md`.

## Hand over

1. Add one line to `.firstwright/project.md`: UI follows `DESIGN.md` and the part files it names, and the approved mockup is `notes/design/<topic>/round-<n>/<a|b|c>/`.
   Every later agent then finds it without being told. Keep that file inside its size limit.
2. The designer writes the screen spec for the full UI from `DESIGN.md`: every screen, its states, and which components it uses.
   It goes in `docs/design/screens/<name>.md`, apart from the part files.
   It adds no new look. A part that does not exist yet goes into its part file first.
3. Continue with `firstwright:make-spec`, then `firstwright:make-tickets`.
   The first ticket puts the named values and the base components into the code. Screen tickets are blocked by it.
4. Every UI brief gives the full path of the mockup, because `notes/` is not copied into new worktrees.
5. When screens are finished, compare each with `DESIGN.md` and the approved mockup at 1280 and 375 px.
   A difference is a finding to fix, or a decision for the user, never a silent change.

## Later changes

`DESIGN.md` changes first, then the code.
A new component or state that follows the rules needs only an entry in its part file.
A new colour, typeface, spacing scale or base library needs the user's yes.
A wish for a new look starts this skill again from step 1.

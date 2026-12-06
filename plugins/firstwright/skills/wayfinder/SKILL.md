---
name: wayfinder
description: Plan a huge or foggy chunk of work, more than one session can hold, as a map of decision tickets resolved one at a time. Use only when the destination itself is unclear.
---

# Wayfinder

A loose idea has arrived, too big for one session and wrapped in fog: the way from here to the **destination** is not visible yet.
Wayfinding finds that way instead of charging at the destination.
This skill charts the way as a **map**, then works its **decision tickets** one at a time until the route is clear.
A decision ticket is a question whose resolution is a decision, not a slice of a build to execute.

The destination differs per effort, and naming it is the first act of charting, because it shapes every ticket.
It might be a spec to hand off, a decision to lock before planning starts, or a change made in place such as a data migration.
The map is domain-agnostic: engineering work, course content, or anything with the same shape.

## Plan, don't do

Wayfinder is **planning** by default.
Each ticket resolves a decision, and the map is done when nothing is left to decide before someone does the work.
The pull to just do the work usually means you have reached the edge of the map and it is time to hand off.
An effort can override this in the map's **Notes** and carry execution into the map, but without that, produce decisions, not deliverables.

## Refer by name

Every map and ticket has a **name**: its title.
In everything the user reads (narration, the map's Decisions so far), refer to it by that name, never by a bare id or slug.
The id or link rides inside the name, never in place of it.

## Where things live

- **The map** is one Markdown file in the project's private notes folder: `notes/wayfinder/<effort>/map.md`.
  When the project has no `notes/` folder, ask the user once where private notes go and suggest a git-ignored folder.
- **The tickets** live in the project's ticket tracker, published with `firstwright:make-tickets`.
  Each effort is one milestone named `Wayfinder: <effort>`, and each decision ticket is a slice of it with its blocking edges.
  Read `firstwright:make-tickets` for the tracker operations (create, list ready, move, add a note); use only those operations, never the tracker's files directly.
- Assets made while resolving a ticket (research notes, prototypes) live in the private notes folder and are linked from the ticket, not pasted in.

### The map file

The whole map at low resolution, loaded once per session.
Open tickets are **not** listed in it: they are found through the tracker's ready list.
The map is an **index**, not a store: a decision lives in exactly one place, its ticket, and the map only gists it and links to it.

```markdown
# Wayfinder: <effort>

Milestone: <tracker id or link of the milestone>

## Destination

<What reaching the end of this map looks like: the spec, decision or change this effort is finding its way to. One or two lines; every session orients to it before choosing a ticket.>

## Notes

<Domain, skills every session should load, standing preferences for this effort.>

## Decisions so far

- <ticket name, with its id or link>: <one-line gist of the answer>

## Not yet specified

<In-scope fog you cannot ticket yet; see "Fog of war".>

## Out of scope

<Work ruled beyond the destination; see "Out of scope".>
```

### Tickets

Each ticket body is the question, sized to one agent session, with its type on the first line:

```markdown
Type: research | prototype | grilling | task

## Question

<The decision or investigation this ticket resolves.>
```

The answer is not part of the body; it is recorded as a note on resolution.

- **Claim** a ticket by moving it to in progress, **before** any work, so parallel sessions skip it.
- **Blocking** uses the tracker's blocking edges.
  A ticket is unblocked when every ticket blocking it is done.
- The **frontier** is the tracker's ready list for the milestone: open, unblocked, unclaimed tickets.

## Ticket types

Every ticket is either **HITL** (worked with a human who speaks for themselves) or **AFK** (driven by the agent alone).
A HITL ticket only resolves through that live exchange; the agent never answers the human's side itself.

- **Research** (AFK): reading docs, third-party APIs or local resources to surface a fact a decision waits on.
  Resolved by a subagent that calls the Skill tool for `firstwright:research`.
  Use when knowledge outside the working directory is needed.
- **Prototype** (HITL): a cheap, rough, concrete artifact to react to (an outline, a stub, UI or logic code).
  Use a prototyping skill when one is installed; otherwise build the smallest throwaway artifact that answers the question.
  Link the prototype from the ticket.
  Use when "how should it look" or "how should it behave" is the key question.
- **Grilling** (HITL): conversation, and the default type.
  Call the Skill tool for `firstwright:grill-docs` in a repo, or `firstwright:grill` when there is no repo.
- **Task** (HITL or AFK): manual work that must happen before a decision can be made, such as signing up for a service so its API can be judged, or moving data so its shape can be seen.
  This is the one type that does rather than decides, and it earns its place by unblocking a decision.
  The agent drives it alone where it can; otherwise it hands the user a precise checklist.
  Its answer records what was done and any facts later tickets depend on (where credentials live, new URLs, row counts).

## Fog of war

The map is deliberately incomplete: do not chart what you cannot see yet.
Beyond the live tickets lies the **fog**: decisions you can tell are coming but cannot pin down, because they hang on open questions.
Resolving a ticket clears the fog ahead of it and graduates whatever is now specifiable into new tickets.

The map's **Not yet specified** section holds that dim view: the suspected question, the area to revisit.
Everything there is in scope, just not sharp enough to ticket.

**Fog or ticket?** The test is whether you can state the question precisely now, not whether you can answer it now.
- Ticket it when the question is already sharp, even if it is blocked.
- Leave it in **Not yet specified** when you cannot phrase it that sharply yet.
  Do not pre-slice fog into ticket-sized pieces: one patch may become several tickets, or none.

**Not yet specified** excludes what is decided, what is already a ticket, and what is out of scope.

## Out of scope

The destination fixes the scope, so work beyond it is **out of scope**, not fog.
It goes in the map's **Out of scope** section and never graduates; it returns only as a fresh effort if the destination is redrawn.

When an existing ticket turns out to sit past the destination, move it to done with a note saying it is out of scope and why, and add one line to **Out of scope** linking it.
It stays out of **Decisions so far**, which records the route actually walked.

## Invocation

Two modes.
Either way, **never resolve more than one ticket per session**, except research tickets.

### Chart the map

The user invokes this with a loose idea.

1. **Name the destination.** Grill the user (`firstwright:grill-docs` in a repo, `firstwright:grill` otherwise) to pin down the spec, decision or change this map is finding its way to.
   The destination fixes the scope, so settle it first.
2. **Map the frontier.** Grill again, **breadth-first** this time: fan out across the whole space, surfacing the open decisions and the first steps takeable now.
   If this surfaces no fog (the way is already clear and the work fits one session), you do not need a map: stop and ask the user how to proceed.
3. **Write the map file** with Destination and Notes filled in, Decisions so far empty, and the fog sketched into **Not yet specified**.
4. **Publish the tickets you can specify now** with `firstwright:make-tickets`: one milestone named `Wayfinder: <effort>`, the decision tickets as its slices with their blocking edges, each body in the ticket shape above.
   Record the milestone's id or link at the top of the map file.
5. **Start the research.** For each research ticket, start a subagent with a fresh context that calls the Skill tool for `firstwright:research` to resolve it, in parallel.
   Each saves its note under the private notes folder and adds a note to its ticket pointing to it.
6. Stop: charting is one session's work and hand-resolves nothing.

### Work through the map

The user invokes this with a map (its effort name or file).
A ticket is optional: without one, you pick the next decision, not the user.

1. Load the **map file**: the low-resolution view, not every ticket body.
2. Choose the ticket: the one the user named, otherwise the first ticket in the milestone's ready list.
   **Claim it** before any work.
3. Resolve it as its `Type:` line says (see "Ticket types").
   Zoom as needed: read any related or done ticket on demand, and load the skills the map's **Notes** names.
   If in doubt, grill.
4. Record the resolution: add the answer to the ticket as a note, move it to done, and add a line to the map's **Decisions so far**.
5. Add newly surfaced tickets to the milestone with their blocking edges, and graduate any fog the answer made specifiable, removing it from **Not yet specified**.
   If the answer shows a ticket sits beyond the destination, rule it out of scope instead of resolving it.
   If the decision invalidates other tickets, update or close them with a note.

The user may work unblocked tickets in parallel, so expect other sessions to change the tracker at the same time.

## When the way is clear

When no tickets remain and **Not yet specified** is empty, the map is done.
If the destination is a build, hand off to `firstwright:make-spec`, then `firstwright:make-tickets` for the build tickets.

Adapted from the wayfinder skill by Matt Pocock (MIT, see LICENSE).

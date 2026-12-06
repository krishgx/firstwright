---
name: grill-docs
description: Relentless interview to sharpen a plan, which also records the glossary and decision notes as it goes. Use in a repo when decisions are still open.
---

Call the Skill tool for `firstwright:grill` and run the interview with it.
Record terms and decisions in the project's docs as they settle, not at the end.

## Recording

When a `domain-modeling` skill is installed, call the Skill tool for it too and record terms and decisions with it.
It is optional: when it is not installed, say so once and record them yourself in the same files, as follows.

- **Glossary:** one entry per domain term the user settles, with a one-sentence definition and any terms to avoid in its place.
  Use the glossary's words in your questions from then on.
- **Decision notes:** one short numbered note per decision that is hard to reverse, surprising without context, or the result of a real trade-off.
  Each note gives the context, the decision and its consequences in a few sentences.
  Skip decisions that are easy to change or obvious.

## Where the docs go

Put the glossary and decision notes where the project's instruction file (CLAUDE.md or AGENTS.md) says.
When it says nothing, use `GLOSSARY.md` at the repo root and `docs/adr/`.
A project whose docs folder is public names a private location instead, such as `notes/domain/`.

Adapted from Matt Pocock's `grill-with-docs` skill (MIT, see LICENSE).

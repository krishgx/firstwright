# Role table text

The policy hook builds the role table from `roles.json` and takes each row's text from this list.
Roles whose option is off are dropped.
Format: `- <role key> | <short name> | <does> | <edits> | <turn cap>`.

- fullstack-developer | developer | implements plans, specs and fixes | code; no git or deploy | 40
- surgeon-reviewer | reviewer | diff review incl. security basics, ship verdict | none | 25
- test-automator | tester | build, lint, tests, browser checks; writes tests when asked | test files | 40
- ui-designer | designer | UI spec and design direction | design docs | 40
- security-reviewer | security reviewer | separate pass, only on its triggers | none | 25

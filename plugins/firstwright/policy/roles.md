# Role table text

The policy hook builds the role table from `roles.json` and takes each row's text from this list.
Roles whose option is off are dropped.
Format: `- <role key> | <short name> | <does> | <edits> | <turn cap>`.

- fullstack-developer | developer | builds briefs & fixes | code; no git/deploy | 55
- surgeon-reviewer | reviewer | diff + security basics, verdict | none | 35
- test-automator | tester | build, lint, tests, browser | test files | 55
- ui-designer | designer | UI spec & direction | design docs | 55
- security-reviewer | security reviewer | separate pass on triggers | none | 35

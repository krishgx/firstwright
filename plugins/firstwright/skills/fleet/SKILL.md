---
name: fleet
description: "For Claude Code only: show, build or change the firstwright team by chatting, meaning which tool (Claude, Codex or Antigravity), model and effort each helper uses. Use when the user asks which model or tool a helper runs on, wants a cheap, strong or mixed team, wants a helper on another tool or model, wants to switch presets, or runs /firstwright:fleet."
---

# firstwright team

A preset is a named team in `fleet.conf`: one line per helper with its tool, model and effort.
The helpers are `developer`, `reviewer`, `tester`, `designer` and `security`.
Work with the script below and never edit the file by hand for something that a command does.
Save nothing before the user says yes to the exact lines.

## 1. Show the team

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/fleet.py" show
```

Tell the user the preset and what each helper runs on, with any mistake it lists.
`show --json` also has every saved preset and the file each line is in.
If the user only wanted to look, stop here.

## 2. Work out the wished team

Take what you can from the user's words, and start from the present team for helpers they did not name.
Ask only what is still open, in one round of `AskUserQuestion` at most.
Include whether it is for all projects (`user`) or only this one (`project`) when that is unclear.
A team with another tool can only be saved in the user's own file (`--scope user`), so that a downloaded project cannot send code somewhere.
For this project only, create it without `--use`, then run `use NAME --scope project`.

- **Cheap**, with Claude: `sonnet, medium` for developer and designer, `sonnet, high` for reviewer and security, `haiku` for tester.
  Reviewer and security keep a high effort, because they catch the mistakes of the others.
- **Strong**, with Claude: `opus, high` for developer, designer and security, `opus, xhigh` for reviewer, `sonnet, high` for tester.
- **Mixed**: the tool the user named for the helpers they named, and Claude for the rest.

Give no prices, and do not claim that another tool is cheaper or better.
Claude models are `opus`, `sonnet`, `haiku`, `fable` and `session` (the model of this session).

For each other tool in the team, run both commands:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/fleet.py" models codex|antigravity
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/outside.py" ready codex|antigravity --json
```

- Take model names only from the first one, never from memory.
  If there is no list, say why and ask the user for the exact name; it is saved as unchecked.
- Codex takes one of the efforts listed for the model, or `default`.
  Antigravity takes no effort, because it is part of the model name.
- The second one exits with 0 when the tool is ready.
  Otherwise pass on its reason, and say that Claude does that job until the tool is ready.

## 3. Show it and ask for a yes

Show the preset as the lines of the file: `[NAME]`, then one line per helper such as `developer = claude, sonnet, medium`.
Say these before the question when they apply:

- **First use of another tool** (no saved preset names it yet): the brief and the code that the helper reads go to that tool's provider.
- **Tester or designer outside Claude**: browser tools may be missing there.
- **A team for all projects, while `use.scope` in `show --json` is `project`**: the project's file decides here, so it will change too, and other people on the project do not have this preset.
  Offer to save the team in the project instead.

## 4. Save after the yes

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/fleet.py" create NAME "HELPER=TOOL, MODEL, EFFORT" ... --scope user|project --use
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/fleet.py" set HELPER "TOOL, MODEL, EFFORT"
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/fleet.py" use NAME
```

- `create` makes a new team and puts it in use; it needs a name that is not taken.
- `set` changes one helper in the preset that is in use.
- `use` switches to a saved preset, and `use default` turns presets off.

If the script refuses, nothing was saved: pass on its reason, correct the lines and ask again.
A refusal after "was saved" means that only the last step failed: run `use NAME` again.
Tell the user the file it names, any model it calls unchecked, and that the change counts from the next helper that starts.
When it prints how to start a helper in another tool, do it that way from now on in this session.

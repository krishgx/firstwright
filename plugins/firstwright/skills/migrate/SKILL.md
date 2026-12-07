---
name: migrate
description: Remove an older hand-installed agent setup that firstwright replaces (old agents, policy import, guard hooks, cleanup job, CLI, panel and personal skill copies), one confirmed piece at a time, with a backup of each piece and a way to restore it all. Use when the user runs /firstwright:migrate, when the doctor reports a hand-installed setup, or when the user wants to undo a migration with `/firstwright:migrate restore <backup>`.
---

# Migrate from a hand-installed setup

Only the main session runs this skill; never hand it to an agent.
The script acts only on the piece ids you pass, and only on pieces it still finds; it never removes anything else.
Every piece is backed up under `~/.config/firstwright/backups/<backup>/` before it is removed.

Below, `$M` stands for `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/migrate.py"`.
Write the full command each time, since shell variables do not carry over between commands.

## Steps

1. Run `$M plan --json`.
   If `pieces` is empty, tell the user there is nothing to migrate and stop.
   Keep `backup_name`: every later call in this migration uses it, so one restore undoes everything.
2. Personal policy leftovers, when `old_policy` is set:
   - Read that file, and read the plugin's policy in `${CLAUDE_PLUGIN_ROOT}/policy/` (`core.md` and `claude.md`).
   - Propose, as plain lines, only the old rules that are personal to the user and that the plugin policy does not carry; never invent rules or copy firstwright's own rules.
   - Show the exact text and ask whether to add it to the user's policy addendum (`~/.config/firstwright/policy.md`); the user may edit it first.
   - Only on an explicit yes, pipe that exact text to `$M addendum --backup <backup_name>` on stdin.
     On no, write nothing.
3. Show the pieces as a numbered list: label, path and what removal does (`removal`).
   Ask the user to confirm each piece; they may confirm several by number at once, but never assume a yes for a piece they did not name.
   A skill link is removed as a link only; its target is never touched.
4. Run `$M remove --backup <backup_name> --dry-run <id> ...` with only the confirmed ids and show the output.
   Then run it again without `--dry-run`.
   If the user confirms more pieces later, use the same backup name.
5. Report what was removed, any warning lines, the backup folder, and how to undo: `/firstwright:migrate restore <backup_name>`.
   Suggest restarting Claude Code so removed hooks, agents and the old panel stop loading.

If the script refuses (a piece is no longer found, or a backup name is already used for that piece), report its message as it is and change nothing by hand.

## Restore

`/firstwright:migrate restore <backup>` puts back every piece in that backup, including re-loading the launchd job.
1. Run `$M restore <backup> --dry-run` and show the output.
2. On yes, run `$M restore <backup>` and report its output.

Restore checks every piece first and changes nothing if any piece would conflict:
- a removed file, folder or link is put back only where nothing is now, or where an identical copy already is;
- an edited file (settings JSON, the user CLAUDE.md, the policy addendum) gets its original bytes when it is unchanged since migrate; when it changed since, only the removed keys, hooks or lines are added back, and restore refuses if any of them is present again.
Restore also refuses a backup whose manifest is unreadable or names a piece or path migrate would not have written.
On a refusal, show the message; the user decides how to resolve it, then run restore again.

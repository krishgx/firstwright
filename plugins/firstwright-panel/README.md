# firstwright-panel

A firstwright add-on: a mod that registers `/firstwright` and opens one pane.
The pane shows plugin options, editable workflow defaults (`worktrees: auto | ask`, `keep_main_clean`), each agent's skill slots (visual skill clipping), and the doctor result.
Plugin options are changed in Claude Code's `/config`; workflow defaults and skill slots are edited right in the pane.
Every value and action comes from the core's scripts run directly with `python3` and `--json` (`doctor.py`, `skills_cmd.py`, `config_cmd.py`); the pane holds no firstwright logic.
The pane finds the core through `claude plugin list --json`; set `FIRSTWRIGHT_CORE_DIR` to a core plugin folder to point it elsewhere.

Install (this also installs the firstwright core):

```
/plugin marketplace add krishgx/firstwright
/plugin install firstwright-panel@firstwright
```

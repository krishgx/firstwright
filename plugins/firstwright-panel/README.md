# firstwright-panel

A firstwright add-on: a mod that registers `/firstwright` and opens one pane.
The pane shows the active options, each agent's skill slots, the doctor result and an eject form.
Options are changed in Claude Code's `/config`; the pane only shows them.
Enter on a slot to choose another skill for it at user or project level.
Every value and action comes from the core's scripts run with `--json` (`doctor.py`, `skills_cmd.py`, `eject.py`); the pane holds no firstwright logic.
The pane finds the core through `claude plugin list --json`; set `FIRSTWRIGHT_CORE_DIR` to a core plugin folder to point it elsewhere.

Install (this also installs the firstwright core):

Install (this also installs the firstwright core):

```
/plugin marketplace add krishgx/firstwright
/plugin install firstwright-panel@firstwright
```

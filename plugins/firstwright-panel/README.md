# firstwright-panel

A firstwright add-on: a mod that registers `/firstwright` and opens one pane.
The pane has four parts:

- **Fleet**: the active preset of `fleet.conf` with each helper's tool, model and effort.
  Switch the preset, or change a helper in it.
  Without a preset file, a button creates one.
- **Settings**: every setting of `firstwright.conf`, with its value and where it comes from.
  Change it for all your projects (user) or for this one (project).
  While you have no such file, a button moves your older settings into one.
- **Skill slots**: which skill each agent loads for its slots.
- **Doctor**: the result of the install checks.

Mistakes in the two files show at the top of their part, with the file and the line.
You can also edit both files by hand; the pane shows where they are.

Every value and action comes from the core's scripts run directly with `python3` (`fleet.py`, `settings.py`, `skills_cmd.py`, `doctor.py`); the pane holds no firstwright logic.
Fleet and Settings need the firstwright core 0.8.0 or newer; with an older core the other parts still work.
The pane finds the core through `claude plugin list --json`; set `FIRSTWRIGHT_CORE_DIR` to a core plugin folder to point it elsewhere.

Install (this also installs the firstwright core):

```
/plugin marketplace add krishgx/firstwright
/plugin install firstwright-panel@firstwright
```

# firstwright-mintask

A firstwright add-on that tracks tickets on a mintask board.
It ships the `firstwright-mintask:tracker` skill and a stdlib script that runs the tracker contract through `mt --json`.
Set the firstwright `tracker` option to `mintask`; the first publish asks once for the board's project key and saves it as `mintask.project` in the project's `.firstwright/config.json`.
It needs the mintask CLI installed and logged in.

Install (this also installs the firstwright core):

```
/plugin marketplace add krishgx/firstwright
/plugin install firstwright-mintask@firstwright
```

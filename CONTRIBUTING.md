# Contributing

Bug reports and pull requests are welcome.

## Report a bug

Use the [bug report form](https://github.com/krishgx/firstwright/issues/new/choose).
For a security problem, follow the [security policy](SECURITY.md) instead.

## Propose a change

For anything larger than a small fix, open an issue first, so that nobody builds something that does not fit.
firstwright stays small on purpose: a new hook, add-on, setting or supported tool needs a good reason.

1. Fork the repository and make a branch.
2. Make the change with a test that fails without it.
3. Run the checks in the [README](README.md#development).
4. Open a pull request that says what changes for the user and how you tested it.

[Development](docs/development.md) explains the folders, how to try a change without installing it, and which files are generated.

## Rules for the code

- Python scripts that ship use only the standard library and run on Python 3.9.
- The core makes no network calls.
- Some files are generated. Edit their source and run the script that writes them.
- The guard, the policy and the doctor have size limits, and the tests check them.
- A guard change must not allow a command that was refused before, unless that is the point of it. Then list the command with a reason, as [Guard changes](docs/development.md#guard-changes) explains.

# firstwright-github

A firstwright add-on that tracks tickets in GitHub Issues through the `gh` CLI.
It ships the `firstwright-github:tracker` skill and a stdlib Python script implementing all six operations of the firstwright tracker contract using GitHub Milestones, sub-issues (`--parent`), native dependencies (`--add-blocked-by`), hidden `<!-- fw-ref: ... -->` markers, issue comments, and status labels (`fw:backlog`, `fw:todo`, `fw:in_progress`, `fw:in_review`, `fw:done`) plus open/closed state.

Set the firstwright `tracker` setting to `github`.
By default it uses the current repository's GitHub remote.
To pin another one, set `github_repo = owner/repo` under `[tickets]` in the project's `.firstwright/firstwright.conf`, or run `tracker_github.py set-repo OWNER/REPO`, which does the same.
A repository saved earlier as `github.repo` in `config.json` keeps working.
It needs the GitHub CLI (`gh`) installed and logged in.

Install (this also installs the firstwright core):

```text
/plugin marketplace add krishgx/firstwright
/plugin install firstwright-github@firstwright
```

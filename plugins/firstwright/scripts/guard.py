"""PreToolUse guard for firstwright roles (Bash, Edit, Write, MultiEdit, NotebookEdit).

Defense in depth on top of tool allowlists and prompts; not a sandbox.

Threat model: the guard stops honest out-of-role actions and common mistakes; it is not a
sandbox against an agent hunting for bypasses. It therefore stays small and strict: long
options must be spelled in full, readonly roles reach package managers and build tools only
through a short per-tool verb list, and publish, version, registry and account verbs are
denied for every role.

Dispatch: the main session (no `agent_type`) and agents firstwright does not own pass
silently. A firstwright role gets the mode roles.json sets for the tool:
  Bash        readonly  inspect and run checks; no repo, git, dependency or deploy changes,
                        and no file changes outside scratch
              exec      also builds/tests and writes logs and test files; no git state,
                        installs, deploys or in-place edits
              dev       also installs and stages; no commit, push, history rewrite,
                        discarding work or deploys (the orchestrator owns git)
  edit tools  allow | deny | testfiles (test-like paths only) | designdocs (the role's
              design_docs folders and files only); both limited ones stay inside the
              project's git work tree and out of `.git`
Scratch files (system temp folders and session scratchpads outside any git work tree,
judged by both the given and the link-resolved path) are always writable, except by
roles whose edit tools are denied. In exec mode, files and folders in the project may
be created, moved or removed only at test paths, `*.log` and git-ignored build output.

Bash commands are read with `shellparse` the way the shell reads them; every simple
command, including those in substitutions, subshells, `bash -c` strings and behind
known wrappers (env, nohup, time, timeout, xargs, find -exec, npx, uv run...), is
checked. Each Bash mode runs only the commands on its list: the plugin's
`guard-commands.json` (exec also gets the readonly list, dev the exec list) plus
additions from `guard.json` in the user and project firstwright folders, which may only
add names. A command named by its path inside the project's work tree is project code
and needs no list entry. A wrapper's own options are read from a full table; an option
the table does not know fails closed, since it could hide which command runs.
Git runs only
through per-mode allowlists of subcommands, read the way git's option parser reads
them, and only inside the project's work tree (`-C`, `--git-dir`, `--work-tree` and
`cd` included), since a repo elsewhere carries its own configuration. Setting HOME,
XDG_CONFIG_HOME, PATH, BASH_ENV, GIT_*, LD_*, DYLD_*, the pager and editor variables,
SSH_ASKPASS or GNUPGHOME (which pick the configuration and programs commands load) is
blocked, with names read from the unquoted text; the exceptions are a
`PATH=<dirs>:$PATH` prefix whose added folders are in the project and a pager set to
`cat`. Anything the guard cannot read (`eval`, a command name built from an expansion,
a parse error) is blocked.

Self-protection: no role may write firstwright's own configuration (the project's
`.firstwright/` except `.firstwright/tickets/`, and the user's firstwright config
folder) or Claude Code's configuration (the Claude config folder, the user's
`~/.claude.json`, this plugin's root and data folder, and the project's `.claude/` except
`.claude/worktrees/` and its `.mcp.json`) with any tool, by its given, folder-resolved or
link-resolved path, in any letter case or Windows alias, nor remove a folder holding
them, nor hard-link them (`ln`, `cp -l`, `rsync --link-dest`), so an agent cannot widen
its own limits. `git rm` and `git mv` paths are checked literally, by every shell glob
match and as git's own pathspec patterns (which git expands even when quoted); pathspec
magic (`:(glob)`, `:/`, `:!`), `--pathspec-from-file` and unreadable paths are refused.

Write targets: a glob is checked against every file it matches (hidden ones included)
and may never name `.git`. A link made earlier in the same command line (`ln`, `cp -R`,
`tar x`...) does not exist yet when the guard looks, so any path through it is blocked;
readonly and exec may not make links at all, and dev only links to the project.
Running a file as code (a shell with a script, `source`, `.`, a command named by its
path, `awk -f`) is blocked in readonly and exec for files outside the work tree, so a
script written to scratch cannot run what the role may not. awk's `system()` and pipes
and sed's `e` run commands and are blocked; awk output redirection is a write.

Accepted gap: interpreter one-liners (`python3 -c`, `node -e`) and project test runs
execute arbitrary code; the guard is a boundary for git and direct shell file writes,
not a sandbox, and catches only the plain file-writing calls of such one-liners.

Failure handling: input that cannot be read or checked fails open only when no
firstwright role can be identified, and fails closed with a clear message when one can.
A block is a `permissionDecision: deny` with the reason. Warn mode (option guard=warn)
never blocks: it adds the would-be reason to the agent's context instead.
"""

import fnmatch
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
from typing import NamedTuple

import fwlib
import guard_options
import shellparse
import slotlib
from shellparse import Word

EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
BASH_MODES = ("readonly", "exec", "dev")
EDIT_MODES = ("allow", "deny", "testfiles", "designdocs")

# A firstwright agent_type somewhere in input that could not be parsed.
_CLAIMS_ROLE = re.compile(r'"agent_type"\s*:\s*"' + re.escape(fwlib.PLUGIN_PREFIX))

_DONT_CIRCUMVENT = (
    "Do not try to circumvent this guard; if the action is genuinely needed and "
    "outside your role, report it to the orchestrator."
)


class Blocked(Exception):
    """The call breaks the role's rules; the message says why."""


class Malformed(Exception):
    """The input cannot be checked; the message says what is wrong."""


def block(msg):
    raise Blocked(msg)


# ---------------------------------------------------------------- paths

TEST_DIR = re.compile(
    r"(^|/)(tests?|__tests__|specs?|e2e|cypress|playwright|__snapshots__|__mocks__|"
    r"fixtures|testdata|test-utils|[A-Za-z0-9_]+Tests|[A-Za-z0-9_]+UITests)(/|$)"
)
TEST_FILE = re.compile(
    r"(\.(test|spec|e2e)\.[A-Za-z0-9]+$)|(^test_.*\.py$)|(_test\.(py|go|rb|exs?)$)|"
    r"(Tests?\.(swift|kt|java|cs)$)|(^conftest\.py$)|"
    r"(^(playwright|vitest|jest|cypress|karma)\.config\.[cm]?[jt]s$)|"
    r"(^(jest|vitest)\.setup\.[cm]?[jt]s$)|(^pytest\.ini$)"
)


def _cwd(payload):
    cwd = payload.get("cwd")
    return cwd if isinstance(cwd, str) and os.path.isabs(cwd) else os.getcwd()


def absolute(path, payload):
    """The path made absolute against the hook input's cwd."""
    path = shellparse.expand_tilde(path)
    return path if os.path.isabs(path) else os.path.join(_cwd(payload), path)


def workspace(payload):
    """The project's git work tree (from the input's cwd), else that cwd; links resolved."""
    cwd = _cwd(payload)
    return fwlib.git_root(os.path.join(cwd, "_")) or os.path.realpath(cwd)


def workspace_rel(path, payload):
    """The path relative to the workspace with `/` separators, judged by its real path.

    None when it is outside the workspace, is the workspace itself, or is under `.git`
    (by any name Windows reads as `.git`, see _win_part and _win_alias).
    """
    real = os.path.realpath(path)
    root = workspace(payload)
    try:
        inside = real != root and os.path.commonpath([real, root]) == root
    except ValueError:  # different drives on Windows
        inside = False
    if not inside:
        return None
    rel = os.path.relpath(real, root).replace(os.sep, "/")
    if any(_win_part(part) == ".git" or _win_alias(part, GIT_NAMES) for part in rel.split("/")):
        return None
    return rel


# Windows reads a path part without its trailing dots and spaces (`.git.` is `.git`), reads
# `name:stream` as a stream of `name`, and may give `.git`, `.firstwright` or `.claude` an
# 8.3 short name (`GIT~1`, `FIRSTW~1`, `CLAUDE~1`). Parts are compared in that form on
# every system.
GIT_NAMES = (".git",)
CONFIG_NAMES = (".firstwright", "firstwright")
CLAUDE_NAMES = (".claude",)
_SHORT_NAME = re.compile(r"\.?([^~.]+)~[0-9]+(\.[^.]*)?")


def _win_part(part):
    """A path part as Windows reads it: casefolded, trailing dots and spaces dropped."""
    stripped = part.rstrip(". ")
    return (stripped if stripped and part not in (".", "..") else part).casefold()


def _win_alias(part, names):
    """True when the part could name one of `names` only through a Windows alias: an
    alternate data stream (`.git::$INDEX_ALLOCATION`) or an 8.3 short name (`GIT~1`)."""
    if ":" in part:
        head = part.split(":", 1)[0]
        if _win_part(head) in names or _win_alias(head, names):
            return True
    short = _SHORT_NAME.fullmatch(_win_part(part))
    return bool(short) and any(name.lstrip(".").startswith(short.group(1)) for name in names)


def _win_form(path):
    """The path with every part in the form Windows reads it (see _win_part)."""
    drive, rest = os.path.splitdrive(path)
    return drive.casefold() + os.sep.join(_win_part(p) for p in re.split(r"[\\/]", rest))


def is_test_path(rel):
    return bool(TEST_DIR.search(rel) or TEST_FILE.search(rel.rsplit("/", 1)[-1]))


def is_design_doc(rel, design_docs):
    base = rel.rsplit("/", 1)[-1].lower()
    if any(fnmatch.fnmatchcase(base, pattern.lower()) for pattern in design_docs["files"]):
        return True
    padded = "/" + rel
    return any(f"/{folder.strip('/')}/" in padded for folder in design_docs["folders"])


def design_doc_list(design_docs):
    folders = [f"{folder.strip('/')}/**" for folder in design_docs["folders"]]
    return ", ".join(list(design_docs["files"]) + folders)


# ---------------------------------------------------------------- edit tools


def edit_paths(tool, inp):
    """Every path the edit tool call touches."""
    if tool == "NotebookEdit":
        paths = [inp.get("notebook_path")]
    else:
        paths = [inp.get("file_path")]
        if tool == "MultiEdit":
            edits = inp.get("edits", [])
            if not isinstance(edits, list) or not all(isinstance(e, dict) for e in edits):
                raise Malformed("MultiEdit `edits` is not a list of objects")
            paths += [e["file_path"] for e in edits if "file_path" in e]
    for path in paths:
        if not isinstance(path, str) or not path:
            raise Malformed(f"the {tool} input has no file path")
    return paths


class Protected(NamedTuple):
    """A protected folder or file and whose it is: `firstwright` or `claude` (Claude Code)."""

    root: str
    owner: str


# Claude Code's protected single files, also matched through a Windows alias of the last
# part (`.mcp.json::$DATA`, `MCP~1.JSO`) in the folder that holds them.
CLAUDE_FILES = (".mcp.json", ".claude.json")


def _config_roots(payload):
    """(folder or file, sub-folder agents may write or None, owner) for every configuration
    no role may write: firstwright's own, and Claude Code's: its config folder, the user's
    `~/.claude.json`, this plugin's root and data folder, and in each project root its
    `.claude/` (except `.claude/worktrees/`, where agent worktrees live) and `.mcp.json`."""
    project = [os.path.join(workspace(payload), ".firstwright"), str(fwlib.project_folder())]
    own = [(p, "tickets") for p in project] + [(str(fwlib.user_config_dir()), None)]
    claude = [(str(slotlib.claude_config_dir()), None),
              (os.path.join(os.path.expanduser("~"), ".claude.json"), None),
              (str(fwlib.plugin_root()), None)]
    if fwlib.data_dir():
        claude.append((str(fwlib.data_dir()), None))
    for folder in (workspace(payload), str(fwlib.project_dir())):
        claude += [(os.path.join(folder, ".claude"), "worktrees"),
                   (os.path.join(folder, ".mcp.json"), None)]
    return [(p, keep, "firstwright") for p, keep in own] + [(p, keep, "claude") for p, keep in claude]


def protected_config(path, payload, whole=False):
    """The protected configuration (see _config_roots) the absolute path is in (by its
    given, folder-resolved and real path), as a Protected, else None; with `whole`, also
    when the path holds such a folder or file.

    Paths compare casefolded and without trailing dots and spaces per part: on
    case-insensitive volumes (APFS, NTFS) `.FIRSTWRIGHT` is the same folder, as `.firstwright.`
    is on Windows, and on other systems refusing them costs nothing. A part that could name
    `.firstwright` or `.claude` only through a Windows alias (`FIRSTW~1`, `.claude:x`) counts
    too, as does a last part that could name a protected file of CLAUDE_FILES in its folder
    (`.mcp.json::$DATA`, `MCP~1.JSO`)."""
    roots = _config_roots(payload)
    parts = re.split(r"[\\/]", os.path.splitdrive(os.path.normpath(path))[1])
    if any(_win_alias(part, CONFIG_NAMES) for part in parts):
        return Protected(roots[0][0], "firstwright")
    if any(_win_alias(part, CLAUDE_NAMES) for part in parts):
        return Protected(str(slotlib.claude_config_dir()), "claude")
    for name in CLAUDE_FILES:
        if _win_alias(parts[-1], (name,)):
            found = protected_config(os.path.join(os.path.dirname(os.path.normpath(path)), name), payload)
            if found:
                return found
    forms = {os.path.normpath(path), _canon(os.path.normpath(path)), os.path.realpath(path)}
    forms = {_win_form(form) for form in forms}
    for root, keep, owner in roots:
        for r in {_win_form(os.path.normpath(root)), _win_form(os.path.realpath(root))}:
            for form in forms:
                if fwlib._within(form, r):
                    if keep and fwlib._within(form, os.path.join(r, keep)):
                        continue
                    return Protected(root, owner)
                if whole and fwlib._within(r, form):
                    return Protected(root, owner)
    return None


def block_config(what, path, found):
    root, owner = found
    if root == str(fwlib.plugin_root()):
        # A session keeps the plugin folder it started with, even after the install moves.
        block(f"{what} would change '{path}', which is in the firstwright plugin this session runs "
              f"from ('{root}'); agents may not change their own limits. Ask the user to edit it; "
              "if firstwright has since been installed from another folder, restart Claude Code.")
    what_it_is = ("Claude Code's configuration" if owner == "claude"
                  else "firstwright's own configuration")
    block(f"{what} would change '{path}', which is {what_it_is} ('{root}'); "
          "agents may not change their own limits. Ask the user to edit it.")


def check_edit(tool, mode, inp, payload, role):
    if mode == "allow":
        for path in edit_paths(tool, inp):
            root = protected_config(absolute(path, payload), payload)
            if root:
                block_config(tool, path, root)
        return
    paths = edit_paths(tool, inp)
    if mode == "deny":
        block(f"this role is read-only and may not change files ({tool} on '{paths[0]}').")
    for path in paths:
        root = protected_config(absolute(path, payload), payload)
        if root:
            block_config(tool, path, root)
        full = absolute(path, payload)
        if fwlib.is_loose_scratch(full, payload):
            continue
        rel = workspace_rel(full, payload)
        if rel is None:
            block(
                f"'{path}' is outside the project's git work tree or inside `.git` "
                "(links resolved); this role may only write inside the project or to "
                "scratch files in the system temp folder or session scratchpad."
            )
        if mode == "testfiles":
            if not is_test_path(rel):
                block(
                    "testers may only create/edit test files, test config, and fixtures; "
                    f"'{rel}' looks like implementation code."
                )
        elif not is_design_doc(rel, role["design_docs"]):
            block(
                f"the designer sets direction but does not implement; '{rel}' is not a design doc "
                f"(allowed: {design_doc_list(role['design_docs'])}, and scratch files in the "
                "system temp folder or session scratchpad). "
                "Put the spec in your report for the developer."
            )


# ---------------------------------------------------------------- bash: rules

# Git subcommands each mode may run; everything else is denied. Some read-only ones are
# allowed only in their listing form (see check_git).
GIT_READ = {
    "status", "diff", "log", "show", "blame", "annotate", "grep", "ls-files", "ls-tree",
    "cat-file", "rev-parse", "rev-list", "describe", "shortlog", "merge-base",
    "for-each-ref", "show-ref", "name-rev", "check-ignore", "check-attr", "diff-tree",
    "diff-files", "diff-index", "count-objects", "var", "version", "help", "whatchanged",
    "cherry", "range-diff", "verify-commit", "verify-tag", "show-branch", "hash-object",
    "branch", "tag", "remote", "stash", "worktree", "reflog",
}
GIT_DEV = {"add", "rm", "mv", "apply"}
# `git apply` forms that only read the patch; any other option (exact names only, since
# git also accepts abbreviations) fails closed, and one of GIT_APPLY_READS must be given.
GIT_APPLY_READS = {"--check", "--stat", "--numstat", "--summary"}
GIT_APPLY_FLAGS = GIT_APPLY_READS | {
    "-z", "-v", "--verbose", "-q", "--quiet", "-R", "--reverse", "--recount", "--cached",
    "--index", "--allow-empty", "--ignore-whitespace", "--ignore-space-change",
    "--unidiff-zero", "--inaccurate-eof", "--no-add",
}
GIT_APPLY_NUMBERED = re.compile(r"-[pC][0-9]+")


def _apply_reads_only(texts):
    """True when `git apply <texts>` only reports on the patch and writes nothing."""
    options = []
    for text in texts:
        if text == "--":
            break
        if text.startswith("-") and text != "-":
            options.append(text)
    if any(o not in GIT_APPLY_FLAGS and not GIT_APPLY_NUMBERED.fullmatch(o) for o in options):
        return False
    return bool(GIT_APPLY_READS & set(options))
GIT_ALLOWED = {"readonly": GIT_READ, "exec": GIT_READ, "dev": GIT_READ | GIT_DEV}
GIT_GLOBAL_WITH_VALUE = {"-C", "--git-dir", "--work-tree", "--namespace", "--super-prefix"}
GIT_LOCATIONS = {"-C", "--git-dir", "--work-tree"}
GIT_CONFIG_OVERRIDES = ("-c", "--config-env", "--exec-path")
# Long options denied for every subcommand, abbreviations included (git accepts any
# unambiguous prefix of a long option).
GIT_DENIED_OPTIONS = ("upload-pack", "receive-pack", "exec", "unsafe-paths")

# Variables that choose the configuration or programs commands load (git's global
# config, the command search path, the shell's startup file, the dynamic loader, the
# pager, editor and password helpers git and others start).
SENSITIVE_ENV = re.compile(r"HOME|XDG_CONFIG_HOME|PATH|BASH_ENV|(GIT|LD|DYLD)_[A-Za-z0-9_]*|"
                           r"PAGER|MANPAGER|EDITOR|VISUAL|SSH_ASKPASS|GNUPGHOME|"
                           # and the ones that add options or startup files to listed commands
                           r"ZDOTDIR|ENV|PS4|TAR_OPTIONS|GZIP|BZIP2?|XZ_OPT|XZ_DEFAULTS|"
                           r"CURL_HOME|WGETRC|SYSTEM_WGETRC|RIPGREP_CONFIG_PATH|BAT_[A-Z_]*|"
                           r"LESS[A-Z_]*|GREP_OPTIONS|GOFLAGS|GOENV")
# Pager variables may still be set to these values, which run no other program.
PAGER_VARS = {"PAGER", "MANPAGER", "GIT_PAGER", "BAT_PAGER"}
PAGER_SAFE = {"", "cat"}
# Builtins that set the variables named in their arguments.
ENV_SETTERS = {"export", "declare", "typeset", "local", "readonly", "set", "setenv", "read",
               "mapfile", "readarray", "getopts"}

def word_set(text):
    return set(text.split())


DEPLOY = re.compile(
    r"^(vercel|netlify|fly|flyctl|firebase|wrangler|heroku|railway|amplify|eb|"
    r"terraform|pulumi|kubectl|helm|gcloud|aws|az|serverless|sls|cdk)\b"
)
DEPLOY_SAFE = re.compile(r"^(vercel|netlify|wrangler)\s+(dev|whoami|ls|list|inspect|logs|env\s+ls|--version|-v|help)\b")
INSTALL = re.compile(
    r"^(npm|pnpm|yarn|bun)\s+(i|install|add|remove|rm|uninstall|update|up|upgrade|link|publish|"
    r"dedupe|audit\s+fix)\b|^(pip3?|uv\s+pip|poetry|pipx)\s+(install|uninstall|add|remove)\b|"
    r"^uv\s+(add|remove|lock)\b|^(brew|apt|apt-get|gem|pod)\s+(install|update|upgrade|uninstall|remove)\b|"
    r"^(cargo|go)\s+install\b|^swift\s+package\s+(update|resolve)\b|"
    r"^npx\s+(-y\s+|--yes\s+)?(playwright\s+install|npm-check-updates|ncu)\b"
)
PUBLISH = re.compile(r"^gh\s+(pr\s+(merge|create|close)|release|repo\s+(delete|create))\b|^docker\s+push\b")
# One rule for every role, matched after each runner's global options: verbs that publish,
# version, change registry or account settings, or run packages to create or init projects.
REGISTRY = re.compile(
    r"^(npm|pnpm|yarn|bun)\s+((recursive|m|multi|pm|npm)\s+)?(publish|unpublish|version|"
    r"deprecate|undeprecate|dist-tags?|owner|access|token|login|logout|adduser|add-user|"
    r"explore|create|init|innit)\b|"
    r"^(npm|pnpm|yarn|bun)\s+(pkg\s+(set|delete|fix)|c(onfig)?\s+(set|delete|edit|unset)|set)\b|"
    r"^yarn\s+(plugin\s+(import|remove)|policies)\b|"
    r"^cargo\s+(publish|yank|login|logout|owner)\b|^uv\s+publish\b"
)
# Readonly roles reach these tools only through the listed verbs; any other verb fails
# closed. pnpm and yarn also run a package.json script or binary by its bare name, which is
# checked like `run`; `exec`/`x`/`dlx` and `uv run` run a command that must itself be on the
# readonly list.
READONLY_VERBS = {
    "npm": word_set("test t audit ls list outdated view info why explain run run-script exec x"),
    "pnpm": word_set("test t audit ls list outdated why view info run exec dlx"),
    "yarn": word_set("test audit list outdated info why run exec dlx workspace workspaces"),
    "bun": word_set("test outdated audit why run x"),
    "uv": word_set("run tree") | {"tool run"},
    "cargo": word_set("test check audit tree clippy fmt"),
    "go": word_set("test vet list version env doc"),
    "deno": word_set("test check lint fmt info"),
    "swift": word_set("test format"),
    "brew": word_set("list ls info outdated search deps uses config doctor"),
}
VERSION_FLAGS = {"-v", "-V", "--version", "-h", "--help"}
# Tools without a global option table: their verb is found after these leading options
# (which take a value) and cargo's `+toolchain`.
LIGHT_GLOBALS = {"cargo": {"--color", "--config", "-Z", "-C", "--manifest-path"}, "go": {"-C"},
                 "deno": set(), "swift": set(), "brew": set()}
# firstwright's own scripts that only the user runs (from the main session), and the
# commands that run a Python file named as an argument.
USER_ONLY = ("migrate.py", "eject.py")
SCRIPTS_HERE = os.path.dirname(os.path.realpath(__file__))
PY_RUNNERS = re.compile(r"(python|pypy)[0-9.]*|uv|uvx|pipx|poetry|pipenv|pdm|hatch|rye|coverage")
# go options whose value is a file (or, for -outputdir, a folder) `go test` writes.
GO_PROFILE = re.compile(r"--?(test\.)?(coverprofile|cpuprofile|memprofile|blockprofile|"
                        r"mutexprofile|trace|outputdir)(=(.*))?", re.DOTALL)
# tar options that rename or remove what it handles, which the target checks cannot follow.
TAR_DENIED = {"--transform", "--xform", "-s", "--one-top-level", "--remove-files"}
SCRIPT_WRITE = re.compile(
    r"\bopen\([^)]*,\s*['\"][wax]b?\+?['\"]|\.write_text\(|\.write_bytes\(|"
    r"writeFileSync|appendFileSync|fs\.writeFile|fs/promises.*writeFile|Bun\.write\(|"
    r"shutil\.(copy|move)|os\.(remove|rename|replace)\(|File\.write"
)
AWK = {"awk", "gawk", "mawk", "nawk"}
# awk statements that run commands, and `print`/`printf` output sent to a file or command.
AWK_RUNS = re.compile(r"\bsystem\s*\(|\|\s*&?\s*getline\b|\|&|\bprintf?\b[^;{}\n]*\|")
AWK_PRINT_TO = re.compile(r"\bprintf?\b[^;{}\n]*>")
AWK_PRINT_FILE = re.compile(r"\bprintf?\b[^;{}\n]*?>>?\s*(\"[^\"]*\"|[^;{}\n]*)")


def awk_outside_parens(text):
    """The awk program with everything inside parentheses blanked out (strings outside them
    kept), so `print (a > b)` compares instead of writing a file. Unbalanced parentheses
    (say, in a regex literal) leave the text unchanged, so the write check still sees it."""
    out, depth, i = [], 0, 0
    while i < len(text):
        ch = text[i]
        if ch == '"':
            j = i + 1
            while j < len(text) and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            chunk = text[i:j + 1]
            out.append(chunk if depth == 0 else " " * len(chunk))
            i = j + 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            if depth == 0:
                return text
            depth -= 1
            ch = " "
        out.append(ch if depth == 0 else " ")
        i += 1
    return "".join(out) if depth == 0 else text


# Archive tools other than tar: they create or extract files unless they only list.
ARCHIVERS = {"cpio", "pax", "7z", "7za", "7zr", "7zz", "bsdtar"}


def archive_lists(base, texts):
    """True when an archive tool only lists or tests an archive, writing nothing."""
    if None in texts:
        return False
    shorts = [t[1:] for t in texts if t.startswith("-") and not t.startswith("--")]
    longs = {t.split("=", 1)[0] for t in texts if t.startswith("--")}
    if base == "cpio":
        return any("t" in s for s in shorts) or "--list" in longs
    if base == "pax":  # without -r or -w, pax lists
        return not any(set(s) & set("rw") for s in shorts)
    if base == "bsdtar":
        if texts and not texts[0].startswith("-"):
            shorts.append(texts[0])  # `bsdtar tf a.tar`
        writes = any(set(s) & set("cxru") for s in shorts) or longs & {
            "--create", "--extract", "--get", "--append", "--update"}
        return not writes and (any("t" in s for s in shorts) or "--list" in longs)
    commands = [t for t in texts if not t.startswith("-")]  # 7z: the first word is the command
    return bool(commands) and commands[0] in ("l", "t", "h", "i")

SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "mksh", "ash", "fish"}
SOURCE = {"source", "."}


def opt_table(values="", flags="", optional="", deny="", chdir="", skip=0, module=""):
    """A wrapper's full option table (space-separated option names).

    values take a value (attached or the next word), optional ones only an attached
    value (`-e<eof>`, `--default-signal=X`), deny ones are refused, chdir ones change
    the folder the command runs in, module ones run `python -m <next word>`, and skip
    counts the wrapper's own leading operands. Any other option fails closed.
    """
    return {"values": set(values.split()), "flags": set(flags.split()),
            "optional": set(optional.split()), "deny": set(deny.split()),
            "chdir": set(chdir.split()), "module": set(module.split()), "skip": skip}


_UV = ("--from --with --with-editable --with-requirements --python -p --index --index-url "
       "--extra-index-url --default-index --find-links -f --cache-dir --project "
       "--config-file --python-preference --index-strategy --keyring-provider --resolution "
       "--prerelease --exclude-newer --link-mode --refresh-package --reinstall-package "
       "--upgrade-package -P --color --allow-insecure-host --env-file")
_UV_FLAGS = ("-q --quiet -v --verbose --isolated -n --no-cache --offline --refresh --reinstall "
             "-U --upgrade --no-config --native-tls --no-progress --no-python-downloads "
             "--managed-python --no-managed-python --no-build --no-sources --no-env-file")
_NPX_FLAGS = ("-y --yes --no --no-install --ignore-existing -q --quiet --prefer-offline "
              "--prefer-online --offline --include-workspace-root --workspaces")
# Wrappers that run the rest of their words as a command, with full option tables.
WRAPPERS = {
    "env": opt_table("-u --unset -a --argv0", "-i --ignore-environment -0 --null -v --debug "
                     "--list-signal-handling", "--block-signal --default-signal --ignore-signal",
                     deny="-S --split-string -P", chdir="-C --chdir"),
    "nohup": opt_table(),
    "time": opt_table("-f --format -o --output", "-p --portability -v --verbose -a --append "
                      "-q --quiet -l -h"),
    "timeout": opt_table("-s --signal -k --kill-after", "--preserve-status --foreground -v "
                         "--verbose -f -p", skip=1),
    "nice": opt_table("-n --adjustment"),
    "stdbuf": opt_table("-i -o -e --input --output --error"),
    "ionice": opt_table("-c -n -p -P -u --class --classdata --pid --pgid --uid", "-t --ignore"),
    "sudo": opt_table("-u -g -h -p -C -D -r -t -U -T --user --group --host --prompt "
                      "--close-from --role --type --other-user --command-timeout",
                      "-A -B -b -E -H -K -k -N -n -P -S --askpass --bell --background "
                      "--set-home --remove-timestamp --reset-timestamp --no-update "
                      "--non-interactive --preserve-groups --stdin", "--preserve-env",
                      deny="-s -i -e -l -v -V --shell --login --edit --list --validate",
                      chdir="--chdir"),
    "doas": opt_table("-u -C", "-n -L", deny="-s"),
    "command": opt_table(flags="-p -v -V"), "builtin": opt_table(),
    "exec": opt_table("-a", "-c -l"), "caffeinate": opt_table("-t -w", "-d -i -m -s -u"),
    "setsid": opt_table(flags="-c -f -w --ctty --fork --wait"),
    "chronic": opt_table(flags="-e -v -b"), "unbuffer": opt_table(flags="-p"),
    "nocorrect": opt_table(), "noglob": opt_table(), "-": opt_table(), "coproc": opt_table(),
    "repeat": opt_table(skip=1),
    "npx": opt_table("-p --package -c --call -w --workspace --cache --registry", _NPX_FLAGS),
    "bunx": opt_table("-p --package", "--bun --silent --verbose"),
    "pnpx": opt_table("--package -c", "--silent -s --shell-mode"),
    "uvx": opt_table(_UV, _UV_FLAGS, chdir="--directory"),
    "xcrun": opt_table("--sdk --toolchain", "-f --find -v --verbose -l --log -n --no-cache "
                       "-k --kill-cache -r --run"),
}
# `<runner> <verb>` pairs that run the rest as a command, with their option tables.
RUNNERS = {
    ("npm", "exec"): WRAPPERS["npx"], ("npm", "x"): WRAPPERS["npx"],
    ("pnpm", "exec"): opt_table("--filter -F --resume-from --workspace-concurrency -c",
                                "-r --recursive --parallel --no-bail --bail --report-summary "
                                "--shell-mode", chdir="-C --dir"),
    ("pnpm", "dlx"): WRAPPERS["pnpx"], ("yarn", "exec"): opt_table(),
    ("uv", "tool run"): WRAPPERS["uvx"],
    ("yarn", "dlx"): opt_table("-p --package", "-q --quiet"),
    ("bun", "x"): WRAPPERS["bunx"],
    ("uv", "run"): opt_table(_UV + " --package --extra --group --only-group --no-group",
                             _UV_FLAGS + " --all-extras --no-dev --dev --frozen --locked "
                             "--no-sync --no-project --script --all-packages --active "
                             "--no-active --exact --inexact --compile-bytecode",
                             chdir="--directory", module="-m --module"),
    ("poetry", "run"): opt_table(chdir="-P --project -C --directory"),
    ("pipenv", "run"): opt_table(), ("bundle", "exec"): opt_table("--gemfile",
                                                                 "--keep-file-descriptors"),
}
# Wrappers and runners whose `-c` / `--call` takes a shell string.
SCRIPT_RUNNERS = {"npx", "bunx", "pnpx", "npm", "pnpm", "yarn", "bun"}
# Runner options that may come before the verb (`pnpm -C x exec ...`); the verb is found
# after them, and any other option there fails closed. Options that load other config
# files (`--userconfig`, `--use-yarnrc`, bun's `--config`) or set npm config
# (`--script-shell`) are left out on purpose.
_PNPM_SELECT = "--filter -F --filter-prod --test-pattern --changed-files-ignore-pattern"
_PNPM_FLAGS = ("-r --recursive -w --workspace-root --include-workspace-root --parallel --stream "
               "--aggregate-output --no-bail --bail --sort --no-sort --reverse --report-summary "
               "--fail-if-no-match --use-stderr -s --silent --color --no-color")
RUNNER_GLOBALS = {
    "pnpm": opt_table(_PNPM_SELECT + " --workspace-concurrency --reporter --loglevel --resume-from",
                      _PNPM_FLAGS + " -v --version -h --help", chdir="-C --dir"),
    "npm": opt_table("-w --workspace --loglevel --registry",
                     "--workspaces -ws --include-workspace-root --if-present -s --silent -q "
                     "--quiet -d --verbose -y --yes --no --offline --prefer-offline "
                     "--prefer-online -v --version -h --help --json --no-color --ignore-scripts",
                     chdir="-C --prefix"),
    "yarn": opt_table("--mutex --network-timeout --network-concurrency --registry",
                      "-s --silent --verbose --offline --prefer-offline --frozen-lockfile "
                      "--pure-lockfile --ignore-scripts --non-interactive --no-progress --json "
                      "-v --version -h --help --ignore-engines --no-lockfile --production --prod",
                      chdir="--cwd"),
    "bun": opt_table("--filter -F --env-file --elide-lines",
                     "--silent --bun -b --smol --verbose -v --version -h --help --revision "
                     "--no-install --prefer-offline --prefer-latest --hot --watch", chdir="--cwd"),
    "uv": opt_table(_UV, _UV_FLAGS + " -V --version -h --help", chdir="--directory"),
}
# Global options that run the verb in other workspace packages, whose scripts then count.
RUNNER_SELECT = set(_PNPM_SELECT.split()) | {"-r", "--recursive", "-w", "--workspace",
                                             "--workspaces", "-ws", "--workspace-root"}
# `<runner> run <name>` runs a package.json script, or else a binary from
# node_modules/.bin (or a file, for bun); options before the name use these tables.
RUN_VERBS = {
    ("yarn", "run"): opt_table(flags="-s --silent -T --top-level --inspect --inspect-brk"),
    ("bun", "run"): opt_table("--filter -F --elide-lines --env-file --shell",
                              "--bun -b --silent --watch --hot --no-clear-screen --smol --if-present"),
    ("pnpm", "run"): opt_table(_PNPM_SELECT + " --workspace-concurrency --reporter --resume-from",
                               _PNPM_FLAGS + " --if-present --reporter-hide-prefix",
                               chdir="-C --dir"),
}
# `yarn <name>` and `pnpm <name>` run a script or binary when <name> is not their own verb.
RUNNER_VERBS = {
    "pnpm": word_set(
        "add i install ci it install-test update up upgrade remove rm uninstall un unlink link "
        "ln import rebuild rb prune fetch patch patch-commit patch-remove audit list ls ll la "
        "outdated why licenses test t tst start restart stop store root bin env setup init "
        "deploy doctor config c get set help server publish pack recursive m multi "
        "approve-builds ignored-builds cat-file cat-index find-hash self-update create run "
        "run-script exec dlx dedupe catalog view info show v version login logout whoami "
        "search owner dist-tag access team token profile ping docs bugs repo sbom"),
    "yarn": word_set(
        "access add audit autoclean bin cache check config create dlx exec explain "
        "generate-lock-entry global help import info init install licenses link list login "
        "logout outdated owner pack plugin policies publish rebuild remove run set tag team "
        "test unlink unplug up upgrade upgrade-interactive version versions why workspace "
        "workspaces constraints npm patch patch-commit stage dedupe search start"),
}
# go options whose value is a program go runs (with the built binary as its argument).
GO_PROGRAM = re.compile(r"--?(exec|toolexec|vettool)(=(.*))?", re.DOTALL)
MAX_PACKAGE_FOLDERS = 5000
XARGS = opt_table("-a --arg-file -d --delimiter -E -I -L -n --max-args -P --max-procs -s "
                  "--max-chars --process-slot-var -J -R -S",
                  "-0 --null -o --open-tty -p --interactive -r --no-run-if-empty --show-limits "
                  "-t --verbose -x --exit", "-e -i -l --eof --replace --max-lines")
# sed options: long name -> the short letter it stands for, or "" for a plain flag.
SED_LONG = {"expression": "e", "file": "f", "line-length": "l", "in-place": "i", "quiet": "",
            "silent": "", "posix": "", "debug": "", "sandbox": "", "follow-symlinks": "",
            "null-data": "", "zero-terminated": "", "separate": "", "unbuffered": "",
            "regexp-extended": "", "binary": "", "help": "", "version": ""}
SED_FLAGS = set("nErsuzab")
# awk options (gawk, mawk, BSD awk): long name -> short letter, or "" for a plain flag.
AWK_LONG = {"assign": "v", "field-separator": "F", "file": "f", "include": "i", "load": "l",
            "exec": "E", "source": "e", "dump-variables": "d", "debug": "D", "profile": "p",
            "pretty-print": "o", "lint": "L", "characters-as-bytes": "", "traditional": "",
            "copyright": "", "gen-pot": "", "help": "", "bignum": "", "use-lc-numeric": "",
            "non-decimal-data": "", "optimize": "", "posix": "", "re-interval": "",
            "no-optimize": "", "sandbox": "", "lint-old": "", "version": "", "csv": "",
            "persist": ""}
AWK_SHORT_VALUES = set("FvfilEeW")
AWK_SHORT_OPTIONAL = set("dDopL")
AWK_SHORT_FLAGS = set("bcCghIkMnNOPrsStVY")
AWK_DEFAULT_OUT = {"d": "awkvars.out", "p": "awkprof.out", "o": "awkprof.out"}
MAWK_W = re.compile(r"(version|usage|help|interactive|posix_space|dump|posix|"
                    r"(sprintf|random)=[0-9]+)")


def long_option(name, known, base=""):
    """`name` when it is a known long option (without `--`), else None. An abbreviation of
    a known name is denied with the full name: many commands accept one, but every check
    must see the same option names."""
    if name in known:
        return name
    hits = sorted(k for k in known if name and k.startswith(name))
    if hits:
        full = " or ".join(f"`--{k}`" for k in hits)
        block(f"`{(base + ' ') if base else ''}--{name}` is an abbreviated long option; write it in "
              f"full ({full}) so the guard reads the same option the command does.")
    return None


def valued(base):
    """The options of a tabled command that take a value (the next word when not attached)."""
    return {name for name, kind in guard_options.TABLES[base]["opts"].items()
            if kind in guard_options.VALUED or kind == "2"}

# Commands that change the filesystem: what they change is checked against the mode.
# "file" targets may be created, moved or removed inside the project (exec, dev);
# "content" targets get data written into them, like a redirection.
FILE_ALL = {
    "rm": set(), "rmdir": set(), "unlink": set(), "shred": {"-n", "-s"},
    "truncate": {"-s", "-r", "--size", "--reference"}, "touch": {"-r", "-t", "-d", "--reference", "--date"},
    "mkfifo": {"-m", "--mode"}, "mktemp": {"-p", "-t", "--tmpdir", "--suffix"},
    "ed": set(), "ex": set(), "vi": set(), "vim": set(), "nvim": set(), "nano": set(), "emacs": set(),
}
FILE_LAST = {
    "cp": {"-t", "-S", "--target-directory", "--suffix"},
    "ln": {"-t", "-S", "--target-directory", "--suffix"},
    "install": {"-m", "-o", "-g", "-S", "-t", "--mode", "--owner", "--group", "--target-directory"},
    "rsync": {"-e", "--rsh", "-f", "--filter", "--exclude", "--include", "--exclude-from",
              "--include-from", "--files-from", "-T", "--temp-dir", "-B", "--block-size",
              "--chmod", "--chown", "--suffix", "--port", "--password-file", "--log-file",
              "--backup-dir", "--partial-dir", "--compare-dest", "--copy-dest", "--link-dest"},
    "scp": {"-P", "-i", "-o", "-F", "-l", "-c", "-S", "-J"},
    "ditto": set(), "link": set(),
}
COMPRESSORS = {"gzip", "gunzip", "bzip2", "bunzip2", "xz", "unxz", "zstd", "unzstd", "lzma"}
CHMOD_FLAGS = {"-R", "-f", "-v", "-c", "-h", "-H", "-L", "-P", "--recursive", "--verbose",
               "--changes", "--silent", "--quiet", "--no-dereference", "--dereference"}

ENV_PATH_VARS = ("HOME", "TMPDIR", "TMP", "TEMP")
DEV_FILES = {"/dev/null", "/dev/stdout", "/dev/stderr", "/dev/tty"}

GLOB_CHARS = re.compile(r"[*?]|\[[^\]]+\]")
MAX_GLOB_MATCHES = 10000
# Characters that make a git pathspec a pattern git matches itself, quoted or not (a
# backslash, its escape, too where it is not the path separator).
GIT_WILD = re.compile(r"[*?[]")
# A pattern character, or one made literal as `[*]`, `[?]` or `[[]`.
_WILD_OR_ESCAPED = re.compile(r"\[[*?[]\]|[*?[]")


def _glob_escape(path):
    """`path` with its pattern characters made literal (the drive left as is)."""
    drive, rest = os.path.splitdrive(path)
    return drive + re.sub(r"([*?[])", r"[\1]", rest)


def _glob_unescape(pattern):
    return re.sub(r"\[([*?[])\]", r"\1", pattern)


def _first_wild(pattern):
    """Where the first pattern character not made literal by _glob_escape is, else None."""
    for match in _WILD_OR_ESCAPED.finditer(pattern):
        if len(match.group()) == 1:
            return match.start()
    return None
# Options that make cp, rsync and tar create links in what they write.
CP_LINKS = {"-s", "-l", "--symbolic-link", "--link"}
CP_TREE = {"-R", "-r", "-a", "-d", "-P", "--recursive", "--archive", "--no-dereference"}
RSYNC_LINKS = {"-a", "-l", "--archive", "--links", "--link-dest"}
# Commands an option can make create hard links: a word the guard cannot read where an
# option may stand could be that option, so read_table fails closed on one.
LINK_COMMANDS = {"cp", "ln", "link", "rsync", "tar"}

# Git subcommands that take `--output`: a substitution in their arguments could print it,
# so only substitutions that print commit ids (merge-base, plain rev-list) may reach them.
GIT_OUTPUT_SUBS = {"diff", "log", "show", "format-patch", "stash", "whatchanged"}
REV_LIST_SAFE = re.compile(
    r"-[0-9]+|-n[0-9]*|--(max-count|skip|since|after|until|before|min-parents|max-parents)=.*|"
    r"--(all|branches|tags|remotes|first-parent|reverse|count|merges|no-merges|topo-order|"
    r"date-order|ancestry-path|no-walk|left-only|right-only|cherry-pick)"
)


# ---------------------------------------------------------------- bash: words


class Scope:
    """Variable values the guard can trust within one shell (see run_shell)."""

    def __init__(self, bound):
        self.vars = {}
        self.bound = bound  # names bound anywhere in the command line
        self.functions = set()  # functions this shell text defines

    def text(self, word, seen=()):
        """The word's value, or None when it depends on anything the guard cannot know."""
        if word is None or word.brace:
            return None
        out = []
        for kind, value in word.segs:
            if kind == "lit":
                out.append(value)
            elif kind == "var" and value in self.vars and value not in seen:
                inner = self.text(self.vars[value], seen + (value,))
                if inner is None:
                    return None
                out.append(inner)
            elif kind == "var" and value in ENV_PATH_VARS and value not in self.bound and os.environ.get(value):
                out.append(os.environ[value])
            else:
                return None
        return "".join(out)

    def git_safe(self, word, seen=()):
        """True when the word is known, or comes only from git command substitutions."""
        for kind, value in word.segs:
            if kind == "lit":
                continue
            if kind == "var" and value in self.vars and value not in seen:
                if not self.git_safe(self.vars[value], seen + (value,)):
                    return False
            elif (kind == "var" and value in ENV_PATH_VARS and value not in self.bound) or (
                    kind == "sub" and value and all(_command_is_git(c) for c in value)):
                continue
            else:
                return False
        return not word.brace

    def hashes_only(self, word, seen=()):
        """True when every command substitution in the word prints only commit ids."""
        for kind, value in word.segs:
            if kind == "var" and value in self.vars and value not in seen:
                if not self.hashes_only(self.vars[value], seen + (value,)):
                    return False
            elif kind == "sub" and not all(_prints_hashes(c) for c in value):
                return False
        return True


def _prints_hashes(cmd):
    """`git merge-base ...` or a `git rev-list` whose options print nothing but ids."""
    texts = [shellparse._literal(w) for w in cmd.words]
    if cmd.redirs or None in texts or len(texts) < 2 or command_base(texts[0]) != "git":
        return False
    if texts[1] == "merge-base":
        return True
    return texts[1] == "rev-list" and all(
        not t.startswith("-") or REV_LIST_SAFE.fullmatch(t) for t in texts[2:]
    )


def _command_is_git(cmd):
    words = [w for w in cmd.words if not _assignment(w)]
    if not words:
        return not cmd.redirs
    first = shellparse._literal(words[0])
    return first is not None and command_base(first) == "git"


def _assignment(word):
    m = re.match(r"([A-Za-z_][A-Za-z0-9_]*)\+?=", word.raw)
    return m.group(1) if m else None


def _assignment_value(word):
    value = Word(word.raw)
    segs = list(word.segs)
    head = segs[0][1] if segs and segs[0][0] == "lit" else ""
    cut = head.index("=") + 1 if "=" in head else 0
    value.segs = ([("lit", head[cut:])] if head[cut:] else []) + segs[1:]
    value.brace = word.brace
    return value


def command_base(name):
    """`/usr/bin/git`, `GIT`, `git.exe` and zsh's `=git` all name git."""
    base = re.split(r"[\\/]", name.lstrip("="))[-1].lower()
    return base.removesuffix(".exe")


def split_args(args, scope, values=()):
    """(options, operands) of a command's arguments; options are (name, value word or None)."""
    opts, ops = [], []
    i, only_ops = 0, False
    while i < len(args):
        word = args[i]
        text = scope.text(word)
        if only_ops or text is None or not text.startswith("-") or text == "-":
            ops.append(word)
        elif text == "--":
            only_ops = True
        elif text.startswith("--"):
            name, eq, value = text.partition("=")
            if eq:
                opts.append((name, Word.literal_word(value)))
            elif name in values:
                opts.append((name, args[i + 1] if i + 1 < len(args) else None))
                i += 1
            else:
                opts.append((name, None))
        else:
            for j in range(1, len(text)):
                name = "-" + text[j]
                if name in values:
                    if text[j + 1:]:
                        opts.append((name, Word.literal_word(text[j + 1:])))
                    else:
                        opts.append((name, args[i + 1] if i + 1 < len(args) else None))
                        i += 1
                    break
                opts.append((name, None))
        i += 1
    return opts, ops


def ln_symbolic(args, scope):
    """True when `ln` surely makes symbolic links: `-s` or `--symbolic` comes before the
    first operand and before `--`. BSD ln (and GNU's with POSIXLY_CORRECT) stops reading
    options at the first operand, so a later `-s` is a file name and the link is hard."""
    i = 0
    while i < len(args):
        text = scope.text(args[i])
        if text is None or text in ("--", "-") or not text.startswith("-"):
            return False
        if text.startswith("--"):
            name = text.partition("=")[0]
            if name == "--symbolic":
                return True
            if name in ("--target-directory", "--suffix") and "=" not in text:
                i += 1
        else:
            for j, letter in enumerate(text[1:], 1):
                if letter == "s":
                    return True
                if letter in "tS":
                    i += 0 if text[j + 1:] else 1
                    break
        i += 1
    return False


def tar_words(args, scope):
    """tar's arguments with an old-style first word (`tar xzf a.tgz`, `tar cfI a.tar prog`)
    rewritten as options; each letter that takes a value takes the next word, in order."""
    first = scope.text(args[0]) if args else None
    if not first or first.startswith("-"):
        return args
    known = guard_options.TABLES["tar"]["opts"]
    words, rest = [], list(args[1:])
    for letter in first:
        words.append(Word.literal_word("-" + letter))
        if known.get("-" + letter, "f") in guard_options.VALUED and rest:
            words.append(rest.pop(0))
    return words + rest


def _set_name(word):
    """The variable a `NAME=value` or `NAME` argument sets, read from its unquoted text
    (quotes and backslashes removed, as the command sees it); None when unknown."""
    head = []
    for kind, value in word.segs:
        if kind != "lit":
            break
        head.append(value)
    else:
        if not word.brace:
            return "".join(head).partition("=")[0].rstrip("+")
    text = "".join(head)
    return text.partition("=")[0].rstrip("+") if "=" in text else None


def check_env(name, value=None):
    """Block setting a variable that picks the configuration or programs commands load."""
    if name and SENSITIVE_ENV.fullmatch(name):
        if name in PAGER_VARS and value in PAGER_SAFE:
            return
        block(f"setting `{name}` changes which configuration or programs git and other commands "
              "load; the orchestrator owns git.")


# ---------------------------------------------------------------- bash: command lists

# Shell builtins (bash, zsh) a function of the same name would hide from the guard.
SHELL_BUILTINS = {
    "enable", "zmodload", "autoload", "fc", "r", "bind", "emulate", "sched", "complete",
    "compgen", "compctl", "zle", "history", "disown", "bg", "fg", "jobs", "kill", "suspend",
    "logout", "times", "zcompile", "zpty", "ztcp", "zsocket", "zstyle", "vared", "bindkey",
    "eval", "source", ".", "exec", "command", "builtin", "trap", "alias", "hash", "functions",
    "unfunction", "noglob", "nocorrect", "coproc", "repeat", "caller", "ulimit", "limit",
}
GUARD_CONFIG = "guard.json"
_PLAIN_NAME = re.compile(r"[A-Za-z0-9_+][A-Za-z0-9._+-]*")


def read_additions(path):
    """({mode: {names}}, problem) for one guard.json; a missing file adds nothing, and a
    malformed one adds nothing and says why."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}, None
    except OSError as exc:
        return {}, f"{path} could not be read ({exc.strerror or exc})"
    try:
        data = json.loads(text)
    except ValueError:
        return {}, f"{path} is not valid JSON"
    allow = data.get("allow") if isinstance(data, dict) else None
    if not isinstance(allow, dict) or not set(allow) <= set(BASH_MODES):
        return {}, f'{path} is not shaped {{"allow": {{"readonly"|"exec"|"dev": [names]}}}}'
    out = {}
    for mode, names in allow.items():
        if not isinstance(names, list):
            return {}, f"{path} has a non-list under {mode}"
        for name in names:
            if not isinstance(name, str) or not _PLAIN_NAME.fullmatch(name):
                return {}, f"{path} lists {name!r}, which is not a plain command name"
        out[mode] = {name.lower() for name in names}
    return out, None


def config_additions():
    """[(scope, path, additions, problem)] for the user and project guard.json files."""
    found = []
    for scope, folder in (("user", fwlib.user_config_dir()), ("project", fwlib.project_folder())):
        path = folder / GUARD_CONFIG
        additions, problem = read_additions(path)
        found.append((scope, path, additions, problem))
    return found


def command_lists():
    """({mode: allowed command basenames}, [problems]); each mode also gets the modes
    before it (exec has readonly's list, dev has exec's)."""
    defaults = json.loads((fwlib.plugin_root() / "guard-commands.json").read_text(encoding="utf-8"))
    sources = [{m: {n.lower() for n in names} for m, names in defaults["allow"].items()}]
    problems = []
    for _, _, additions, problem in config_additions():
        sources.append(additions)
        if problem:
            problems.append(problem)
    lists, acc = {}, set()
    for mode in BASH_MODES:
        for source in sources:
            acc |= source.get(mode, set())
        lists[mode] = set(acc)
    return lists, problems


def user_guard_file():
    if os.environ.get("XDG_CONFIG_HOME"):
        return str(fwlib.user_config_dir() / GUARD_CONFIG)
    return "~/.config/firstwright/guard.json"


def _can_match_git(part):
    """True when a glob path part can name `.git` (any letter case) in the shell."""
    if part[:1] not in ".[":
        return False  # a leading `*` or `?` is checked by expanding it
    return any(fnmatch.fnmatchcase(name, form) for name, form in
               ((".git", part), (".git", part.lower()), (".GIT", part), (".GIT", part.upper())))


def _canon(path):
    """The path with its folder's links resolved (the last part itself is kept)."""
    return os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))


def _ancestors(path):
    while True:
        yield path
        parent = os.path.dirname(path)
        if parent == path:
            return
        path = parent


def _has_links(path, limit=2000):
    """True when copying or moving the path could carry a link (or the guard cannot tell)."""
    if not os.path.lexists(path) or os.path.islink(path):
        return True
    count = 0
    for folder, dirs, files in os.walk(path):
        for name in dirs + files:
            count += 1
            if count > limit or os.path.islink(os.path.join(folder, name)):
                return True
    return False


def archive_names(path):
    """Member names of a tar or zip archive: [] when it does not exist, None when the guard
    cannot read it."""
    import tarfile
    import zipfile

    if not os.path.lexists(path):
        return []
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as archive:
                return archive.namelist()
        with tarfile.open(path) as archive:
            return archive.getnames()
    except (OSError, EOFError, ValueError, tarfile.TarError, zipfile.BadZipFile):
        return None


def _sed_scan(script):
    """(writes, runs) for a sed script: a `w`/`W` command or `s///w` writes a file, and
    GNU sed's `e` command or `s///e` runs a shell command. Anything the scan cannot read
    counts as both, so the caller fails closed."""
    s, n, i = script, len(script), 0
    writes = runs = False

    def line_end(j):
        end = s.find("\n", j)
        return n if end < 0 else end

    def delimited(j):
        """Index after the closing delimiter of a part that starts at s[j] (the opener)."""
        delim = s[j]
        j += 1
        while j < n and s[j] != delim:
            j += 2 if s[j] == "\\" else 1
        if j >= n:
            raise ValueError
        return j + 1

    def address(j):
        if j < n and s[j] == "$":
            return j + 1
        if j < n and s[j].isdigit():
            while j < n and (s[j].isdigit() or s[j] == "~"):
                j += 1
            return j
        if j < n and s[j] in "/\\":
            if s[j] == "\\":
                j += 1
            j = delimited(j)
            while j < n and s[j] in "IM":
                j += 1
        return j

    try:
        while i < n:
            c = s[i]
            if c in " \t\n;{}":
                i += 1
                continue
            if c == "#":
                i = line_end(i)
                continue
            i = address(i)
            if i < n and s[i] == ",":
                i += 1
                if i < n and s[i] in "+~":
                    i += 1
                i = address(i)
            while i < n and s[i] in " \t!":
                i += 1
            if i >= n:
                break
            c = s[i]
            i += 1
            if c in "{}=dDgGhHnNpPxzF":
                continue
            if c in "aic":  # text to the end of the line, continued by a trailing backslash
                while True:
                    end = line_end(i)
                    i = end + 1
                    if end >= n or (len(s[:end]) - len(s[:end].rstrip("\\"))) % 2 == 0:
                        break
            elif c in ":btTvqQlL":
                while i < n and s[i] not in ";\n}":
                    i += 1
            elif c in "rRwW":
                writes = writes or c in "wW"
                i = line_end(i)
            elif c == "e":
                runs = True
                i = line_end(i)
            elif c in "sy":
                if i >= n or s[i] in "\n\\":
                    raise ValueError
                j = delimited(i)
                i = delimited(j - 1)
                if c == "y":
                    continue
                while i < n and s[i] in "gpiImMe0123456789w":
                    if s[i] == "e":
                        runs = True
                    if s[i] == "w":
                        writes = True
                        i = line_end(i)
                        break
                    i += 1
            else:
                raise ValueError
    except ValueError:
        return True, True
    return writes, runs


# ---------------------------------------------------------------- bash: checks


class Checker:
    def __init__(self, mode, payload, role_name="this role"):
        self.mode = mode
        self.payload = payload
        self.role_name = role_name
        self._commands = None
        self.wrapper_chdir = False
        self.home_cwd = _cwd(payload)
        self._root = None
        self.cmd_id = 0  # the simple command being checked
        self.links = []  # (path, cmd_id): links commands in this line create
        self.uses = []  # (path, cmd_id): paths commands write to, run, enter or point git at
        self._ignored = {}  # work-tree-relative path -> git-ignored build output

    @property
    def root(self):
        """The project's work tree (see workspace), found once per call."""
        if self._root is None:
            self._root = workspace(self.payload)
        return self._root

    @property
    def commands(self):
        """(allowed basenames for this mode, config problems), read once per call."""
        if self._commands is None:
            lists, problems = command_lists()
            self._commands = (lists[self.mode], problems)
        return self._commands

    def allow_command(self, base, name, first, cwd, scope):
        """The command word must be on the mode's list, or name a file in the project."""
        allowed, problems = self.commands
        if re.search(r"[\\/]", name.lstrip("=")):
            text = fwlib.native_path(scope.text(first) or "")
            path = text if os.path.isabs(text) else os.path.join(cwd or "", text)
            if cwd is not None or os.path.isabs(text):
                if workspace_rel(path, self.payload) is not None:
                    return  # project code, like `npm test`
                real = command_base(os.path.basename(os.path.realpath(path)))
                if base in allowed and (real in allowed or re.sub(r"[-.]?[0-9][0-9.]*$", "", real) in allowed):
                    return
                if base in allowed:
                    block(f"`{name}` is a link to `{real}`, which is not on the {self.mode} command "
                          f"list for {self.role_name}.")
        elif base in allowed:
            return
        elif name in scope.functions and name not in SHELL_BUILTINS and shutil.which(name) is None:
            # A function this command line defines; its body is checked where it is
            # defined, and if the definition does not run, no such command exists either.
            return
        note = "".join(f" Ignored {p}." for p in problems)
        block(f"`{base}` is not on the {self.mode} command list for {self.role_name}; add it under "
              f"{self.mode} in .firstwright/guard.json or {user_guard_file()} if it is safe.{note}")

    # ----------------------------------------------------- shells and commands

    def run(self, text, cwd, level=0):
        if level > 4:
            block("the command nests shells too deeply for the guard to check; simplify it.")
        try:
            shell = shellparse.parse(text)
        except shellparse.ParseError as exc:
            block(f"the guard cannot read this command ({exc}); write it in plain shell syntax.")
        self.run_shell(shell, cwd, level)

    def run_shell(self, shell, cwd, level):
        # A variable is trusted only when one certain top-level assignment sets it and
        # nothing else binds it (loops, read, export, a second assignment...).
        counts, other = {}, set(shell.bound)
        for cmd in shell.cmds:
            words = cmd.words
            names = []
            while words and _assignment(words[0]):
                names.append(_assignment(words[0]))
                words = words[1:]
            for name in names:
                if not words and _certain(cmd):
                    counts[name] = counts.get(name, 0) + 1
                else:
                    other.add(name)
            for word in words:
                text = shellparse._literal(word)
                m = text and re.match(r"([A-Za-z_][A-Za-z0-9_]*)(=|$)", text)
                if m:
                    other.add(m.group(1))
        trusted = {name for name, n in counts.items() if n == 1 and name not in other}
        scope = Scope(other | set(counts))
        scope.functions = shell.functions
        for name in shell.bound:  # `${HOME:=x}`, arithmetic
            check_env(name)

        for cmd in shell.cmds:
            self.cmd_id += 1
            words = cmd.words
            assigns = []
            while words and _assignment(words[0]):
                assigns.append(words[0])
                words = words[1:]
            for word in assigns:
                self.check_assign(word, cwd, scope, prefix=bool(words))
            for op, target in cmd.redirs:
                if op != "<":
                    self.target(target, "content", cwd, scope, "redirection")
            argv = self.argv(words, cmd, cwd, scope, level, opaque=False)
            if not words:
                if _certain(cmd):
                    for word in assigns:
                        if _assignment(word) in trusted:
                            scope.vars[_assignment(word)] = _assignment_value(word)
                continue
            if argv and argv[0] in ("cd", "pushd", "popd", "chdir"):
                cwd = self.cd(argv, cmd, cwd, scope)

    def cd(self, argv, cmd, cwd, scope):
        """The shell's folder after a directory change, or None when it cannot be known."""
        name, args = argv
        if name != "cd" or not _certain(cmd):
            return None
        _, ops = split_args(args, scope)
        if len(ops) != 1:
            return None
        target = scope.text(ops[0])
        if not target or target == "-":
            return None
        target = fwlib.native_path(target)
        if not os.path.isabs(target):
            if cwd is None:
                return None
            target = os.path.join(cwd, target)
        target = os.path.normpath(target)
        if not os.path.isdir(target):
            return None
        self.use(target)
        return target

    def check_assign(self, word, cwd, scope, prefix):
        """A variable assignment; PATH may only gain project folders, for one command."""
        name = _assignment(word)
        if name == "PATH" and prefix and self.project_path(_assignment_value(word), cwd):
            return
        check_env(name, scope.text(_assignment_value(word)))

    def project_path(self, value, cwd):
        """True for `<dirs>:$PATH` or `$PATH:<dirs>` where every added folder is in the
        project, out of `.git` (and, for exec, not a test path it could write)."""
        segs = value.segs
        at = [k for k, seg in enumerate(segs) if seg == ("var", "PATH")]
        if value.brace or len(at) != 1 or any(kind != "lit" for kind, _ in segs[:at[0]] + segs[at[0] + 1:]):
            return False
        before = "".join(v for _, v in segs[:at[0]])
        after = "".join(v for _, v in segs[at[0] + 1:])
        if (before and not before.endswith(":")) or (after and not after.startswith(":")):
            return False
        for raw in before[:-1].split(":") * bool(before) + after[1:].split(":") * bool(after):
            if not raw:
                return False  # an empty entry is the current folder
            entry = fwlib.native_path(raw)
            if not os.path.isabs(entry) and cwd is None:
                return False
            path = os.path.normpath(os.path.join(cwd or "", entry))
            self.use(path)
            rel = workspace_rel(path, self.payload)
            if rel is None or (self.mode == "exec" and is_test_path(rel)):
                return False
        return True

    def argv(self, words, cmd, cwd, scope, level, opaque):
        """Check one command's words; returns (name, args) after wrappers, or None."""
        while words:
            first = words[0]
            name = shellparse._literal(first)
            if name is None or first.glob or not name:
                block(
                    f"the guard cannot read the command name `{first.raw}` (it comes from an "
                    "expansion, a substitution or a glob); write the command out literally."
                )
            if re.search(r"[\\/]", name.lstrip("=")):
                self.run_file(first, "command", cwd, scope, name)
            base = command_base(name)
            self.allow_command(base, name, first, cwd, scope)
            args = words[1:]
            line = " ".join([base] + [scope.text(a) or "?" for a in args])
            self.policy_line(line)
            at, wide = 0, False
            if base in RUNNER_GLOBALS:
                at, cwd, wide = self.runner_globals(base, args, scope, cwd)
                self.policy_line(" ".join([base] + [scope.text(a) or "?" for a in args[at:]]))
            verb = scope.text(args[at]) if at < len(args) else None
            if (base, verb) == ("uv", "tool") and at + 1 < len(args):
                sub = scope.text(args[at + 1])
                if sub is None or sub.startswith("-"):
                    block("the guard cannot tell which `uv tool` command runs; write "
                          "`uv tool run <command>` without options before `run`.")
                if sub == "run":
                    at, verb = at + 1, "tool run"
            if base in LIGHT_GLOBALS:
                at = self.light_verb(base, args, scope)
                verb = scope.text(args[at]) if at < len(args) else None
                self.policy_line(" ".join([base] + [scope.text(a) or "?" for a in args[at:]]))
            self.check_verb(base, verb, args, at, scope)
            if base in WRAPPERS or (base, verb) in RUNNERS:
                spec = WRAPPERS.get(base) or RUNNERS[(base, verb)]
                self.wrapper_chdir = False
                words = self.unwrap(base, args if base in WRAPPERS else args[at + 1:], scope, cwd, spec)
                if words is None:
                    return None
                if self.wrapper_chdir:
                    cwd = None
                continue
            inner = self.runner_inner(base, args[at:], verb, scope, cwd, wide)
            if inner is not None:
                words, cwd = inner
                continue
            break
        else:
            return None
        if opaque:
            self.opaque(base, args, scope)
        self.command(base, args, cmd, cwd, scope, level)
        return base, args

    def policy_line(self, line):
        if PUBLISH.search(line):
            block("publishing/merging/PR operations need explicit user approval via the orchestrator.")
        found = REGISTRY.search(line)
        if found:
            block(f"`{found.group(0)}` publishes, versions, changes registry or account settings or "
                  "runs a package to create a project; no role may do that without explicit user "
                  "approval via the orchestrator.")
        if DEPLOY.search(line) and not DEPLOY_SAFE.search(line):
            block(f"`{line.split()[0]}` can deploy or change infrastructure; needs explicit user approval.")
        if self.mode in ("readonly", "exec") and INSTALL.search(line):
            block("installing/updating dependencies is not allowed in this role.")

    def light_verb(self, base, args, scope):
        """Index of the verb of a tool in LIGHT_GLOBALS: cargo's `+toolchain` and leading
        options are skipped (those in LIGHT_GLOBALS take the next word)."""
        values, i = LIGHT_GLOBALS[base], 0
        while i < len(args):
            text = scope.text(args[i])
            if text is None or not (text.startswith("-") or (base == "cargo" and text.startswith("+"))):
                return i
            if text == "--":
                return i + 1
            i += 2 if text in values else 1
        return i

    def check_verb(self, base, verb, args, at, scope):
        """Bare `yarn` installs (readonly, exec); readonly reaches READONLY_VERBS only."""
        texts = {scope.text(a) for a in args}
        if base == "yarn" and verb is None and self.mode != "dev" and not texts & VERSION_FLAGS:
            block("bare `yarn` installs dependencies, which this role may not; run `yarn <script>` "
                  "or `yarn test`.")
        if self.mode != "readonly" or base not in READONLY_VERBS:
            return
        if at < len(args) and verb is None:
            block(f"the guard cannot read the `{base}` verb (`{args[at].raw}`); write it out literally.")
        if verb is None and (base in RUNNER_GLOBALS or texts <= VERSION_FLAGS):
            return
        if verb in READONLY_VERBS[base]:
            return
        if base in RUNNER_VERBS and verb is not None and verb not in RUNNER_VERBS[base] \
                and not verb.startswith("-"):
            return  # a package.json script or binary, checked by runner_inner
        allowed = ", ".join(f"`{base} {v}`" for v in sorted(READONLY_VERBS[base]))
        block(f"`{base} {verb or ' '.join(t or '?' for t in texts)}` is not on the readonly verb "
              f"list for {self.role_name}; read-only roles run package managers and build tools "
              f"only to test, check, audit and list ({allowed}).")

    def runner_globals(self, base, args, scope, cwd):
        """(index of the verb, folder it runs in, whether it reaches other workspace
        packages) after a runner's global options; unknown options fail closed."""
        opts, at = self.wrapper_options(base, args, scope, RUNNER_GLOBALS[base], cwd)
        for name, value in opts:
            if name in RUNNER_GLOBALS[base]["chdir"]:
                text = scope.text(value) if value is not None else None
                cwd = (os.path.normpath(os.path.join(cwd, fwlib.native_path(text)))
                       if text and cwd is not None else None)
        return at, cwd, any(name in RUNNER_SELECT for name, _ in opts)

    def runner_inner(self, base, rest, verb, scope, cwd, wide):
        """(words, cwd) of the command a runner verb runs, or None when it runs a
        package.json script or a verb of the runner's own (checked as today)."""
        if verb is None:
            return None
        if base == "yarn" and verb == "workspace":
            # `yarn workspace <name> <args>` is yarn again, inside a workspace package.
            if len(rest) < 3:
                return None
            return [Word.literal_word("yarn")] + rest[2:], None
        if base == "yarn" and verb == "workspaces":
            if len(rest) == 2 and scope.text(rest[1]) in ("info", "list"):
                return None
            block("`yarn workspaces` may only list workspaces (`info`, `list`); other forms run "
                  "commands the guard cannot check.")
        if (base, verb) in RUN_VERBS:
            opts, i = self.wrapper_options(base, rest[1:], scope, RUN_VERBS[(base, verb)], cwd)
            if any(name in RUN_VERBS[(base, verb)]["chdir"] for name, _ in opts):
                cwd = None
            wide = wide or any(name in RUNNER_SELECT for name, _ in opts)
            words = rest[1:][i:]
        elif base in RUNNER_VERBS and verb not in RUNNER_VERBS[base]:
            words = rest
        else:
            return None
        if not words:
            return None
        name = scope.text(words[0])
        if name is None:
            block(f"the guard cannot read what `{base}` runs (`{words[0].raw}`); write it out literally.")
        if name in self.package_scripts(cwd, wide):
            return None
        # Not a script: the runner runs a binary (or file) by that name, checked as a command.
        return words, cwd

    def package_scripts(self, cwd, wide):
        """Script names in package.json from the folder up to the work tree; with `wide` or an
        unknown folder, in every package.json of the work tree (node_modules and dot folders
        skipped, bounded)."""
        files = []
        if cwd is not None:
            for folder in _ancestors(os.path.realpath(cwd)):
                files.append(os.path.join(folder, "package.json"))
                if folder == self.root:
                    break
        if wide or cwd is None:
            for count, (folder, dirs, names) in enumerate(os.walk(self.root)):
                dirs[:] = [d for d in dirs if d != "node_modules" and not d.startswith(".")]
                if count >= MAX_PACKAGE_FOLDERS:
                    break
                if "package.json" in names:
                    files.append(os.path.join(folder, "package.json"))
        scripts = set()
        for path in files:
            try:
                with open(path, encoding="utf-8") as handle:
                    found = json.load(handle).get("scripts")
            except (OSError, ValueError, AttributeError):
                continue
            if isinstance(found, dict):
                scripts.update(found)
        return scripts

    def go(self, args, cwd, scope, level):
        """go's -exec, -toolexec and -vettool run a program: denied outside dev, and in dev
        that program is checked like a command (with the built binary as its argument)."""
        texts = [scope.text(a) for a in args]
        if None in texts:
            block("the guard cannot read an argument of `go`; write it out literally.")
        at = self.light_verb("go", args, scope)
        if texts[at:at + 1] == ["env"] and any(
                re.fullmatch(r"--?[wu](=.*)?", t, re.DOTALL) for t in texts[at + 1:]):
            block("`go env -w`/`-u` changes the user's go configuration (GOFLAGS can make go run "
                  "other programs); no role may do that.")
        for k, text in enumerate(texts):
            profile = GO_PROFILE.fullmatch(text)
            if profile:
                value = (Word.literal_word(profile.group(4)) if profile.group(3)
                         else args[k + 1] if k + 1 < len(args) else None)
                if value is not None:
                    kind = "tree" if profile.group(2) == "outputdir" else "profile"
                    self.target(value, kind, cwd, scope, f"go -{profile.group(2)}")
            match = GO_PROGRAM.fullmatch(text)
            if not match:
                continue
            if self.mode != "dev":
                block(f"`go {text.split('=')[0]}` runs another program; not allowed in this role.")
            program = match.group(3) if match.group(2) else (texts[k + 1] if k + 1 < len(texts) else None)
            if not program:
                block(f"the guard cannot read the program given to `go {text}`.")
            self.run(program + " go-binary", cwd, level + 1)

    def wrapper_options(self, base, args, scope, spec, cwd=None):
        """([(option, value word or None)], index of the first operand) for a wrapper's
        leading options, read from its full table; anything unknown fails closed."""
        opts, i = [], 0
        known = spec["values"] | spec["flags"] | spec["optional"] | spec["deny"] | spec["chdir"] | spec["module"]
        longs = {o[2:] for o in known if o.startswith("--")}

        def unknown(text):
            block(f"the guard does not know the `{base}` option `{text}`, so it cannot tell which "
                  "command runs; write the command without it.")

        while i < len(args):
            word = args[i]
            text = scope.text(word)
            if base in ("env", "sudo", "doas") and _assignment(word):
                self.check_assign(word, cwd, scope, prefix=True)
                i += 1
                continue
            if base in ("env", "sudo", "doas") and text is not None and not text.startswith("-") and "=" in text:
                check_env(_set_name(word), text.partition("=")[2])  # a quoted `"NAME=value"`
                i += 1
                continue
            if text is None:
                block(f"the guard cannot read an argument of `{base}`; write it out literally.")
            if text == "--":
                return opts, i + 1
            if base == "env" and text == "-":
                i += 1
                continue
            if not text.startswith("-") or text == "-":
                break
            if base == "nice" and re.fullmatch(r"-[0-9]+", text):
                i += 1
                continue
            if text.startswith("--"):
                name, eq, value = text[2:].partition("=")
                full = long_option(name, longs, base)
                if full is None:
                    unknown(text)
                option = "--" + full
                if option in spec["deny"]:
                    block(f"`{base} {option}` runs commands in a way the guard cannot check.")
                if eq and option in spec["flags"]:
                    unknown(text)
                if option in spec["values"] or option in spec["chdir"]:
                    if eq:
                        opts.append((option, Word.literal_word(value)))
                    else:
                        opts.append((option, args[i + 1] if i + 1 < len(args) else None))
                        i += 1
                else:
                    opts.append((option, Word.literal_word(value) if eq else None))
            else:
                for j in range(1, len(text)):
                    option, rest = "-" + text[j], text[j + 1:]
                    if option in spec["deny"]:
                        block(f"`{base} {option}` runs commands in a way the guard cannot check.")
                    if option in spec["values"] or option in spec["chdir"]:
                        if rest:
                            opts.append((option, Word.literal_word(rest)))
                        else:
                            opts.append((option, args[i + 1] if i + 1 < len(args) else None))
                            i += 1
                        break
                    if option in spec["optional"]:
                        opts.append((option, Word.literal_word(rest) if rest else None))
                        break
                    if option not in spec["flags"] and option not in spec["module"]:
                        unknown(text)
                    opts.append((option, None))
            i += 1
        return opts, i

    def unwrap(self, base, args, scope, cwd, spec):
        """The command a wrapper runs, or None when it runs none (`command -v git`)."""
        opts, i = self.wrapper_options(base, args, scope, spec, cwd)
        names = {n for n, _ in opts}
        if base == "command" and names & {"-v", "-V"}:
            return None
        for name, value in opts:
            if base in SCRIPT_RUNNERS and name in ("-c", "--call"):
                return self.inline_script(base, scope.text(value) if value is not None else None)
            if base == "time" and name in ("-o", "--output") and value is not None:
                self.target(value, "content", None, scope, "time")
            if name in spec["chdir"]:
                self.wrapper_chdir = True
        if names & spec["module"]:
            return [Word.literal_word("python"), Word.literal_word("-m")] + args[i:]
        skip = spec["skip"]
        while skip and i < len(args):
            if scope.text(args[i]) is None:
                block(f"the guard cannot read an argument of `{base}`; write it out literally.")
            skip, i = skip - 1, i + 1
        return args[i:]

    def inline_script(self, base, script):
        if script is None:
            block(f"the guard cannot read the script given to `{base}`; write it out literally.")
        self.nested.append(script)

    def opaque(self, base, args, scope):
        """xargs and find -exec add arguments the guard never sees."""
        guarded = (
            base == "git" or base in FILE_ALL or base in FILE_LAST or base in COMPRESSORS
            or base in {"mv", "chmod", "chown", "chgrp", "dd", "tee", "sort", "curl", "wget",
                        "tar", "unzip", "zip", "patch", "sed", "gsed", "perl", "ruby", "xargs",
                        "find", "eval", "split", "csplit", "trap", "ditto"}
            or base in AWK or base in SOURCE
            or (base in SHELLS and not any((scope.text(a) or "").startswith("-") and "c" in (scope.text(a) or "")
                                           for a in args))
        )
        if guarded:
            block(f"`xargs`/`find -exec` would run `{base}` with arguments the guard cannot see; "
                  "list the files explicitly instead.")

    def command(self, base, args, cmd, cwd, scope, level):
        if base == "eval":
            block("`eval` runs text the guard cannot check; write the command out directly.")
        if base == "alias" and any("=" in (scope.text(a) or "=") for a in args):
            block("defining aliases hides commands from the guard.")
        if base == "hash" and any(scope.text(a) == "-p" for a in args):
            block("`hash -p` hides commands from the guard.")
        self.option_table(base, args, cmd, cwd, scope, level)
        self.lint(base, args, cwd, scope)
        if base == "claude" and not guard_options.claude_allowed([scope.text(a) for a in args]):
            block(guard_options.CLAUDE_RULE)
        if PY_RUNNERS.fullmatch(base):
            for word in args:
                text = scope.text(word)
                if text and posixpath.basename(text.replace("\\", "/")) in USER_ONLY:
                    self.user_only(self.resolve(text, cwd, f"`{base}` runs"), base)
                elif text is None and "CLAUDE_PLUGIN_ROOT" in word.raw and any(
                    word.raw.rstrip("\"'").endswith(f"/scripts/{name}") for name in USER_ONLY
                ):
                    # The plugin root is unreadable here, but the path names firstwright's
                    # own user-only script.
                    self.user_only_blocked(base)
        if base in ENV_SETTERS:
            for word in args:
                name = _set_name(word)
                if name is None and base in ("export", "declare", "typeset", "local", "readonly"):
                    block(f"the guard cannot read which variable `{base}` sets ('{word.raw}'); "
                          "write the name out literally.")
                text = scope.text(word)
                check_env(name, text.partition("=")[2] if text and "=" in text else None)
        elif base in ("for", "select") and args:
            check_env(scope.text(args[0]))
        elif base == "printf":
            texts = [scope.text(w) for w in args]
            for k, text in enumerate(texts[:-1]):
                if text == "-v":
                    check_env(texts[k + 1])
        if base == "git":
            return self.git(args, cwd, scope)
        if base in SHELLS:
            return self.shell(base, args, cmd, cwd, scope, level)
        if base == "trap" and len(args) >= 2:
            text = scope.text(args[0])
            if text is None:
                block("the guard cannot read the command given to `trap`.")
            if not text.startswith("-"):
                self.run(text, None, level + 1)
            return
        if base == "watch":
            _, ops = split_args(args, scope, {"-n", "--interval", "-d"})
            texts = [scope.text(w) for w in ops]
            if None in texts:
                block("the guard cannot read the command given to `watch`.")
            return self.run(" ".join(texts), cwd, level + 1)
        if base == "go":
            self.go(args, cwd, scope, level)
        if base == "xargs":
            return self.xargs(args, cmd, cwd, scope, level)
        if base == "find":
            return self.find(args, cmd, cwd, scope, level)
        if base in SOURCE and args:
            return self.run_file(args[0], "script", cwd, scope, base)
        if base in ("chmod", "chflags") and self.mode == "readonly":
            block(f"`{base}` changes file modes; read-only role.")
        if base in ARCHIVERS and self.mode == "readonly" and not archive_lists(base, [scope.text(a) for a in args]):
            block(f"`{base}` creates or extracts archive files (and can make links); read-only role. "
                  "Only its listing form may run.")
        if base in AWK:
            self.awk(base, args, cwd, scope)
        if base in ("sed", "gsed"):
            self.sed(base, args, cwd, scope)
        if base in ("perl", "ruby"):
            self.script_editor(base, args, cwd, scope)
        targets = (self.patch_targets(args, cmd, cwd, scope) if base == "patch"
                   else self.write_targets(base, args, scope))
        for word, kind in targets:
            self.target(word, kind, cwd, scope, base)
        self.landing(base, args, cwd, scope)
        for path in self.made_links(base, args, cwd, scope):
            self.links.append((path, self.cmd_id))

    # ----------------------------------------------------- option tables

    def option_table(self, base, args, cmd, cwd, scope, level):
        """Read a listed command's options from its table (guard_options.TABLES): unknown
        options fail closed, write options feed the write-target check, and options that
        run a program are denied outside dev (in dev that program is checked as a command).
        Commands without a table (user additions) are not option-checked."""
        table = guard_options.TABLES.get(base)
        if table is None:
            return
        if base == "tar":
            args = tar_words(args, scope)
        opts, ops = self.read_table(base, args, scope, table)
        for name, kind, value in opts:
            self.table_option(base, name, kind, value, cmd, cwd, scope, level)
        self.table_specials(base, opts, ops, cwd, scope, level)

    def read_table(self, base, args, scope, table):
        """([(option, kind, value)], operands) of a command, read with its table."""
        known = table["opts"]
        longs = {k[2:] for k in known if k.startswith("--")}
        opts, ops = [], []
        i, only = 0, False
        # `ln -s` makes only symbolic links (judged by their real path where used), so a
        # word it cannot read there cannot turn on a hard link.
        links = base in LINK_COMMANDS and not (base == "ln" and ln_symbolic(args, scope))

        def unknown(text):
            block(f"the guard does not know the `{base}` option `{text}`, so it cannot tell whether "
                  "it writes files or runs programs; leave it out or use another form.")

        def value_word(attached):
            nonlocal i
            if attached is not None:
                return Word.literal_word(attached)
            i += 1
            return args[i] if i < len(args) else None

        while i < len(args):
            word = args[i]
            text = scope.text(word)
            if text is None:
                # A literal start does not help a command that makes links: the guard does
                # not track quotes, and an unquoted expansion (`x$F`) splits into more words.
                lead = word.segs[0] if word.segs else ("", "")
                if (links or (table["risky"] and not (
                        lead[0] == "lit" and lead[1] and not lead[1].startswith("-")))) and not only:
                    block(f"the guard cannot read an argument of `{base}` (`{word.raw}`), which could "
                          "be an option that writes files, makes hard links or runs programs; write "
                          "it out literally, or put it after `--`.")
                ops.append(word)
                i += 1
                continue
            if only or not text.startswith("-") or text == "-":
                ops.append(word)
                only = only or table["posix"]
                i += 1
                continue
            if text == "--":
                only = True
                i += 1
                continue
            attached = None
            if text in known:
                name = text
            elif table["operand"] and re.fullmatch(table["operand"], text):
                ops.append(word)
                i += 1
                continue
            elif table["numeric"] and re.fullmatch(r"-[0-9][0-9.]*[A-Za-z]?", text):
                i += 1
                continue
            elif text.startswith("--"):
                raw, eq, value = text[2:].partition("=")
                if table["expand"] and raw.startswith("expand-"):
                    raw = raw[len("expand-"):]
                    if raw in guard_options.CURL_WRITES or known.get("--" + raw, "w") in "wWt":
                        block(f"`{base} {text}` writes to a path built from variables, which the "
                              "guard cannot check; write the path out literally.")
                full = long_option(raw, longs, base)
                if full is None and table["negate"] and raw.startswith("no-"):
                    full = long_option(raw[3:], longs, base)
                    if full is not None and known["--" + full] != "f":
                        full = None
                if full is None:
                    unknown(text)
                name = "--" + full
                if eq and known[name] in "fmdiX":
                    unknown(text)
                attached = value if eq else None
            else:
                name = None
                for j in range(1, len(text)):
                    letter = "-" + text[j]
                    kind = known.get(letter)
                    if kind is None:
                        unknown(text)
                    if kind in guard_options.VALUED or kind in "o2X":
                        name, attached = letter, text[j + 1:] or None
                        break
                    opts.append((letter, kind, None))
                if name is None:
                    i += 1
                    continue
            kind = known[name]
            if kind in guard_options.VALUED:
                value = value_word(attached)
            elif kind == "o":
                value = Word.literal_word(attached) if attached is not None else None
            elif kind == "2":
                value = (value_word(attached), value_word(None))
            elif kind == "X":
                value = [Word.literal_word(attached)] if attached is not None else []
                while i + 1 < len(args) and scope.text(args[i + 1]) != ";":
                    i += 1
                    value.append(args[i])
                i += 1  # the closing `;`, if any
            else:
                value = None
            opts.append((name, kind, value))
            i += 1
        return opts, ops

    def table_option(self, base, name, kind, value, cmd, cwd, scope, level):
        what = f"{base} {name}"
        if kind == "d":
            block(f"`{what}` reads options or commands from elsewhere, which the guard cannot check; "
                  "leave it out.")
        if kind in "mM" and self.mode != "dev":
            block(f"`{what}` writes files the guard cannot check; not allowed in this role.")
        if kind in "xX":
            if self.mode != "dev":
                block(f"`{what}` runs another program; not allowed in this role.")
            if kind == "X":
                if not value:
                    block(f"the guard cannot read the command given to `{what}`.")
                self.argv(value, cmd, cwd, scope, level + 1, opaque=True)
                return
            text = scope.text(value) if value is not None else None
            if not text:
                block(f"the guard cannot read the program given to `{what}`; write it out literally.")
            self.run(text, cwd, level + 1)
        if kind in "wWt" and value is not None and scope.text(value) != "-":
            self.target(value, {"w": "content", "W": "file", "t": "tree"}[kind], cwd, scope, what)

    def table_specials(self, base, opts, ops, cwd, scope, level):
        """Operands that are output files, and values the table alone cannot judge."""
        names = {name for name, _, _ in opts}
        values = [(name, scope.text(value) if value is not None and not isinstance(value, (tuple, list))
                   else None) for name, _, value in opts]
        outs = []
        if base in ("uniq", "xxd", "split") and len(ops) >= 2:
            outs.append(ops[1])  # `uniq IN OUT`, `xxd [-r] IN OUT`, `split IN PREFIX`
        if base == "yq" and names & {"-i", "--inplace", "--in-place"}:
            files = ops[1:] if ops and scope.text(ops[0]) in ("e", "eval", "ea", "eval-all") else ops
            outs += files if "--from-file" in names or len(files) < 2 else files[1:]
        for word in outs:
            if scope.text(word) != "-":
                self.target(word, "content", cwd, scope, base)
        if base == "mktemp":
            for name, value in values:
                if name == "--tmpdir" and value:
                    self.target(Word.literal_word(value), "tree", cwd, scope, "mktemp --tmpdir")
        if base == "tar" and names & TAR_DENIED:
            block(f"`tar {min(names & TAR_DENIED)}` renames or removes files in ways the guard "
                  "cannot check; leave it out.")
        if base == "bat" and self.mode != "dev" and ops and scope.text(ops[0]) == "cache":
            block("`bat cache` writes bat's cache; not allowed in this role.")
        program = None
        for name, value in values:
            if base == "bat" and name == "--paging" and value == "always":
                program = "less"  # bat pages through less, which runs LESSOPEN filters
            if base == "tar" and name == "--checkpoint-action" and (value is None or "exec=" in value):
                program = (value or "").partition("exec=")[2] or None
                if program is None:
                    block("the guard cannot read the command given to `tar --checkpoint-action`.")
            if base == "curl" and name in ("-w", "--write-out") and (
                    value is None or value.startswith("@") or "%output{" in value):
                block("`curl --write-out` can write files (`%output{...}`, or a format read from a "
                      "file) that the guard cannot check; write the format out without them.")
        if program is not None:
            if self.mode != "dev":
                block(f"`{base}` would run another program (`{program}`); not allowed in this role.")
            self.run(program, cwd, level + 1)

    def lint(self, base, args, cwd, scope):
        """Linters, formatters and some build tools: only check-only forms outside dev, and
        output files they are told to write are write targets in every mode."""
        if base not in guard_options.LINTERS:
            return
        texts = [scope.text(a) for a in args]
        if None in texts and self.mode != "dev" and base in guard_options.FLAG_WRITERS:
            block(f"the guard cannot read an argument of `{base}`, which could turn on a write "
                  "form; write it out literally.")
        readable = [t for t in texts if t is not None]
        form, outputs, hint = guard_options.lint_check(base, readable)
        if form and self.mode != "dev":
            block(guard_options.lint_reason(base, form, hint))
        for text in outputs:
            if text and text != "-" and posixpath.normpath(text) not in DEV_FILES:
                self.target(Word.literal_word(text), "file", cwd, scope, f"{base} output")
        for text in guard_options.tree_outputs(base, readable):
            self.target(Word.literal_word(text), "tree", cwd, scope, f"{base} cache")

    # ----------------------------------------------------- links and running files

    def use(self, path):
        self.uses.append((path, self.cmd_id))

    def made_links(self, base, args, cwd, scope):
        """Paths where the command may create links; readonly and exec may create none,
        and dev only links that point into the project."""
        dests, sources, makes = [], [], False
        if base in ("ln", "link"):
            opts, ops = split_args(args, scope, {"-t", "-S", "--target-directory", "--suffix"})
            names = {n for n, _ in opts}
            dirs = [v for n, v in opts if n in ("-t", "--target-directory")]
            makes = True
            folder = None
            if dirs:
                folder, sources = dirs[0], ops
            elif len(ops) >= 2:
                sources = ops[:-1]
                dest = self.resolve(scope.text(ops[-1]) or "", cwd, f"`{base}`")
                if os.path.isdir(dest) and "-n" not in names and "-T" not in names:
                    folder = ops[-1]
                else:
                    dests.append(dest)
            else:
                folder, sources = Word.literal_word("."), ops
            if folder is not None:
                root = self.resolve(scope.text(folder) or "", cwd, f"`{base}`")
                names_made = [os.path.basename((scope.text(s) or "").rstrip("/\\")) for s in sources]
                # A name the guard cannot read could be any entry: the whole folder counts.
                dests += [os.path.join(root, n) if n else root for n in names_made]
            # A symbolic link is judged by its real path wherever it is used later, so dev may
            # point one anywhere; a hard link is the file itself, so it must be the project's.
            if self.mode == "dev" and not ln_symbolic(args, scope):
                for word in sources:
                    self.hard_link_source(base, word, cwd, scope)
        elif base == "cp":
            opts, ops = split_args(args, scope, FILE_LAST["cp"])
            names = {n for n, _ in opts}
            makes = bool(names & CP_LINKS)
            dirs = [v for n, v in opts if n in ("-t", "--target-directory")]
            if self.mode == "dev" and names & {"-l", "--link"}:
                for word in ops if dirs else ops[:-1]:
                    self.hard_link_source(base, word, cwd, scope)
            tree = names & CP_TREE and any(
                _has_links(self.resolve(scope.text(w) or "", cwd, "`cp`"))
                for w in (ops if dirs else ops[:-1]))
            if makes or tree:
                dests = [self.resolve(scope.text(w) or "", cwd, "`cp`") for w in (dirs or ops[-1:])]
        elif base == "mv":
            opts, ops = split_args(args, scope, {"-t", "-S", "--target-directory", "--suffix"})
            dirs = [v for n, v in opts if n in ("-t", "--target-directory")]
            moved = ops if dirs else ops[:-1]
            if any(_has_links(self.resolve(scope.text(w) or "", cwd, "`mv`")) for w in moved):
                dests = [self.resolve(scope.text(w) or "", cwd, "`mv`") for w in (dirs or ops[-1:])]
        elif base in ("rsync", "ditto", "tar", "unzip"):
            trees = [w for w, kind in self.write_targets(base, args, scope) if kind == "tree"]
            if base == "rsync":
                opts, ops = split_args(args, scope, FILE_LAST["rsync"])
                makes = bool({n for n, _ in opts} & RSYNC_LINKS)
                if self.mode == "dev":
                    for word in [v for n, v in opts if n == "--link-dest"]:
                        self.link_dest(word, ops, cwd, scope)
            elif base in ("tar", "unzip"):
                makes = bool(trees)  # extracting
            if makes or base == "ditto":  # ditto keeps links; it is only tracked
                dests = [self.resolve(scope.text(w) or "", cwd, f"`{base}`") for w in trees]
        if makes and self.mode != "dev":
            block(f"`{base}` can create links, which this role may not; a link made in a command "
                  "is not visible to the guard until it exists.")
        return dests

    def landing(self, base, args, cwd, scope):
        """Copies, moves, links and extractions into a folder: each entry they put there is
        checked against firstwright's own configuration (`cp -R x/ .` puts x's entries)."""
        if base in ("tar", "unzip"):
            return self.archive_landing(base, args, cwd, scope)
        if base not in ("cp", "mv", "ln", "link", "install", "ditto", "rsync"):
            return
        values = FILE_LAST.get(base) or {"-t", "-S", "--target-directory", "--suffix"}
        opts, ops = split_args(args, scope, values)
        dirs = [v for n, v in opts if n in ("-t", "--target-directory")]
        dest_word, sources = (dirs[0], ops) if dirs else (ops[-1], ops[:-1]) if len(ops) >= 2 else (None, [])
        dest_text = scope.text(dest_word) if dest_word is not None else None
        if not dest_text or (cwd is None and not os.path.isabs(fwlib.native_path(dest_text))):
            return  # target() has judged (or blocked) the destination already
        dest = self.resolve(dest_text, cwd, f"`{base}`")
        if not dirs and not os.path.isdir(dest):
            return
        for word in sources:
            text = scope.text(word)
            names = None
            if text is not None:
                contents = base == "ditto" or (base in ("cp", "rsync") and re.search(r"[\\/]\.?$", text))
                if not contents:
                    names = [os.path.basename(text.rstrip("/\\"))]
                elif cwd is not None or os.path.isabs(fwlib.native_path(text)):
                    src = self.resolve(text, cwd, f"`{base}`")
                    names = os.listdir(src) if os.path.isdir(src) else [os.path.basename(src)]
            self.check_landing(base, dest, names)

    def archive_landing(self, base, args, cwd, scope):
        trees = [w for w, kind in self.write_targets(base, args, scope) if kind == "tree"]
        if not trees:
            return
        if base == "tar":
            if args and (scope.text(args[0]) or "-")[:1] not in ("-", ""):
                args = [Word.literal_word("-" + scope.text(args[0]))] + args[1:]
            opts, _ = split_args(args, scope, valued("tar"))
            files = [v for n, v in opts if n in ("-f", "--file")]
        else:
            files = split_args(args, scope, {"-d", "-x"})[1][:1]
        text = scope.text(files[0]) if files else None
        if not text or text == "-" or (cwd is None and not os.path.isabs(fwlib.native_path(text))):
            names = None
        else:
            names = archive_names(self.resolve(text, cwd, f"`{base}`"))
            if names == []:
                return  # no such archive yet: tar fails, unless an earlier command makes it
        for tree in trees:
            tree_text = scope.text(tree)
            if tree_text and (cwd is not None or os.path.isabs(fwlib.native_path(tree_text))):
                self.check_landing(base, self.resolve(tree_text, cwd, f"`{base}`"), names)

    def check_landing(self, what, dest, names):
        """Block when an entry named `names` (None: any) put into `dest` is firstwright config."""
        if names is None:
            root = protected_config(dest, self.payload, whole=True)
            if root:
                block_config(f"`{what}` (with entries the guard cannot list)", dest, root)
            return
        for name in names:
            path = os.path.normpath(os.path.join(dest, name))
            root = protected_config(path, self.payload, whole=True)
            if root:
                block_config(f"`{what}`", path, root)

    def hard_link_source(self, base, word, cwd, scope):
        """A hard link is the file itself: its source (every match of a glob, and anything
        inside a folder) must be in the project and not protected configuration."""
        text = scope.text(word) if word is not None else None
        if text is None:
            block(f"`{base}` hard-links '{word.raw if word is not None else ''}', which the guard "
                  "cannot resolve.")
        path = self.resolve(text, cwd, f"`{base}` links")
        for found in (self.expand(path, f"`{base}`") if word.glob else []) + [path]:
            root = protected_config(found, self.payload, whole=True)
            if root:
                block_config(f"`{base}` (a hard link)", text if found == path else found, root)
            if workspace_rel(found, self.payload) is None:
                block(f"`{base}` would hard-link '{text}', which is outside the project's work tree or "
                      "inside `.git`; writing to the link would change that file.")

    def link_dest(self, word, ops, cwd, scope):
        """`rsync --link-dest=DIR` hard-links from DIR, which is relative to the destination."""
        text = scope.text(word) if word is not None else None
        dest = scope.text(ops[-1]) if ops else None
        if text is not None and not os.path.isabs(fwlib.native_path(text)):
            if not dest:
                block("`rsync --link-dest` gets a relative folder and a destination the guard cannot "
                      "read; write both out literally.")
            text = os.path.join(self.resolve(dest, cwd, "`rsync`"), fwlib.native_path(text))
            word = Word.literal_word(text)
        self.hard_link_source("rsync --link-dest", word, cwd, scope)

    def run_file(self, word, kind, cwd, scope, what):
        """A file run as code: a shell's script, `source`, a command named by its path.

        In readonly and exec it must not be outside the work tree (scratch included), so a
        script written to scratch cannot run commands the role may not; commands named by a
        path may also come from the system, but never from scratch or `.git`.
        """
        text = scope.text(word)
        if text is None or word.glob:
            block(f"the guard cannot read the file `{what}` would run ('{word.raw}'); write it out "
                  "literally.")
        path = self.resolve(text, cwd, f"`{what}` runs")
        self.use(path)
        self.user_only(path, what)
        if self.mode == "dev":
            return
        rel = workspace_rel(path, self.payload)
        if rel is not None:
            return
        real = os.path.realpath(path)
        if kind == "script" or fwlib._within(real, self.root) or fwlib.is_scratch_path(real, self.payload):
            block(f"`{what}` would run '{text}' as code, and it is outside the project's work tree "
                  "or inside `.git` (links resolved); this role may only run files in the project.")

    def user_only(self, path, what):
        """firstwright's own migrate.py and eject.py change the user's setup; the guard cannot
        see inside a script, so every role is refused them by name. A file counts when it sits
        in this guard's folder or in a folder that also holds guard.py and fwlib.py (another
        copy of the plugin's scripts); project files named migrate.py stay under the normal rules."""
        name = os.path.basename(path)
        if name not in USER_ONLY:
            return
        folder = os.path.dirname(os.path.realpath(path))
        if os.path.normcase(folder) == os.path.normcase(SCRIPTS_HERE) or all(
                os.path.isfile(os.path.join(folder, f)) for f in ("guard.py", "fwlib.py")):
            self.user_only_blocked(what, name)

    def user_only_blocked(self, what, name="migrate.py or eject.py"):
        block(f"`{what}` would run firstwright's `{name}`, a user-only command: only the user "
              "runs it, from the main session, never a subagent. Ask the main session to "
              "have the user run it.")

    def awk(self, base, args, cwd, scope):
        """awk programs: `system()` and pipes run commands; `print > file` writes; loaded
        extensions (gawk's `inplace`) edit files."""
        opts, ops = self.awk_options(base, args, scope)
        programs = [v for n, v in opts if n == "e"]
        has_file = False
        for name, value in opts:
            if name in "fE":
                has_file = True
                if value is None:
                    block(f"`{base} -{name}` needs a file the guard can read.")
                self.run_file(value, "script", cwd, scope, f"{base} -{name}")
            elif name in "il":
                self.awk_library(base, name, value, cwd, scope)
            elif name == "v":
                if re.match(r"\s*inplace", (scope.text(value) or "inplace") if value else "", re.IGNORECASE):
                    block(f"`{base}` would set the `inplace` extension's variables, which edit files.")
            elif name in AWK_DEFAULT_OUT:
                out = value if value is not None else Word.literal_word(AWK_DEFAULT_OUT[name])
                self.target(out, "content", cwd, scope, f"{base} -{name}")
            elif name == "D":
                block(f"`{base}`'s debugger reads commands the guard cannot check.")
            elif name == "W" and not MAWK_W.fullmatch(scope.text(value) or "" if value else ""):
                block(f"the guard does not allow `{base} -W {scope.text(value) if value else ''}`.")
        if not programs and not has_file and ops:
            programs = ops[:1]
        for word in programs:
            text = scope.text(word)
            if text is None:
                block(f"the guard cannot read the `{base}` program; write it out literally.")
            if AWK_RUNS.search(text):
                block(f"`{base}` would run a command (`system()` or a pipe), which the guard cannot "
                      "check; run the command directly.")
            if re.search(r"@(load|include)\b", text) and (self.mode != "dev" or re.search(r"inplace", text, re.IGNORECASE)):
                block(f"`{base}` would load code the guard cannot see.")
            text = awk_outside_parens(text)
            if not AWK_PRINT_TO.search(text):
                continue
            if self.mode != "dev":
                block(f"`{base}` would write a file with `print >`; use the Edit/Write tool or "
                      "write to scratch with a shell redirection.")
            for m in AWK_PRINT_FILE.finditer(text):
                name = m.group(1).strip()
                if not (name.startswith('"') and name.endswith('"') and len(name) >= 2):
                    block(f"`{base}` writes to a file named by an expression the guard cannot read.")
                self.target(Word.literal_word(name[1:-1]), "content", cwd, scope, base)

    def awk_options(self, base, args, scope):
        """([(short letter, value word or None)], operands) as gawk, mawk and BSD awk read
        them; an option none of them knows fails closed."""
        opts, ops, i = [], [], 0
        while i < len(args):
            word = args[i]
            text = scope.text(word)
            i += 1
            if text is None or not text.startswith("-") or text == "-":
                ops.extend(args[i - 1:])
                break
            if text == "--":
                ops.extend(args[i:])
                break
            if text.startswith("--"):
                name, eq, value = text[2:].partition("=")
                full = long_option(name, AWK_LONG, base)
                if full is None:
                    block(f"the guard does not know the `{base}` option `{text}`; write it without it.")
                letter = AWK_LONG[full]
                if letter in AWK_SHORT_VALUES:
                    val = Word.literal_word(value) if eq else (args[i] if i < len(args) else None)
                    i += 0 if eq else 1
                    opts.append((letter, val))
                elif letter:
                    opts.append((letter, Word.literal_word(value) if eq else None))
                elif eq:
                    block(f"the guard does not know the `{base}` option `{text}`; write it without it.")
                continue
            for j in range(1, len(text)):
                letter, rest = text[j], text[j + 1:]
                if letter in AWK_SHORT_VALUES:
                    val = Word.literal_word(rest) if rest else (args[i] if i < len(args) else None)
                    i += 0 if rest else 1
                    opts.append((letter, val))
                    break
                if letter in AWK_SHORT_OPTIONAL:
                    opts.append((letter, Word.literal_word(rest) if rest else None))
                    break
                if letter not in AWK_SHORT_FLAGS:
                    block(f"the guard does not know the `{base}` option `-{letter}`; write it without it.")
        return opts, ops

    def awk_library(self, base, letter, value, cwd, scope):
        """gawk `-i`/`-l`: only a file in the project named by its path (never `inplace`)."""
        text = scope.text(value) if value is not None else None
        if not text or not re.search(r"[\\/]", text) or os.path.basename(text).lower().startswith("inplace"):
            block(f"`{base} -{letter}` may load only a file in the project named by its path; "
                  "it would load code the guard cannot see (such as the `inplace` editor).")
        path = self.resolve(text, cwd, f"`{base} -{letter}` loads")
        if workspace_rel(path, self.payload) is None or not os.path.isfile(path):
            block(f"`{base} -{letter}` would load '{text}', which is not a file in the project.")
        self.use(path)

    def sed(self, base, args, cwd, scope):
        """sed scripts may not run commands (`e`) or write files (`w`); options are read
        as GNU and BSD sed read them, and an unknown one fails closed."""
        scripts, ops, explicit = [], [], False
        i, only = 0, False

        def value_at(rest, k):
            return (Word.literal_word(rest), k) if rest else ((args[k], k + 1) if k < len(args) else (None, k))

        def take(letter, word):
            nonlocal explicit
            if letter == "e":
                scripts.append(scope.text(word) if word is not None else None)
                explicit = True
            elif letter == "f":
                if word is None:
                    block(f"`{base} -f` needs a script file the guard can read.")
                self.run_file(word, "script", cwd, scope, f"{base} -f")
                explicit = True
            elif letter == "l" and word is not None:
                # GNU reads a line length; BSD reads no value, so this may be the script.
                scripts.append(scope.text(word))

        while i < len(args):
            word = args[i]
            text = scope.text(word)
            i += 1
            if only or text is None or not text.startswith("-") or text == "-":
                ops.append(word)
            elif text == "--":
                only = True
            elif text.startswith("--"):
                name, eq, value = text[2:].partition("=")
                full = long_option(name, SED_LONG, base)
                if full is None:
                    block(f"the guard does not know the `{base}` option `{text}`; write it without it.")
                letter = SED_LONG[full]
                if letter == "i":
                    block("in-place shell editing (sed -i/perl -i) bypasses file-ownership and design "
                          "checks; use the Edit tool instead.")
                if letter:
                    val, i = (Word.literal_word(value), i) if eq else value_at("", i)
                    take(letter, val)
                elif eq:
                    block(f"the guard does not know the `{base}` option `{text}`; write it without it.")
            else:
                for j in range(1, len(text)):
                    letter = text[j]
                    if letter in "iI":
                        block("in-place shell editing (sed -i/perl -i) bypasses file-ownership and "
                              "design checks; use the Edit tool instead.")
                    if letter in "efl":
                        val, i = value_at(text[j + 1:], i)
                        take(letter, val)
                        break
                    if letter not in SED_FLAGS:
                        block(f"the guard does not know the `{base}` option `-{letter}`; write it "
                              "without it.")
        if not explicit and ops:
            scripts.append(scope.text(ops[0]))
        for script in scripts:
            if script is None:
                block("the guard cannot read this sed script; write it out literally.")
            writes, runs = _sed_scan(script)
            if runs:
                block("sed's `e` command runs shell commands the guard cannot check (or the guard "
                      "cannot read this sed script); run the command directly.")
            if writes:
                block("sed's `w` command writes files the guard cannot check; use the Edit tool instead.")

    def shell(self, base, args, cmd, cwd, scope, level):
        i, has_c = 0, False
        while i < len(args):
            text = scope.text(args[i])
            if text is None:
                break
            if text == "--":
                i += 1
                break
            if text[:1] in "-+" and len(text) > 1:
                if not text.startswith("--") and "c" in text[1:]:
                    has_c = True
                if text in ("-o", "+o", "-O", "+O", "--rcfile", "--init-file"):
                    i += 1
                i += 1
                continue
            break
        if has_c:
            script = scope.text(args[i]) if i < len(args) else None
            if script is None:
                block(f"the guard cannot read the script given to `{base} -c`; write it out literally.")
            return self.run(script, cwd, level + 1)
        if i < len(args):
            return self.run_file(args[i], "script", cwd, scope, base)
        if cmd.stdin_docs and all(doc is not None for doc in cmd.stdin_docs):
            for doc in cmd.stdin_docs:
                self.run(doc, cwd, level + 1)
            return
        block(f"`{base}` would read commands from stdin or a pipe, which the guard cannot check; "
              f"use `{base} -c '...'` or a script file.")

    def xargs(self, args, cmd, cwd, scope, level):
        _, i = self.wrapper_options("xargs", args, scope, XARGS)
        if i < len(args):
            self.argv(args[i:], cmd, cwd, scope, level, opaque=True)

    def find(self, args, cmd, cwd, scope, level):
        texts = [scope.text(a) for a in args]
        starts = []
        for word, text in zip(args, texts, strict=True):
            if text is not None and (text.startswith("-") or text in ("(", "!", ")")):
                break
            starts.append(word)
        i = 0
        while i < len(args):
            text = texts[i]
            if text in ("-exec", "-execdir", "-ok", "-okdir"):
                end = i + 1
                while end < len(args) and texts[end] not in (";", "+"):
                    end += 1
                self.argv(args[i + 1:end], cmd, cwd, scope, level, opaque=True)
                i = end
            elif text == "-delete":
                for word in starts or [Word.literal_word(".")]:
                    self.target(word, "tree", cwd, scope, "find -delete")
            elif text in ("-fprint", "-fprint0", "-fprintf", "-fls") and i + 1 < len(args):
                self.target(args[i + 1], "content", cwd, scope, "find")
            i += 1

    def script_editor(self, base, args, cwd, scope):
        stops = "efl" if base in ("sed", "gsed") else "IMmFCdx0eE"
        scripts, explicit = [], False
        i = 0
        while i < len(args):
            text = scope.text(args[i]) or ""
            if text.startswith("--in-place"):
                block("in-place shell editing (sed -i/perl -i) bypasses file-ownership and design "
                      "checks; use the Edit tool instead.")
            if text.startswith("--expression="):
                scripts.append(text[len("--expression="):])
                explicit = True
                i += 1
                continue
            if text == "--expression" and i + 1 < len(args):
                scripts.append(scope.text(args[i + 1]))
                explicit = True
                i += 2
                continue
            if text.startswith("-") and not text.startswith("--") and len(text) > 1:
                for j, letter in enumerate(text[1:], 1):
                    if letter == "i" or (letter == "I" and base in ("sed", "gsed")):
                        block("in-place shell editing (sed -i/perl -i) bypasses file-ownership and "
                              "design checks; use the Edit tool instead.")
                    if letter in stops:
                        if letter == "e" and base in ("sed", "gsed"):
                            rest = text[j + 1:]
                            if rest:
                                scripts.append(rest)
                            elif i + 1 < len(args):
                                scripts.append(scope.text(args[i + 1]))
                                i += 1
                            explicit = True
                        elif letter == "f" and base in ("sed", "gsed"):
                            rest = text[j + 1:]
                            file = Word.literal_word(rest) if rest else (args[i + 1] if i + 1 < len(args) else None)
                            if file is None:
                                block(f"`{base} -f` needs a script file the guard can read.")
                            self.run_file(file, "script", cwd, scope, f"{base} -f")
                            i += 0 if rest else 1
                            explicit = True
                        break
            elif not explicit and base in ("sed", "gsed") and not scripts:
                scripts.append(scope.text(args[i]))
            i += 1
        for script in scripts if base in ("sed", "gsed") else ():
            if script is None:
                block("the guard cannot read this sed script; write it out literally.")
            writes, runs = _sed_scan(script)
            if runs:
                block("sed's `e` command runs shell commands the guard cannot check (or the guard "
                      "cannot read this sed script); run the command directly.")
            if writes:
                block("sed's `w` command writes files the guard cannot check; use the Edit tool instead.")

    def write_targets(self, base, args, scope):
        """[(word, kind)] for every path the command creates, changes or removes."""
        if base in FILE_ALL:
            return [(w, "file") for w in split_args(args, scope, FILE_ALL[base])[1]]
        if base == "mkdir":
            return [(w, "folder") for w in split_args(args, scope, {"-m", "--mode"})[1]]
        if base in ARCHIVERS:
            return [] if archive_lists(base, [scope.text(w) for w in args]) else [(Word.literal_word("."), "tree")]
        if base == "mv":
            opts, ops = split_args(args, scope, {"-t", "-S", "--target-directory", "--suffix"})
            dirs = [v for n, v in opts if n in ("-t", "--target-directory")]
            dest = dirs or ops[-1:]
            sources = ops if dirs else ops[:-1]
            return [(w, "file") for w in sources] + [(w, "tree") for w in dest]
        if base in FILE_LAST:
            opts, ops = split_args(args, scope, FILE_LAST[base])
            dirs = [v for n, v in opts if n in ("-t", "--target-directory")]
            logs = [(v, "file") for n, v in opts if n == "--log-file"]
            if dirs:
                return [(w, "tree") for w in dirs] + logs
            return [(ops[-1] if len(ops) >= 2 else Word.literal_word("."), "tree")] + logs
        if base in ("chmod", "chown", "chgrp", "chflags"):
            ops = [w for w in args if (scope.text(w) or "") not in CHMOD_FLAGS
                   and not (scope.text(w) or "").startswith("--")]
            reference = any((scope.text(w) or "").startswith("--reference") for w in args)
            return [(w, "file") for w in (ops if reference else ops[1:])]
        if base in COMPRESSORS:
            opts, ops = split_args(args, scope, {"-S", "--suffix"})
            names = {n for n, _ in opts}
            if names & {"-c", "--stdout", "--to-stdout", "-l", "--list", "-t", "--test"}:
                return []
            return [(w, "file") for w in ops]
        if base == "dd":
            return [(Word.literal_word(t[3:]), "content") for t in (scope.text(w) or "" for w in args)
                    if t.startswith("of=")] + [(w, "content") for w in args if scope.text(w) is None]
        if base == "tee":
            return [(w, "content") for w in split_args(args, scope)[1]]
        if base == "sort":
            opts, _ = split_args(args, scope, {"-o", "--output", "-k", "--key", "-t", "--field-separator",
                                                "-T", "--temporary-directory", "-S", "--buffer-size",
                                                "--parallel", "--files0-from", "--batch-size",
                                                "--compress-program", "--random-source"})
            return [(v, "content") for n, v in opts if n in ("-o", "--output")]
        if base == "curl":
            return self.curl_targets(args, scope)
        if base == "wget":
            return self.wget_targets(args, scope)
        if base == "tar":
            return self.tar_targets(args, scope)
        if base == "unzip":
            opts, _ = split_args(args, scope, {"-d", "-x"})
            if {n for n, _ in opts} & {"-l", "-t", "-p", "-Z", "-v"}:
                return []
            dirs = [v for n, v in opts if n == "-d"]
            return [(w, "tree") for w in dirs or [Word.literal_word(".")]]
        if base == "zip":
            _, ops = split_args(args, scope, {"-b", "-n", "-t", "-tt", "-x", "-i", "-O", "--out"})
            return [(w, "file") for w in ops[:1]]
        if base in ("split", "csplit"):
            return [(Word.literal_word("."), "tree")]
        if base == "patch":
            opts, _ = split_args(args, scope, {"-p", "-d", "-o", "-i", "-r", "-B", "-D", "-F", "-z",
                                                "-V", "-Y", "-g", "--directory", "--output", "--input"})
            names = {n for n, _ in opts}
            if names & {"--dry-run", "-C", "--check"}:
                return []
            outs = [v for n, v in opts if n in ("-o", "--output")]
            dirs = [v for n, v in opts if n in ("-d", "--directory")]
            return [(w, "content") for w in outs or dirs or [Word.literal_word(".")]]
        if base == "mknod":
            return [(w, "file") for w in split_args(args, scope, {"-m"})[1][:1]]
        return []

    def remote_files(self, folder, urls, scope, unnamed):
        """Targets of a download into `folder`: each URL's file, when its name is known,
        and the folder itself when a name is not (`unnamed`, or a URL without one)."""
        text = scope.text(folder)
        out, whole = [], unnamed or not urls or text is None
        for url in urls if text is not None else ():
            name = url_file_name(scope.text(url))
            if name is None:
                whole = True
            else:
                out.append((Word.literal_word(posixpath.join(text, name)), "file"))
        return out + ([(folder, "tree")] if whole else [])

    def curl_targets(self, args, scope):
        opts, ops = split_args(args, scope, valued("curl"))
        names = {n for n, _ in opts}
        out = []
        for name, value in opts:
            if name in ("-o", "--output", "-D", "--dump-header", "-c", "--cookie-jar", "--trace",
                        "--trace-ascii", "--stderr", "--libcurl", "--etag-save") \
                    and scope.text(value) != "-":
                out.append((value, "content"))
        if names & {"-O", "--remote-name", "--remote-name-all"}:
            # The file lands in --output-dir (or here) under the URL's name, or the server's
            # name with -J; that one is unknown, so the folder counts as well.
            dirs = [v for n, v in opts if n == "--output-dir"]
            urls = ops + [v for n, v in opts if n == "--url"]
            out += self.remote_files(dirs[-1] if dirs else Word.literal_word("."), urls, scope,
                                     bool(names & {"-J", "--remote-header-name"}))
        return out

    def wget_targets(self, args, scope):
        opts, ops = split_args(args, scope, valued("wget"))
        names = {n for n, _ in opts}
        out = [(v, "content") for n, v in opts
               if n in ("-o", "-a", "--output-file", "--append-output")]
        docs = [v for n, v in opts if n in ("-O", "--output-document")]
        if docs:
            out += [(v, "content") for v in docs if scope.text(v) != "-"]
        elif "--spider" not in names:
            dirs = [v for n, v in opts if n in ("-P", "--directory-prefix")]
            # Recursion, server-chosen names and URL lists write files the guard cannot name.
            unnamed = bool(names & {"-r", "--recursive", "-m", "--mirror", "-p", "--page-requisites",
                                    "-x", "--force-directories", "--protocol-directories",
                                    "--content-disposition", "--trust-server-names", "-i",
                                    "--input-file", "-B", "--base"})
            out += self.remote_files(dirs[-1] if dirs else Word.literal_word("."), ops, scope, unnamed)
        return out

    def patch_targets(self, args, cmd, cwd, scope):
        """The files a `patch` run changes: read from the patch (`-i`, a second operand, or
        `<` / here-doc input), with `-p` leading folders stripped (every strip level when
        `-p` is not given), under `-d`. A patch the guard cannot read is blocked, naming it."""
        opts, ops = split_args(args, scope, valued("patch"))
        names = {n for n, _ in opts}
        if names & {"--dry-run", "-C", "--check"}:
            return []
        outs = [v for n, v in opts if n in ("-o", "--output")]
        if outs:
            return [(w, "content") for w in outs]
        dirs = [v for n, v in opts if n in ("-d", "--directory")]
        folder = dirs[-1] if dirs else Word.literal_word(".")
        fallback = [(folder, "content")]
        if ops:
            return [(ops[0], "file")]  # `patch FILE [PATCH]` changes FILE only
        strips = [scope.text(v) for n, v in opts if n in ("-p", "--strip")]
        text = self.patch_text(opts, cmd, cwd, scope)
        if text is None:
            inputs = ([v for n, v in opts if n in ("-i", "--input")]
                      or [w for op, w in cmd.redirs if op == "<"])
            named = ", ".join(f"'{scope.text(w) or w.raw}'" for w in inputs)
            block(f"the guard cannot read the patch {named or 'on standard input'} (missing, "
                  "unreadable, too large or not one file), so it cannot tell which files `patch` "
                  "changes; give one existing patch file with `-i FILE` or `< FILE`.")
        folder_text = scope.text(folder)
        if folder_text is None or (strips and not (strips[-1] or "").isdigit()):
            return fallback
        out = []
        for name in patch_file_names(text):
            parts = [p for p in name.split("/") if p]
            levels = [int(strips[-1])] if strips else range(len(parts))
            for level in levels:
                if level < len(parts):
                    rel = "/".join(parts[level:])
                    path = name if level == 0 and name.startswith("/") else posixpath.join(folder_text, rel)
                    out.append((Word.literal_word(path), "file"))
        return out or fallback

    def patch_text(self, opts, cmd, cwd, scope):
        """The patch `patch` reads, or None when the guard cannot read it."""
        inputs = [v for n, v in opts if n in ("-i", "--input")]
        if not inputs:
            if cmd.stdin_docs:
                return None if None in cmd.stdin_docs else "\n".join(cmd.stdin_docs)
            inputs = [w for op, w in cmd.redirs if op == "<"]
        if len(inputs) != 1:
            return None
        text = scope.text(inputs[-1])
        if not text or text == "-" or (cwd is None and not os.path.isabs(fwlib.native_path(text))):
            return None
        try:
            with open(self.resolve(text, cwd, "`patch` reads"), encoding="utf-8",
                      errors="replace") as handle:
                body = handle.read(MAX_PATCH_BYTES + 1)
        except OSError:
            return None
        return body if len(body) <= MAX_PATCH_BYTES else None

    def tar_targets(self, args, scope):
        args = tar_words(args, scope)
        opts, _ = split_args(args, scope, valued("tar"))
        names = {n for n, _ in opts}
        out = []
        if names & {"-x", "--extract", "--get"} and not names & {"-O", "--to-stdout"}:
            dirs = [v for n, v in opts if n in ("-C", "--directory")]
            out.append((dirs[-1] if dirs else Word.literal_word("."), "tree"))
        if names & {"-c", "--create", "-r", "--append", "-u", "--update", "-A", "--catenate",
                    "--concatenate", "--delete"}:
            files = [v for n, v in opts if n in ("-f", "--file")]
            out += [(v, "file") for v in files if scope.text(v) != "-"] or [(Word.literal_word("."), "file")]
        if names & {"-g", "--listed-incremental"}:
            out += [(v, "file") for n, v in opts if n == "-g"]
        return out

    # ----------------------------------------------------- git

    def git(self, args, cwd, scope):
        where = self.git_folder(cwd)
        tree_word = None
        i = 0
        while i < len(args):
            text = scope.text(args[i])
            if text is None:
                block("the guard cannot read this git option; write it out literally.")
            if (text in GIT_CONFIG_OVERRIDES or text.startswith(("--exec-path", "--config-env"))
                    or (text.startswith("-c") and not text.startswith("--"))):
                block(f"`git {text}` overrides git configuration or programs; the orchestrator owns git.")
            if text == "-p" or (text.startswith("--pag") and "--paginate".startswith(text)):
                block(f"`git {text}` starts a pager, a program the guard cannot check; leave it out.")
            name, eq, value = text.partition("=") if text.startswith("--") else (text, "", "")
            if name in GIT_GLOBAL_WITH_VALUE:
                word = Word.literal_word(value) if eq else (args[i + 1] if i + 1 < len(args) else None)
                # The shell expands an unquoted glob before git reads it (`--work-tree .cl*`).
                if args[i].glob or (word is not None and word.glob):
                    block(f"`git {name}` gets a folder with an unquoted glob, which the shell expands "
                          "first and the guard cannot match exactly; name the folder literally.")
                if name == "--work-tree":
                    # git resolves it after every `-C` has moved it
                    tree_word = word
                elif name in GIT_LOCATIONS:
                    path = self.git_location(name, word, where, scope)
                    where = path if name == "-C" else where
                i += 1 if eq else 2
                continue
            if not text.startswith("-"):
                break
            i += 1
        if tree_word is not None:
            where = self.git_work_tree(tree_word, where, scope)
        if i >= len(args):
            return
        sub = scope.text(args[i])
        rest = args[i + 1:]
        if sub not in GIT_ALLOWED[self.mode]:
            block(f"`git {sub}` changes repository state or is not on this role's git allowlist; "
                  "the orchestrator owns git.")
        for word in rest:
            if not scope.git_safe(word):
                block(f"`git {sub}` gets an argument the guard cannot read (`{word.raw}`); "
                      "write it out literally.")
            if sub in GIT_OUTPUT_SUBS and not scope.hashes_only(word):
                block(f"`git {sub}` gets a substitution that could print `--output=<file>`; only "
                      "`git merge-base` and plain `git rev-list` substitutions may reach it.")
        texts = [scope.text(w) for w in rest]
        for k, text in enumerate(texts):
            if text is None or not text.startswith("--"):
                continue
            name, eq, value = text[2:].partition("=")
            if name and any(option.startswith(name) for option in GIT_DENIED_OPTIONS):
                block(f"`git {sub} {text}` is not allowed; the orchestrator owns git.")
            if name and "output".startswith(name):
                if eq:
                    self.target(Word.literal_word(value), "content", cwd, scope, "git --output")
                elif k + 1 < len(rest):
                    self.target(rest[k + 1], "content", cwd, scope, "git --output")
        if sub in ("rm", "mv"):
            self.git_paths(sub, rest, where, scope)
        if sub == "apply" and (None in texts or not _apply_reads_only(texts)):
            block("`git apply` may run only as `--check`, `--stat`, `--numstat` or `--summary` "
                  "(the patch's paths could change any file, firstwright's config included); "
                  "apply the change with the edit tools instead.")
        listing = GIT_LISTING.get(sub)
        # A word the guard cannot read could be any option once the shell splits it.
        if listing and (None in texts or not listing(texts)):
            block(f"`git {sub}` is allowed only in its read-only listing form for this role; "
                  "the orchestrator owns git.")

    def git_paths(self, sub, words, where, scope):
        """`git rm` and `git mv` paths may not reach protected configuration: by the literal
        path, by every match of a shell glob, nor by git's own pathspec patterns (`*?[\\`,
        quoted or not, where `*` also crosses `/`); pathspec magic and paths read from a
        file are refused, as is any path the guard cannot read."""
        paths_only = False
        for word in words:
            text = scope.text(word)
            if text is None:
                block(f"`git {sub}` gets a path the guard cannot read (`{word.raw}`); write it out "
                      "literally.")
            if not paths_only and text == "--":
                # after `--` every word is a path, one starting with `-` too
                paths_only = True
                continue
            if not paths_only and text.startswith("--"):
                name = text[2:].partition("=")[0]
                if name and "pathspec-from-file".startswith(name):
                    block(f"`git {sub} {text}` reads its paths from a file the guard cannot check; "
                          "name the paths in the command.")
                continue
            if not paths_only and text.startswith("-"):
                continue
            if text.startswith(":"):
                block(f"`git {sub} {text}` uses pathspec magic, which the guard cannot check; name "
                      "the paths plainly.")
            path = os.path.normpath(os.path.join(where, fwlib.native_path(text)))
            for found in (self.expand(path, f"`git {sub}`") if word.glob else []) + [path]:
                root = protected_config(found, self.payload, whole=True)
                if root:
                    block_config(f"`git {sub}`", text if found == path else found, root)
            if GIT_WILD.search(text) or ("\\" in text and os.sep == "/"):
                root = self.pathspec_reaches(sub, text, where)
                if root:
                    block_config(f"`git {sub}` (the pathspec pattern)", text, root)

    def pathspec_reaches(self, sub, text, where):
        """The protected configuration a git pathspec pattern (typed `text`, read from the
        folder `where`) can match, checked against every existing file and folder in it,
        else None. Only the typed text is a pattern: `where` is literal to git, even with
        `*?[` in it. git's `*` crosses `/`; case is ignored (`--icase-pathspecs`,
        case-insensitive volumes)."""
        if ("\\" in text and os.sep == "/") or "[:" in text:
            block(f"`git {sub} {text}` uses an escape or character class in its pattern, which the "
                  "guard cannot match; name the paths plainly.")
        # git drops `..` textually, so a `..` may cancel a part of `where` or of the pattern.
        pattern = os.path.normpath(os.path.join(_glob_escape(where), fwlib.native_path(text)))
        start = _first_wild(pattern)
        if start is None:
            return None
        cut = pattern.rfind(os.sep, 0, start)
        folder, tail = _glob_unescape(pattern[:cut]) or os.sep, pattern[cut + 1:]
        patterns = {os.path.join(_glob_escape(f), tail).casefold().replace("[^", "[!")
                    for f in (folder, os.path.realpath(folder))}
        for root, keep, owner in _config_roots(self.payload):
            for r in {os.path.normpath(root), os.path.realpath(root)}:
                for pattern in patterns:
                    fixed = _glob_unescape(pattern[:_first_wild(pattern)])
                    folded = r.casefold()
                    if not (folded.startswith(fixed) or fixed.startswith(folded + os.sep)):
                        continue
                    if any(fnmatch.fnmatchcase(p.casefold(), pattern) for p in self.tree(r, keep, sub)):
                        return Protected(root, owner)
        return None

    def tree(self, top, keep, sub):
        """`top` and every file and folder under it, except its `keep` sub-folder."""
        found = [top]
        for folder, dirs, files in os.walk(top):
            if folder == top and keep in dirs:
                dirs.remove(keep)
            found += [os.path.join(folder, n) for n in dirs + files]
            if len(found) > MAX_GLOB_MATCHES:
                block(f"`git {sub}` uses a pattern over too many files to check; name the paths instead.")
        return found

    def git_folder(self, cwd):
        """The folder git starts in; it must be inside the project's work tree."""
        if cwd is None:
            block("git would run after a directory change the guard cannot follow; run it from "
                  "the project folder or with `git -C <folder in the project>`.")
        if not self.in_project(cwd):
            block(f"git would run in '{cwd}', outside the project's work tree, where a repo's own "
                  "configuration could run programs; the orchestrator owns git.")
        self.use(cwd)
        return cwd

    def git_location(self, name, word, where, scope):
        """The folder given to `-C`, `--git-dir` or `--work-tree`, which must be in the project."""
        text = scope.text(word) if word is not None else None
        if not text:
            block(f"the guard cannot read the folder given to `git {name}`; write it out literally.")
        path = os.path.normpath(os.path.join(where, fwlib.native_path(text)))
        if not self.in_project(path):
            block(f"`git {name} {text}` points git outside the project's work tree, where a repo's "
                  "own configuration could run programs; the orchestrator owns git.")
        self.use(path)
        return path

    def git_work_tree(self, word, where, scope):
        """The folder git reads pathspecs from with `--work-tree`: the work tree's root when
        git starts outside it, else `where`. A work tree in protected configuration is
        refused outright, since every subcommand (`add -A` too) works on its files."""
        tree = self.git_location("--work-tree", word, where, scope)
        found = protected_config(tree, self.payload)
        if found:
            block_config("`git --work-tree`", tree, found)
        if fwlib._within(os.path.realpath(where), os.path.realpath(tree)):
            return where
        return tree

    def in_project(self, path):
        return fwlib._within(os.path.realpath(path), self.root)

    # ----------------------------------------------------- write targets

    def target(self, word, kind, cwd, scope, what):
        text = scope.text(word)
        if text is None:
            block(f"`{what}` writes to '{word.raw}', which the guard cannot resolve; write the path "
                  "out literally.")
        parts = re.split(r"[\\/]", text)
        if word.glob and any(part[:1] in ".[" and fnmatch.fnmatchcase("..", part) for part in parts):
            block(f"`{what}` uses a pattern that can match '..' ('{text}').")
        if word.glob and any(GLOB_CHARS.search(part) and _can_match_git(part) for part in parts):
            block(f"`{what}` uses a pattern that can match `.git` ('{text}').")
        # Devices are matched on the shell's own POSIX text: on Windows, Git Bash's
        # /dev/null is a device, while os.path would read it as `\dev\null` on a drive.
        if kind == "content" and text.startswith("/"):
            device = posixpath.normpath(text)
            if device in DEV_FILES or device.startswith("/dev/fd/"):
                return
        path = self.resolve(text, cwd, f"`{what}` writes to")
        # A relative path counts as scratch only after an explicit `cd` the guard followed.
        explicit = os.path.isabs(fwlib.native_path(text)) or not isinstance(cwd, InputCwd)
        paths = (self.expand(path, what) if word.glob else []) or [path]
        exec_paths = [rel for p in paths
                      if (rel := self.check_target(p, kind, explicit, what, text if p == path else p, word.raw))]
        if exec_paths:
            allowed = self.ignored(exec_paths)
            for rel in exec_paths:
                if rel not in allowed:
                    block(f"`{what}` would change '{rel}'; testers may change only test paths, *.log, "
                          "scratch files and git-ignored build output, not project code.")

    def resolve(self, text, cwd, what):
        """The absolute, normalized path a shell word names (blocks when it cannot know)."""
        text = fwlib.native_path(text)
        if os.path.isabs(text):
            path = text
        elif cwd is not None and text:
            path = os.path.join(cwd, text)
        else:
            block(f"{what} the relative path '{text}' after a directory change the guard cannot "
                  "follow; use an absolute path.")
        return os.path.normpath(path)

    def expand(self, path, what):
        """Every existing path the shell glob can name, hidden files included (the shell may
        have dotglob on), so each match is checked; [] when nothing matches."""
        drive, rest = os.path.splitdrive(path)
        found = [drive + os.sep]
        for part in [p for p in re.split(r"[\\/]", rest) if p]:
            if not GLOB_CHARS.search(part):
                found = [os.path.join(f, part) for f in found]
                continue
            matches = []
            for folder in found:
                try:
                    names = os.listdir(folder)
                except OSError:
                    continue
                matches += [os.path.join(folder, n) for n in names if fnmatch.fnmatchcase(n, part)]
            found = matches
            if len(found) > MAX_GLOB_MATCHES:
                block(f"`{what}` uses a pattern with too many matches to check; name the folders instead.")
        return [p for p in found if os.path.lexists(p)]

    def check_target(self, path, kind, explicit, what, text, raw):
        """Check one resolved target; returns its work-tree path when exec mode may change
        it only if it is git-ignored build output, else None."""
        self.use(path)
        root = protected_config(path, self.payload, whole=kind in ("file", "folder", "profile"))
        if root:
            block_config(f"`{what}`", text, root)
        real = os.path.realpath(path)
        if kind != "content" and fwlib._within(self.root, real) and not (kind == "tree" and real == self.root):
                block(f"`{what}` would change '{text}', which holds the whole project.")
        if explicit and fwlib.is_loose_scratch(path, self.payload):
            return None
        rel = workspace_rel(path, self.payload)
        if kind == "tree" and rel is None and real == self.root:
            rel = "."
        if kind == "content":
            if rel is not None and (rel.endswith(".log") or (self.mode == "exec" and is_test_path(rel))):
                return None
            if what == "redirection":
                block(f"shell write to '{raw}'. Use the Edit/Write tool for file changes "
                      "(shell writes are only for scratch files in the system temp folder or "
                      "session scratchpad, /dev/null, and *.log in the project).")
            tests = ", test paths" if self.mode == "exec" else ""
            then = (" Write it to scratch, then move it into place with `mv`." if self.mode == "dev"
                    else " Write it to scratch instead.")
            block(f"`{what}` would write its output to '{raw}'; command output may go only to scratch "
                  f"files (system temp folder or session scratchpad), /dev/null{tests} and *.log "
                  f"in the project.{then}")
        if self.mode == "readonly":
            block(f"`{what}` modifies the filesystem ('{text}'); read-only role.")
        if rel is None:
            block(f"`{what}` would change '{text}', which is outside the project's git work tree, "
                  "is the work tree itself or is inside `.git` (links resolved).")
        # Folders (mkdir) may go anywhere in the project for testers too; go test profiles,
        # like other files, only to test paths and *.log.
        if self.mode != "exec" or kind == "folder" or is_test_path(rel) or rel.endswith(".log"):
            return None
        if rel == ".":
            block(f"`{what}` would change the project folder itself; testers may change only test "
                  "paths, *.log, scratch files and git-ignored build output.")
        return rel

    def ignored(self, rels):
        """The work-tree paths that are git-ignored and hold no tracked file (build output).

        Asks git once per batch and caches the answer; if git cannot answer, nothing counts.
        """
        todo = [r for r in dict.fromkeys(rels) if r not in self._ignored]
        if todo:
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            git = ["git", "-C", self.root, "-c", "core.fsmonitor=false"]
            hits = set()
            try:
                out = subprocess.run(git + ["check-ignore", "-z", "--stdin"], input="\0".join(todo) + "\0",
                                     capture_output=True, encoding="utf-8", errors="replace", timeout=10,
                                     env=env, check=False)
                if out.returncode in (0, 1):
                    hits = set(out.stdout.split("\0")) & set(todo)
                if hits:
                    specs = sorted(hits) if len(hits) <= 50 else sorted({posixpath.dirname(r) or "." for r in hits})
                    tracked = subprocess.run(git + ["ls-files", "-z", "--"] + [":(literal)" + s for s in specs],
                                             capture_output=True, encoding="utf-8", errors="replace",
                                             timeout=10, env=env, check=False)
                    if tracked.returncode != 0:
                        hits = set()
                    for name in tracked.stdout.split("\0") if hits else ():
                        hits -= {r for r in hits if name == r or name.startswith(r + "/")}
            except (OSError, subprocess.SubprocessError):
                hits = set()
            for rel in todo:
                self._ignored[rel] = rel in hits
        return {r for r in rels if self._ignored[r]}

    def check_links(self):
        """No path may go through a link another command in the line creates: the guard
        judged it before the link existed."""
        if not self.links:
            return
        links = [(_canon(path), cid) for path, cid in self.links]
        for path, cid in self.uses:
            forms = {_canon(a) for a in _ancestors(path)}
            for link, lcid in links:
                if lcid != cid and link in forms:
                    block(f"'{path}' goes through a link this command line creates, which the guard "
                          "cannot judge before it exists; run the steps as separate commands.")


MAX_PATCH_BYTES = 4 * 1024 * 1024
# Lines of a unified, context or git diff that name a file the patch changes.
_PATCH_NAME = re.compile(r"^(?:(?:---|\+\+\+|\*\*\*) |Index: |(?:rename|copy) (?:from|to) )"
                         r"([^\t\n]+)", re.MULTILINE)
_PATCH_GIT = re.compile(r"^diff --git (\S+) (\S+)$", re.MULTILINE)


def patch_file_names(text):
    """Every file name a patch mentions (more than it changes is fine: each is checked)."""
    names = [m.group(1).strip() for m in _PATCH_NAME.finditer(text)]
    names += [n for m in _PATCH_GIT.finditer(text) for n in m.groups()]
    out = []
    for raw in names:
        name = raw[1:-1] if len(raw) >= 2 and raw[0] == raw[-1] == '"' else raw
        if name and name != "/dev/null":
            out.append(name)
    return list(dict.fromkeys(out))


def url_file_name(url):
    """The file name curl -O and wget give a download: the URL path's last part, or None
    when it has none the guard can rely on (no path, globs, `.`/`..`, backslashes)."""
    if not url:
        return None
    rest = url.split("://", 1)[1] if "://" in url else url
    path = re.split(r"[?#]", rest, maxsplit=1)[0].partition("/")[2]
    name = path.rsplit("/", 1)[-1]
    if name in ("", ".", "..") or re.search(r"[\\\[\]{}]", name):
        return None
    return name


def _certain(cmd):
    """True when the command surely runs in the top-level shell, in order."""
    return cmd.depth == 0 and cmd.lead and cmd.end in ("", ";", "\n", "&&")


# ---------------------------------------------------------------- git options


def git_spec(*entries):
    """An option table for read_git_options, from entries "<short>|<long>[=|=?]".

    `=` marks a required value, `=?` a value that must be attached (`-n5`, `--color=x`).
    The canonical name is the long name, else the short letter. Every long option also
    gets its `no-` form, as git's parse-options gives most of them.
    """
    shorts, longs = {}, {}
    for entry in entries:
        arg = "opt" if entry.endswith("=?") else "req" if entry.endswith("=") else ""
        short, _, long = entry.rstrip("=?").partition("|")
        canon = long or short
        if short:
            shorts[short] = (canon, arg)
        if long:
            longs[long] = (canon, arg)
    for long in [n for n in longs if not n.startswith("no-")]:
        longs.setdefault("no-" + long, ("no-" + long, ""))
    return shorts, longs


def read_git_options(spec, texts, numbers=False):
    """([(canonical name, value)], [positional]) as git's parse-options reads the words.

    Short options bundle (`-nO<x>`: a letter taking a value takes the rest of the word),
    long options take `=value` or, when required, the next word, and a long option may
    be any unambiguous prefix. `numbers` reads `-<digits>` (grep's `-3`). None when git
    would read an option the table does not know, or a prefix that is ambiguous.
    """
    shorts, longs = spec
    opts, positional = [], []
    i, only = 0, False
    while i < len(texts):
        text = texts[i]
        i += 1
        if only or not text.startswith("-") or text == "-":
            positional.append(text)
        elif text in ("--", "--end-of-options"):
            only = True
        elif text.startswith("--"):
            name, eq, value = text[2:].partition("=")
            if long_option(name, longs, "git") is None:
                return None
            entry = longs[name]
            canon, arg = entry
            if eq and not arg:
                return None
            if not eq and arg == "req" and i < len(texts):
                value = texts[i]
                i += 1
            opts.append((canon, value if eq or arg == "req" else None))
        else:
            j = 1
            while j < len(text):
                if numbers and text[j].isdigit():
                    digits = re.match(r"[0-9]+", text[j:]).group(0)
                    opts.append(("NUM", digits))
                    j += len(digits)
                    continue
                entry = shorts.get(text[j])
                if entry is None:
                    return None
                canon, arg = entry
                rest = text[j + 1:]
                if arg == "req" and not rest and i < len(texts):
                    rest = texts[i]
                    i += 1
                if arg:
                    opts.append((canon, rest or None))
                    break
                opts.append((canon, None))
                j += 1
    return opts, positional


def _names(opts, negated=True):
    """The option names used; with `negated`, `--no-x` counts as `x`."""
    return {name[3:] if negated and name.startswith("no-") else name for name, _ in opts}


GIT_GREP = git_spec(
    "|cached", "|no-index", "|index", "|untracked", "|exclude-standard", "|recurse-submodules",
    "v|invert-match", "i|ignore-case", "w|word-regexp", "a|text", "I|", "|textconv",
    "r|recursive", "|max-depth=", "E|extended-regexp", "G|basic-regexp", "F|fixed-strings",
    "P|perl-regexp", "n|line-number", "|column", "h|", "H|", "|full-name",
    "l|files-with-matches", "|name-only", "L|files-without-match", "z|null", "o|only-matching",
    "c|count", "|color=?", "|break", "|heading", "C|context=", "B|before-context=",
    "A|after-context=", "|threads=", "p|show-function", "W|function-context", "f|=", "e|=",
    "|and", "|or", "|not", "q|quiet", "|all-match", "O|open-files-in-pager=?", "|ext-grep",
    "m|max-count=",
)
GIT_BRANCH = git_spec(
    "v|verbose", "q|quiet", "t|track=?", "u|set-upstream-to=", "|unset-upstream", "|color=?",
    "r|remotes", "|contains=", "|no-contains=", "|abbrev=?", "a|all", "d|delete", "D|",
    "m|move", "M|", "|omit-empty", "c|copy", "C|", "l|list", "|show-current", "|create-reflog",
    "|edit-description", "|delete-merged=", "|dry-run", "f|force", "|merged=", "|no-merged=",
    "|forked=", "|column=?", "|sort=", "|points-at=", "i|ignore-case", "|recurse-submodules",
    "|format=", "h|",
)
GIT_BRANCH_WRITES = {"track", "set-upstream-to", "unset-upstream", "delete", "D", "move", "M",
                     "copy", "C", "create-reflog", "edit-description", "delete-merged", "force"}
GIT_TAG = git_spec(
    "l|list", "n|=?", "d|delete", "v|verify", "a|annotate", "m|message=", "F|file=", "|trailer=",
    "e|edit", "s|sign", "|cleanup=", "u|local-user=", "f|force", "|create-reflog", "|column=?",
    "|contains=", "|no-contains=", "|merged=", "|no-merged=", "|omit-empty", "|sort=",
    "|points-at=", "|format=", "|color=?", "i|ignore-case", "h|",
)
GIT_TAG_WRITES = {"delete", "annotate", "message", "file", "trailer", "edit", "sign", "cleanup",
                  "local-user", "force", "create-reflog"}
GIT_HASH_OBJECT = git_spec("t|=", "w|", "|stdin", "|stdin-paths", "|no-filters", "|filters",
                           "|literally", "|path=", "h|")
GIT_REMOTE = git_spec("v|verbose", "h|")
GIT_REFLOG_WRITES = {"expire", "delete", "drop", "write"}


def _branch_listing(texts):
    read = read_git_options(GIT_BRANCH, texts)
    if read is None or _names(read[0]) & GIT_BRANCH_WRITES:
        return False
    return not read[1] or "list" in _names(read[0], negated=False)


def _tag_listing(texts):
    read = read_git_options(GIT_TAG, texts)
    if read is None or _names(read[0]) & GIT_TAG_WRITES:
        return False
    names = _names(read[0], negated=False)
    return "verify" in names or not read[1] or "list" in names


def _remote_listing(texts):
    # Options before the subcommand belong to `git remote` itself (only -v).
    i = 0
    while i < len(texts) and texts[i].startswith("-"):
        if read_git_options(GIT_REMOTE, texts[i:i + 1]) is None:
            return False
        i += 1
    return (texts[i] if i < len(texts) else None) in (None, "show", "get-url")


def _reflog_listing(texts):
    # With an option first there is no subcommand: git runs `reflog show`.
    first = texts[0] if texts else None
    if not (first is None or first.startswith("-") or first in ("show", "exists", "list")):
        return False
    return not set(texts) & GIT_REFLOG_WRITES


def _grep_listing(texts):
    read = read_git_options(GIT_GREP, texts, numbers=True)
    return read is not None and "open-files-in-pager" not in _names(read[0], negated=False)


def _hash_object_listing(texts):
    read = read_git_options(GIT_HASH_OBJECT, texts)
    return read is not None and "w" not in _names(read[0], negated=False)


# Read-only subcommands allowed only in a listing form; each gets every argument as text.
# A subcommand word must come first: `git stash -m show` is `git stash push -m show`.
GIT_LISTING = {
    "branch": _branch_listing,
    "tag": _tag_listing,
    "remote": _remote_listing,
    "stash": lambda texts: texts[:1] in (["list"], ["show"]),
    "worktree": lambda texts: texts[:1] == ["list"],
    "reflog": _reflog_listing,
    "hash-object": _hash_object_listing,
    "grep": _grep_listing,
}


class InputCwd(str):
    """The hook input's cwd: relative paths resolve against it but never count as scratch."""


def check_bash(cmd, mode, payload, role_name="this role"):
    checker = Checker(mode, payload, role_name)
    checker.nested = []
    checker.run(cmd, InputCwd(_cwd(payload)))
    while checker.nested:
        checker.run(checker.nested.pop(), None, 1)
    checker.check_links()
    if re.search(r"\b(python3?|node|ruby|perl|bun|deno)\b", cmd) and SCRIPT_WRITE.search(cmd):
        block("script-based file writing (python/node one-liners or heredocs) bypasses ownership "
              "and design checks. Use the Edit/Write tool for file changes.")


# ---------------------------------------------------------------- dispatch


def decide(raw, payload):
    """None to allow, else (label, reason) for a call the role may not make."""
    if not isinstance(payload, dict):
        if _CLAIMS_ROLE.search(raw):
            raise Malformed("the hook input is not a JSON object")
        return None
    role = fwlib.role_for(payload)
    if role is None:
        return None
    tool = payload.get("tool_name")
    if not isinstance(tool, str) or not tool:
        raise Malformed("the hook input has no tool_name")
    mode = role["guard"].get(tool)
    if mode is None:
        return None  # a tool this role's guard does not cover
    label = f"{role['name']}, {tool} {mode}"
    inp = payload.get("tool_input")
    if not isinstance(inp, dict):
        raise Malformed("tool_input is not an object")
    try:
        if tool == "Bash" and mode in BASH_MODES:
            cmd = inp.get("command")
            if not isinstance(cmd, str):
                raise Malformed("the Bash input has no command")
            check_bash(cmd, mode, payload, role["name"])
        elif tool in EDIT_TOOLS and mode in EDIT_MODES:
            check_edit(tool, mode, inp, payload, role)
        else:
            raise Malformed(f"roles.json sets an unknown guard mode {mode!r} for {tool}")
    except Blocked as exc:
        return label, str(exc)
    return None


def claims_role(raw, payload):
    """True when the input names a firstwright agent, even if the role table cannot say which."""
    if isinstance(payload, dict):
        agent_type = payload.get("agent_type")
        if not isinstance(agent_type, str):
            return False
        if agent_type.startswith(fwlib.PLUGIN_PREFIX):
            return True
        # A role-mapped agent claims its role too. Without a readable role table the map
        # entry cannot be checked, so any listed name claims a role and fails closed.
        try:
            return fwlib.agent_role(agent_type) is not None
        except Exception:  # noqa: BLE001 - an unreadable role table must not crash the hook
            try:
                return agent_type in fwlib.mapped_agent_names()
            except Exception:  # noqa: BLE001 - nor may an unreadable role map
                return False
    return bool(_CLAIMS_ROLE.search(raw))


def warn_mode():
    try:
        return fwlib.option("guard") == "warn"
    except Exception:  # noqa: BLE001 - any failure reading options must enforce, never warn
        return False


def main():
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", "replace")
    except (OSError, ValueError, AttributeError):
        raw = ""
    try:
        payload = json.loads(raw)
    except ValueError:
        payload = None
    fwlib.heartbeat(payload)
    try:
        verdict = decide(raw, payload)
    except Exception as exc:  # noqa: BLE001 - any failure is judged by who is calling
        if not claims_role(raw, payload):
            return 0
        agent_type = payload.get("agent_type") if isinstance(payload, dict) else "firstwright agent"
        verdict = (
            f"{agent_type}, input error",
            f"the guard could not check this call ({exc}), so it fails closed for firstwright agents.",
        )
    if verdict is None:
        return 0
    label, reason = verdict
    if warn_mode():
        fwlib.emit_context(
            "PreToolUse",
            f"[firstwright guard: warn mode is on] This call was allowed, but enforce mode "
            f"would block it ({label}): {reason}",
        )
    else:
        fwlib.emit_decision("deny", f"[firstwright guard: {label}] BLOCKED: {reason} {_DONT_CIRCUMVENT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Neutral-event seatbelt guard for firstwright roles (pure, zero side effects).

Threat model: stops honest out-of-role mistakes (wrong edits, git mutations, deploys, outside-repo deletes). Not a security sandbox against adversarial repos; use /sandbox.
"""

from __future__ import annotations

import fnmatch
import os
import posixpath
import re
import shlex
import subprocess
from dataclasses import dataclass

import fwlib

TEST_DIR = re.compile(r"(^|/)(tests?|__tests__|specs?|e2e|cypress|playwright|__snapshots__|__mocks__|fixtures|testdata|test-utils|[A-Za-z0-9_]+Tests|[A-Za-z0-9_]+UITests)(/|$)")
TEST_FILE = re.compile(r"(\.(test|spec|e2e)\.[A-Za-z0-9]+$)|(^test_.*\.py$)|(_test\.(py|go|rb|exs?)$)|(Tests?\.(swift|kt|java|cs)$)|(^conftest\.py$)|(^(playwright|vitest|jest|cypress|karma)\.config\.[cm]?[jt]s$)|(^wdio\.[\w.-]*conf\.[cm]?[jt]s$)|(^(jest|vitest)\.setup\.[cm]?[jt]s$)|(^pytest\.ini$)|(\.log$)")
_ENV_ASSIGN, _CMD_SUB, _BACKTICKS = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$"), re.compile(r"\$\(([^()]+)\)"), re.compile(r"(?<!\\)`([^`]*)`")
# Codex's `setup.py remove` as one line: by path, as a module, or imported in `python3 -c` code. Not worktree_setup.py.
_SETUP_REMOVE = re.compile(r"(^|[\\/\n])setup\.py\n(.*\n)?remove(\n|$)|(^|\n)-m\n([^\n]*\.)?setup\n(.*\n)?remove(\n|$)|(^|\n)-c\n.*\b(import|from)\b[^\n;]*\bsetup\b.*remove", re.DOTALL)
# $'...' text, or quoted text and escaped characters (kept, as group 1), or a joined line end, or a comment.
_COMMENT_OR_JOIN = re.compile(r"""\$'(?:\\.|[^'\\])*'|('[^']*'|"(?:\\.|[^"\\])*"|\\[^\n])|\\\n|(?<![^\s;&|()<>`])#[^\n]*""", re.DOTALL)
_HEREDOC = re.compile(r"((?<!<)<<-?[ \t]*(['\"]?)([\w.-]+)\2[^\n]*\n)(?:.*?\n)??[ \t]*\3[ \t]*(?=\n|$)", re.DOTALL)
# Quoted heredoc text that `cat` or `python` takes: group 1 up to the text, then the text.
_SAVED_TEXT = re.compile(r"^((?:[^\n|()`]*[;&][ \t]*)?(?:\w+=[^\s|;&()`]*[ \t]+)*(?:uv run )?(?:[\w./-]*/)?(?:cat|python3?)\b[^\n|;&<()`]*<<-?[ \t]*(['\"])([\w.-]+)\2[^\n<()`]*\n)(.*?)(?=^[ \t]*\3[ \t]*$)", re.DOTALL | re.MULTILINE)
# What can run that text: a shell by name (not a folder that ends in "sh"), eval, chmod. And `source x`: group 1 is a name the guard can read.
_RUNS_TEXT, _SOURCED = re.compile(r"((?<![\w./~-])|bin/)(ba|z|da|k|mk|c|tc|a|ya|rba|fi|pw|s|r|mo)?sh(?![\w./-])|\b(eval|chmod)\b|\$\{?SHELL"), re.compile(r"""(?:^|[\s;&|(])(?:source|\\?\.)[ \t]+(?![ \t])(?:(?!["']?/dev/)["']?(?:[\w.~${}-]*/)*([\w.-]+)["']?(?=[\s;&|)]|$))?""")
KEYWORDS = {"if", "then", "elif", "else", "while", "until", "do", "!", "{"}  # a command follows
WRAPPERS = {"env", "time", "nice", "nohup", "command", "builtin", "exec", "sudo", "npx", "pnpx", "bunx", "full_run.py"}
_PUNCT, _OP_RE = set(";&|><()\n`"), re.compile(r"&>>|&&|\|\||&>|>>|>\||>&|<&|<>|[;&|><()\n`]")
SEPS, REDIRS = {";", "&", "&&", "||", "|", "\n", "(", ")", "`"}, {">", ">>", ">|", "&>", "&>>", "<>"}
GIT_DENY = {"commit", "push", "pull", "fetch", "merge", "rebase", "reset", "checkout", "switch", "restore", "clean", "cherry-pick", "revert", "init", "clone", "am", "apply", "bisect", "gc", "prune", "filter-branch", "update-ref", "symbolic-ref", "replace"}
DEPLOY_CLIS = {"vercel", "netlify", "fly", "flyctl", "railway", "render", "heroku", "wrangler", "firebase", "supabase", "terraform", "tofu", "pulumi", "serverless", "sls", "cdk", "sam", "helm", "kubectl", "kamal", "doctl"}
DEPLOY_READ = {"dev", "ls", "list", "logs", "whoami", "inspect", "status", "plan", "version", "help", "get", "describe", "show", "diff", "validate", "projects", "orgs", "-v", "--version", "-h", "--help"}
PUBLISH_TOOLS = {"npm", "pnpm", "yarn", "bun", "cargo", "poetry", "uv", "twine", "flit", "hatch", "gem", "pip", "pip3", "dotnet", "vsce", "ovsx"}
PUBLISH_VERBS = {"publish", "unpublish", "deprecate", "login", "logout", "adduser", "token", "owner", "access", "version", "dist-tag", "upload"}
GH_DENY = {
    ("pr", "create"), ("pr", "merge"), ("pr", "close"), ("pr", "reopen"), ("pr", "edit"), ("pr", "review"), ("pr", "ready"),
    ("release", "create"), ("release", "delete"), ("release", "edit"), ("release", "upload"), ("repo", "create"), ("repo", "delete"), ("repo", "archive"), ("repo", "rename"), ("repo", "edit"),
    ("issue", "delete"), ("issue", "close"), ("auth", "login"), ("auth", "logout"), ("auth", "token"), ("workflow", "run"), ("secret", "set"), ("secret", "delete"), ("variable", "set"), ("variable", "delete"),
}
WRITE_CMDS = {"rm", "rmdir", "mv", "cp", "tee", "touch", "mkdir", "ln", "chmod", "chown", "truncate", "dd", "install", "patch"}
LINTERS, FORMATTERS = {"eslint", "biome", "ruff", "prettier", "stylelint", "oxlint", "standard", "rubocop", "golangci-lint"}, {"black", "isort", "rustfmt", "prettier"}


@dataclass(frozen=True)
class NormalizedEvent:
    tool_kind: str
    role: str
    is_subagent: bool
    command: str = ""
    paths: tuple[str, ...] = ()
    cwd: str = ""
    host: str = "claude"
    session_id: str = ""
    workspace: str = ""


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str = ""


def Allow() -> Decision: return Decision(True, "")
def Deny(reason: str) -> Decision: return Decision(False, reason)


def _expand(raw, cwd, env):
    home = env.get("HOME") or os.path.expanduser("~")
    p = (home + raw[1:]) if (raw == "~" or raw.startswith("~/")) else (os.path.expanduser(raw) if raw.startswith("~") else raw)
    p = p.replace("${HOME}", home).replace("$HOME", home)
    return p if os.path.isabs(p) else os.path.join(cwd, p)


def _under(path, root):
    p, r = os.path.normpath(path).replace("\\", "/").lower(), os.path.normpath(root).replace("\\", "/").lower().rstrip("/")
    return p == r or p.startswith(r + "/")


def _own_ws(path, ws):
    """The agent worktree that holds path, because it is a project of its own; else ws."""
    for top in (".firstwright", ".claude"):
        trees = os.path.normpath(os.path.join(ws, top, "worktrees"))
        rest = os.path.normpath(path)[len(trees):].replace("\\", "/").strip("/") if _under(path, trees) else ""
        if rest:
            folders = [os.path.join(trees, *rest.split("/")[:n]) for n in range(1, rest.count("/") + 2)]
            return _own_ws(path, next((f for f in folders if os.path.lexists(os.path.join(f, ".git"))), folders[0]))  # its name can hold a slash
    return ws


def _protected(raw, cwd, ws, env, allow_ws=False):
    full, home = _expand(raw, cwd, env), env.get("HOME") or os.path.expanduser("~")
    xdg = env.get("XDG_CONFIG_HOME") or os.path.join(home, ".config")
    roots = [
        os.path.join(xdg, "firstwright"), env.get("CLAUDE_CONFIG_DIR") or os.path.join(home, ".claude"),
        os.path.join(home, ".claude.json"), os.path.join(home, ".gemini", "config"),
        env.get("CLAUDE_PLUGIN_ROOT") or str(fwlib.plugin_root()), os.path.join(ws, ".mcp.json"),
        os.path.join(ws, ".agents", "plugins", "firstwright"),
        # Antigravity reads all four folders, and runs what is in them.
        *(os.path.join(ws, top, name) for top in (".agents", ".agent", "_agents", "_agent") for name in ("hooks.json", "agents", "mcp_config.json", "plugins.json")),
    ] + [
        # The project's Codex folder and the user's, which holds the installed plugin and its guard.
        os.path.join(folder, name)
        for folder in (os.path.join(ws, ".codex"), env.get("CODEX_HOME") or os.path.join(home, ".codex"))
        for name in ("hooks.json", "config.toml", "agents", "plugins")
    ] + [_expand(env[k], cwd, env) for k in ("CLAUDE_PLUGIN_DATA", "FIRSTWRIGHT_AGY_USER_DIR") if env.get(k)]
    exp_roots = [p for r in roots for p in (os.path.abspath(r), os.path.realpath(r))]
    ws_cands = {os.path.normpath(p).replace("\\", "/").lower() for p in (os.path.abspath(ws), os.path.realpath(ws))}
    for cand in (os.path.abspath(full), os.path.realpath(full)):
        is_ws = os.path.normpath(cand).replace("\\", "/").lower() in ws_cands
        if any(_under(cand, r) or (not (allow_ws and is_ws) and _under(r, cand)) for r in exp_roots):
            return True
        if (own := _own_ws(cand, ws)) != ws:
            if _protected(cand, cwd, own, env, allow_ws and _under(cwd, own)):
                return True
        elif _under(cand, os.path.join(ws, ".claude")) or (_under(cand, os.path.join(ws, ".firstwright")) and not _under(cand, os.path.join(ws, ".firstwright", "tickets"))):
            return True
    return False


def _check_write_path(raw, mode, role, spec, cwd, ws, event, env):
    why = _refuse_write(raw, mode, role, spec, cwd, ws, event, env)
    unknown = why and event.tool_kind == "shell" and "$" in raw.replace("${HOME}", "").replace("$HOME", "")
    return f"{why} (the guard cannot read shell variables: write out the full path)" if unknown else why


def _refuse_write(raw, mode, role, spec, cwd, ws, event, env):
    if raw == "/dev/null":
        return None
    if _protected(raw, cwd, ws, env):
        return f"Protected config path cannot be modified: {raw}"
    full, home = _expand(raw, cwd, env), env.get("HOME") or os.path.expanduser("~")
    if not raw.startswith(("~", "$HOME", "${HOME}")) and not _under(full, ws) and not _under(full, home) and fwlib.is_loose_scratch(full, {"session_id": event.session_id}):
        return None
    if mode == "readonly":
        return f"{role} is read-only and cannot write outside temp/scratch: {raw}"
    real_ws = os.path.realpath(ws)
    own = _own_ws(os.path.realpath(full), real_ws)  # every rule below is about the project that holds the file
    rel = os.path.relpath(os.path.realpath(full), own).replace("\\", "/")
    if any(not (_under(c, ws) or _under(c, real_ws)) for c in (os.path.abspath(full), os.path.realpath(full))) or rel.lower() == ".git" or rel.lower().startswith(("..", ".git/")):
        return f"Cannot write outside the project workspace or inside .git: {raw}"
    if mode == "designdocs":
        folders = [f.strip("/") for f in spec.get("folders", []) if f]
        ok = any(rel == f or rel.startswith(f + "/") for f in folders) or any(fnmatch.fnmatch(posixpath.basename(rel), pat) for pat in spec.get("files", []))
        return None if ok else f"{role} may only edit design docs, not: {raw}"
    if mode in ("testfiles", "exec"):
        if TEST_DIR.search(rel) or TEST_FILE.search(posixpath.basename(rel)):
            return None
        try:
            if os.path.exists(os.path.join(own, ".git")) and subprocess.run(["git", "-C", own, "check-ignore", "-q", "--", rel], capture_output=True, timeout=3, check=False).returncode == 0:
                return None
        except (OSError, subprocess.TimeoutExpired):
            pass
        return f"{role} may only write test files, logs, or ignored output, not: {raw}"
    return None


def _sh_c(argv):
    if argv and os.path.basename(argv[0]) in ("sh", "bash", "zsh", "dash"):
        return [argv[k + 1] for k, tok in enumerate(argv[1:], 1) if (tok == "-c" or (tok.startswith("-") and not tok.startswith("--") and "c" in tok[1:])) and k + 1 < len(argv)]
    return []


def _split_shell(cmd, depth=0):
    if depth > 4:
        return
    rest = _SAVED_TEXT.sub(r"\1", cmd)
    names = [r"[\w.-]*\.\w*sh", *(re.escape(m[1]) if m[1] else "" for m in _SOURCED.finditer(rest))]  # saved as *.sh, or sourced
    if not (_RUNS_TEXT.search(rest) or "" in names or re.search(rf"(>|\btee\b)[^\n;&|>]*(?<![\w.-])({'|'.join(names)})(?![\w./-])", rest)):
        cmd = _SAVED_TEXT.sub(lambda m: m[1] + m[4].replace(">", " "), cmd)  # an arrow in saved text writes no file
    yield from _read_shell(cmd, "#", depth)
    # shlex drops the line break after a comment, does not join continued lines, and takes quotes in $'...' and heredoc text for real ones. So read
    # the command as a shell does too, with and without its heredoc text, which can itself be a script. Every reading counts, so a new one only adds denials.
    if any(mark in cmd for mark in ("#", "\\\n", "<<", "$'", "`")):
        rest = _HEREDOC.sub(r"\1", _HEREDOC.sub(r"\1", cmd))  # twice, for two heredocs that start on one line
        live = _HEREDOC.sub(lambda m: m[1] if m[2] else m[0], cmd)  # a shell runs "`x`" like "$(x)", but not in the text of a quoted heredoc
        live = _COMMENT_OR_JOIN.sub(lambda m: _BACKTICKS.sub(r"$(\1)", m[0]) if m[0][0] == '"' else m[0], live)
        for text in dict.fromkeys((cmd, rest, live)):
            yield from _read_shell(_COMMENT_OR_JOIN.sub(_as_read, text), "", depth)


def _as_read(match):
    """What a shell reads for a _COMMENT_OR_JOIN match; $'...' becomes a plain quoted word."""
    return match[1] or ("'" + re.sub(r"\\.", "_", match[0][2:-1], flags=re.DOTALL) + "'" if match[0][0] == "$" else "")


def _read_shell(cmd, commenters, depth):
    try:
        lx = shlex.shlex(cmd, posix=True, punctuation_chars=";&|><()\n`")
        lx.whitespace, lx.whitespace_split, lx.commenters = " \t\r", True, commenters
        raw_tokens = list(lx)
    except ValueError:
        raw_tokens = cmd.split()
    tokens = [op for t in raw_tokens for op in (_OP_RE.findall(t) if t and set(t) <= _PUNCT else (t,))]
    argv, redirs, subs, i = [], [], [], 0
    while i < len(tokens):
        t = tokens[i]
        if t in SEPS:
            if argv or redirs:
                subs.extend(_sh_c(_unwrap(argv)))
                yield argv, redirs
            argv, redirs, i = [], [], i + 1
        elif t in ("<&", ">&") or t in REDIRS:
            argv, target = argv[:-1] if argv and argv[-1] in ("0", "1", "2") else argv, tokens[i + 1 : i + 2]
            if t in REDIRS or (t == ">&" and target and target[0] != "-" and not target[0].isdigit()):
                redirs.extend(target)
            i += 1 + len(target)
        else:
            subs.extend(_CMD_SUB.findall(t))
            argv.append(t)
            i += 1
    if argv or redirs:
        subs.extend(_sh_c(_unwrap(argv)))
        yield argv, redirs
    for inner in subs:
        yield from _split_shell(inner, depth + 1)


def _unwrap(argv):
    i = 0
    while i < len(argv):
        if argv[i] in KEYWORDS or _ENV_ASSIGN.match(argv[i]):
            i += 1
        elif (base := os.path.basename(argv[i])) in WRAPPERS or base == "timeout":
            i += 1
            while i < len(argv) and (argv[i].startswith("-") or (base != "timeout" and _ENV_ASSIGN.match(argv[i]))):
                i += 2 if base == "env" and argv[i] in ("-u", "-C", "-S") and i + 1 < len(argv) else 1
            i += 1 if base == "timeout" else 0
        elif i + 1 < len(argv) and ((base in {"uv", "poetry", "pipenv", "bundle"} and argv[i + 1] in ("run", "exec")) or (base.startswith("python") and os.path.basename(argv[i + 1]) == "full_run.py")):
            i += 2
            while i < len(argv) and argv[i].startswith("-"):
                i += 1
        else:
            break
    return argv[i:]


def _check_git(args, mode, cwd, ws, env):
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"} and i + 1 < len(args) else 1
    if i >= len(args):
        return None
    sub, rest = args[i], args[i + 1 :]
    if sub in GIT_DENY:
        return f"Git mutation `git {sub}` is blocked for subagents; the orchestrator owns git."
    if sub in ("add", "rm", "mv"):
        if mode != "dev":
            return f"`git {sub}` is blocked in {mode} mode."
        return next((f"Protected config path cannot be modified by `git {sub}`: {a}" for a in rest if not a.startswith("-") and _protected(a, cwd, ws, env, allow_ws=(sub == "add"))), None)
    pos, rset = [a for a in rest if not a.startswith("-")], set(rest)
    if sub == "branch" and (any(a in {"-d", "-D", "-m", "-M", "-c", "-C", "-u", "-f", "--delete", "--move", "--copy", "--force", "--set-upstream-to", "--unset-upstream"} or a.startswith("--set-upstream-to=") for a in rest) or (pos and not ({"--list", "-l", "--contains", "--no-contains", "--merged", "--no-merged", "--points-at"} & rset))):
        return "Creating, renaming, or deleting git branches is blocked for subagents."
    if sub == "tag" and (({"-d", "--delete", "-a", "-s", "-u", "-f", "-m", "-F"} & rset) or (pos and not ({"-l", "--list", "-v", "--verify"} & rset))):
        return "Creating or deleting git tags is blocked for subagents."
    if sub == "stash" and (not rest or rest[0] not in ("list", "show")):
        return "Mutating git stash is blocked for subagents."
    if sub == "remote" and rest and rest[0] not in ("-v", "--verbose", "show", "get-url"):
        return "Changing git remotes is blocked for subagents."
    if sub == "config" and (({"--unset", "--unset-all", "--add", "--replace-all", "--edit", "-e"} & rset) or not ({"--get", "--get-all", "--get-regexp", "--list", "-l", "--show-origin", "--show-scope"} & rset)):
        return "Writing git config is blocked for subagents."
    if sub == "worktree" and (not rest or rest[0] != "list"):
        return "Modifying git worktrees is blocked for subagents."
    if sub == "submodule" and rest and rest[0] not in ("status", "summary"):
        return "Modifying git submodules is blocked for subagents."
    return None


def _is_install(base, args, mode):
    verb, frozen = next((a for a in args if not a.startswith("-")), ""), bool({"--frozen-lockfile", "--immutable", "--frozen", "--locked"} & set(args))
    if base == "npm" and verb == "ci":
        return mode == "readonly"
    if base in ("npm", "pnpm", "bun") and verb in {"install", "i", "add", "remove", "rm", "uninstall", "update", "up", "upgrade", "link"}:
        return not (mode == "exec" and verb in ("install", "i") and base in ("pnpm", "bun") and frozen)
    if base == "yarn" and verb in {"", "install", "add", "remove", "upgrade", "up"}:
        return not (mode == "exec" and verb in ("", "install") and frozen)
    if base == "uv" and (verb in ("add", "remove", "sync") or (verb == "pip" and bool({"install", "uninstall", "sync"} & set(args[1:])))):
        return not (mode == "exec" and verb == "sync" and frozen)
    return (base in ("pip", "pip3") and verb in ("install", "uninstall")) or (
        base in ("poetry", "cargo", "go", "brew", "apt", "apt-get", "gem", "composer")
        and verb in {"install", "add", "remove", "uninstall", "upgrade", "update", "get", "require"}
    )


def _write_targets(base, args):
    pos = [a for a in args if not a.startswith("-") and a != "--"]
    if base in ("cp", "mv", "ln"):
        td = next((args[i + 1] for i, a in enumerate(args) if a in ("-t", "--target-directory") and i + 1 < len(args)), None)
        return (([td] + pos) if base == "mv" else [td]) if td else (pos if base == "mv" else (pos[-1:] if len(pos) >= 2 else pos))
    return pos[1:] if base in ("chmod", "chown") else ([a[3:] for a in args if a.startswith("of=")] if base == "dd" else pos)


def _check_cmd(argv, redirs, mode, role, cwd, ws, event, env):
    if msg := next((m for r in redirs if (m := _check_write_path(r, mode, role, {}, cwd, ws, event, env))), None):
        return msg
    if not (argv := _unwrap(argv)):
        return None
    base, args, ran = (b := os.path.basename(argv[0])), argv[1:], os.path.basename(next((a for a in argv[1:] if not a.startswith("-")), "") if b.startswith("python") else b).removesuffix(".py")
    # It takes guard hooks away. Reading the script is fine; the names can also be inside `python3 -c` code.
    if base not in ("grep", "rg", "sed") and all(any(word in a for a in argv) for word in ("remove_old_install", "--remove")):
        return "`remove_old_install.py --remove` is blocked for subagents; the main session runs it."
    if (ran == "fleet" != base and {"use", "set", "create", "init"} & {*args}) or (base not in ("grep", "rg", "sed") and all(word in " ".join(argv).lower() for word in ("settings", "safety.guard"))):
        return "Changing the guard setting or the fleet is blocked for subagents; the main session does it."
    if (base.startswith("python") or base == "setup.py") and _SETUP_REMOVE.search("\n".join(argv)):
        return "`setup.py remove` is blocked for subagents; the main session runs it."
    if base == "git":
        return _check_git(args, mode, cwd, ws, env)
    if base in DEPLOY_CLIS and next((a for a in args if not a.startswith("-")), args[0] if args else "") not in DEPLOY_READ:
        return f"Deploy/infra mutation `{base}` is blocked for subagents."
    if base in PUBLISH_TOOLS and any(a in PUBLISH_VERBS for a in args[:2]):
        return f"Package publish/account command `{base}` is blocked for subagents."
    if base in ("docker", "podman") and args[:1] and args[0] in {"push", "login", "logout", "deploy", "stack"}:
        return f"Container publish/deploy `{base} {args[0]}` is blocked for subagents."
    if base == "gh":
        pair = tuple(a for a in args if not a.startswith("-"))[:2]
        if pair in GH_DENY or (pair[:1] == ("api",) and bool({"-f", "-F", "--field", "--raw-field", "--input", "POST", "PUT", "PATCH", "DELETE"} & set(args))):
            return f"GitHub admin action `gh {' '.join(pair)}` is blocked for subagents."
    if ran == "run_helper" or (base in ("claude", "codex", "agy") and not ((len(args) >= 2 and args[0] == "plugin" and args[1] in ("validate", "test", "list")) or (len(args) == 1 and args[0] in ("--version", "-v", "-V", "--help", "-h")))):
        return "Only the main session starts agents. Subagents may use `claude`, `codex` or `agy` with `plugin validate|test|list`, `--version` or `--help`."
    if base in ("rm", "rmdir"):
        home = os.path.realpath(env.get("HOME") or os.path.expanduser("~"))
        bad = next((a for a in args if not a.startswith("-") and (
            a in ("/", "~", "$HOME", "${HOME}", ".", "..") or a.startswith("../") or a.rstrip("/").lower() == ".git"
            or os.path.realpath(_expand(a, cwd, env)) in (os.path.realpath("/"), home, os.path.realpath(ws))
        )), None)
        if bad:
            return f"Dangerous delete blocked: {base} {bad}"
    if mode in ("exec", "readonly") and _is_install(base, args, mode):
        return f"Package install `{base}` is blocked in {mode} mode."
    if base in ("sed", "perl") and any((a.startswith("-") and not a.startswith("--") and "i" in a[1:]) or a == "--in-place" or a.startswith("--in-place=") for a in args):
        skip = {i + 1 for i, a in enumerate(args) if a in ("-e", "-f", "-E", "--expression", "--file") or (a.startswith("-") and not a.startswith("--") and a.endswith("i") and i + 1 < len(args) and args[i + 1] == "")}
        files = [a for i, a in enumerate(args) if i not in skip and not a.startswith("-")]
        has_expr = any(a.startswith(("-e", "-f", "-E", "--expression", "--file")) for a in args)
        if msg := next((m for t in (files if has_expr else files[1:]) if (m := _check_write_path(t, mode, role, {}, cwd, ws, event, env))), None):
            return msg
    if base in WRITE_CMDS:
        if base == "patch" and mode != "dev":
            return f"`patch` is blocked in {mode} mode."
        if msg := next((m for t in _write_targets(base, args) if (m := _check_write_path(t, mode, role, {}, cwd, ws, event, env))), None):
            return msg
    if mode == "readonly":
        if (base in LINTERS and bool({"--fix", "--fix-unsafe", "--write", "-w"} & set(args))) or (base in ("gofmt", "goimports") and "-w" in args):
            return f"Auto-fixing `{base}` is blocked in readonly mode."
        if (base in FORMATTERS or (base in ("ruff", "biome") and args[:1] == ["format"]) or (base == "cargo" and args[:1] == ["fmt"])) and not ({"--check", "--diff", "--list-different", "-l", "--help", "-h", "--version", "-V"} & set(args)):
            return f"Formatting `{base}` without `--check` is blocked in readonly mode."
    return None


def decide(event: NormalizedEvent, *, roles=None, env=None) -> Decision:
    """Pure seatbelt decision for a normalized tool event."""
    if not event.is_subagent or not (spec := (roles if roles is not None else fwlib.load_roles()["roles"]).get(event.role)):
        return Allow()
    env = env if env is not None else os.environ
    cwd = event.cwd if event.cwd and os.path.isabs(event.cwd) else os.getcwd()
    ws_anchor = event.workspace if event.workspace and os.path.isabs(event.workspace) else cwd
    ws, g = fwlib.git_root(os.path.join(ws_anchor, "_")) or os.path.realpath(ws_anchor), spec.get("guard") or {}
    if event.tool_kind in ("edit", "write"):
        mode = g.get(event.tool_kind) or g.get("Edit" if event.tool_kind == "edit" else "Write", "deny")
        if mode == "deny":
            return Deny(f"{event.role} cannot edit files.")
        if not event.paths:
            return Deny(f"{event.role} cannot {event.tool_kind} file with no parseable target path.")
        return next((Deny(m) for p in event.paths if (m := _check_write_path(p, mode, event.role, spec.get("design_docs") or {}, cwd, ws, event, env))), Allow())
    if event.tool_kind == "shell":
        mode = g.get("shell") or g.get("Bash", "readonly")
        return next((Deny(m) for argv, redirs in _split_shell(event.command) if (m := _check_cmd(argv, redirs, mode, event.role, cwd, ws, event, env))), Allow())
    return Allow()

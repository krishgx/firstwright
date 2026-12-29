"""Which shell commands night_hook.py refuses, on top of a developer's limits in guard_core.py.

Each check gets one command as a list of words and returns why it may not run, or "".
Where it cannot tell what a word means, it refuses rather than allows.
"""

from __future__ import annotations

import os
import re
from typing import Callable, NamedTuple
from urllib.parse import urlsplit

import guard_core
import night_data

ASIDE = "go on without it, or set the ticket aside"

REMOTE = {
    "ssh", "scp", "sftp", "osascript", "mail", "sendmail", "aws", "gcloud", "az", "stripe",
    "turso", "pscale", "neonctl", "nc", "ncat", "telnet", "ftp", "lftp", "rclone", "glab", "hub", "http", "https", "xh", "open", "gsutil",
}
DATABASES = {
    "psql", "pgcli", "pg_dump", "pg_dumpall", "pg_restore", "createdb", "dropdb", "createuser", "dropuser", "mysql", "mycli", "mysqladmin", "mysqldump", "mysqlimport",
    "mariadb", "mariadb-dump", "mongosh", "mongo", "mongodump", "mongorestore", "mongoimport", "redis-cli", "valkey-cli", "sqlcmd", "cqlsh", "clickhouse-client",
}
# Options of database programs whose value is no address: SQL, names, passwords and files.
NOT_A_PLACE = {"-c", "-e", "-Q", "-q", "--command", "--eval", "--execute", "--query", "-U", "--username", "--user", "-p", "--port", "-P", "-a", "--pass", "--password", "-f", "--file"}
MIGRATES = re.compile(r"\bdb\b|migrat|\bseed|prisma|drizzle|alembic")
SETS = {"export", "declare", "cross-env", "docker", "docker-compose", "podman"}
LOCAL_VERBS = {"emulators:", "build", "start", "stop", "types", "gen", "synth", "test", "init"}
# Programs that send work out: always, or with a word such as `deploy` or `publish`.
ALWAYS_SENDS = {"ansible-playbook", "semantic-release", "release-it", "gh-pages", "np", "goreleaser", "surge", "zappa", "dpl"}
CAN_SEND = {"cap", "lerna", "changeset", "twine", "eas", "mvn", "mvnw", "gradle", "gradlew", "sst", "amplify", "fastlane", "eb", "copilot", "chalice", "nx", "turbo", "rake"}
RUNS_FILES = {"sh", "bash", "zsh", "node", "python", "ruby", "tsx", "ts-node", "deno", "source", "."}
COMPUTER = {  # they change how the computer runs, or end programs by name
    "shutdown", "reboot", "halt", "poweroff", "launchctl", "crontab", "systemctl", "defaults", "diskutil", "networksetup", "scutil", "pmset", "softwareupdate",
    "killall", "pkill", "dscl", "csrutil", "spctl", "tccutil", "security", "passwd", "visudo",
}
LOOKS = {"-l", "list", "print", "status", "read", "-g", "info"}
OTHER_HOST = re.compile(r"[^/\\:]{2,}:|rsync://")
GH_READ = {"list", "view", "status", "diff", "checks", "watch"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
SYSTEM = {"brew", "port", "apt", "apt-get", "dnf", "yum", "pacman", "zypper", "apk", "snap", "choco", "winget", "scoop"}
# For each web tool: short options with a value, options that send data, the ones that name a method, other long ones with a value,
# and the ones that name the file and the folder of a download.
WEB = {
    "curl": (
        "AbcCdDeEFhHKmoPQrtTuUwxXyYz", ("-d", "-F", "-T", "--data", "--json", "--form", "--upload-file"), ("-X", "--request"),
        {"--header", "--max-time", "--connect-timeout", "--retry", "--retry-delay", "--user", "--user-agent", "--cookie", "--cookie-jar", "--write-out"},
        ("-o", "--output"), ("--output-dir",),
    ),
    "wget": (
        "aABDeIlOoPQRtTUwX", ("--post-data", "--post-file", "--body-data", "--body-file"), ("--method",), {"--header", "--timeout", "--tries"},
        ("-O", "--output-document"), ("-P", "--directory-prefix"),
    ),
}
# Options of package managers whose value is not a package. One that is missing here only refuses too much.
VALUED = {
    "--prefix", "-C", "--dir", "--cwd", "--directory", "--project", "--filter", "-F", "--workspace", "--group", "-G", "--extra", "--features", "--requirement", "--registry", "--index-url", "--python",
}
MORE_VALUED = {  # for others these mean something else: `-r` has no value for pnpm, and `--with` names a package for uv
    "pip": {"-r"}, "uv": {"-r", "--only-group", "--no-group", "--no-extra"}, "poetry": {"--with", "--without", "--only", "-E", "--extras"},
}
MORE_INSTALLS ={"bundle": {"add", "update"}, "conda": {"install", "update", "upgrade"}, "mamba": {"install", "update", "upgrade"}}  # guard_core does not know them
SCRIPTS = {"npm", "pnpm", "yarn", "bun"}
RUNS = {"run", "run-script", "test", "start", "exec", "x", "dlx"}  # what follows these is not the package manager's own
SENDS = re.compile(r"(.*[:_])?(deploy|publish|release|ship)([:_-].*)?")
SENDING_FILE = re.compile(r"(.*[_-])?(deploy|publish|release|ship)([_-](all|app|api|web|site|prod|production|live|staging|beta))?")
ONLY_CHECKS = re.compile(r"(test|lint|check|e2e|build)[:_-]")  # `npm run test:release` sends nothing

# What fetches a package and runs it. The first group also runs a program that is already installed.
LOCAL_FIRST = {"npx", "bunx", "pnpx", "npm exec", "npm x", "bun x"}
FETCH = LOCAL_FIRST | {"pnpm dlx", "yarn dlx", "uvx", "uv tool run", "pipx run", "go run"}
FETCH_ALL = {"uv tool install", "pipx install"}
CREATE = {"npm create", "npm init", "pnpm create", "yarn create", "bun create"}
SOURCE = {"-p", "--package", "--from", "--spec"}  # they name the package when the program is called something else
FETCH_VALUED = VALUED | SOURCE | {"--with", "-w", "-c", "--call"}


class Night(NamedTuple):
    packages: list
    cwd: str
    tree: str
    write: Callable  # why a file may not be written, or ""
    checks: tuple = ()  # the check commands of the run


def options(args, short, long):
    """([(option, its value or "")], the other arguments), with `-sXPOST` read as `-s -X POST`."""
    found, rest, args = [], [], list(args)
    while args:
        arg = args.pop(0)
        if arg.startswith("--"):
            name, has, value = arg.partition("=")
            found.append((name, value if has else args.pop(0) if args and name.startswith(tuple(long)) else ""))
        elif arg.startswith("-") and len(arg) > 1:
            for at, letter in enumerate(arg[1:], 2):
                if letter in short:
                    found.append(("-" + letter, arg[at:] or (args.pop(0) if args else "")))
                    break
                found.append(("-" + letter, ""))
        else:
            rest.append(arg)
    return found, rest


def leading(args, valued):
    """([(option, its value or "")] before the first word, the arguments from that word on)."""
    found, args = [], list(args)
    while args and args[0].startswith("-") and args[0] != "--":
        name, has, value = args.pop(0).partition("=")
        found.append((name, value if has else args.pop(0) if args and name in valued else ""))
    return found, args[1:] if args[:1] == ["--"] else args


def readings(args):
    """The arguments from each word on that can be the verb: a word after an option can also be the value of that option."""
    for at, arg in enumerate(args):
        if arg == "--":
            return
        if not arg.startswith("-"):
            yield args[at:]
            before = args[at - 1] if at else ""
            if not before.startswith("-") or "=" in before or (arg in RUNS and before not in {*VALUED, "-w"}):
                return


def is_local(url):
    host = urlsplit(url if "://" in url else f"//{url}").hostname or ""
    return host in ("localhost", "127.0.0.1", "0.0.0.0", "::1") or host.endswith(".localhost")


def is_inside(folder, tree):
    return bool(folder) and guard_core._under(os.path.realpath(folder), os.path.realpath(tree))


def check_web(base, args, night):
    short, sending, method, valued, file, folder = WEB[base]
    found, urls = options(args, short, {*valued, *sending, *method, *file, *folder, "--url"})
    urls += [value for name, value in found if name == "--url"]
    # `--data` also stands for `--data-raw` and the like.
    sends = any(name.startswith(sending) or (name in method and value.upper() not in SAFE_METHODS) for name, value in found)
    if sends and not (urls and all(map(is_local, urls))):
        return f"`{base}` may not send data to another computer at night. Read with a plain GET or `WebFetch`, write out a local address, or {ASIDE}"
    targets = [go([value] if name in file else [value, "download"], night) for name, value in found if name in file + folder and value != "-"]
    return next(filter(None, map(night.write, targets)), "")


def check_gh(args):
    found, words = options(args, "RXfFHqt", {"--repo", "--method", "--field", "--raw-field", "--input", "--header"})
    if words[:1] == ["api"]:
        reads = not any(name in ("-f", "-F", "--field", "--raw-field", "--input") or (name in ("-X", "--method") and value.upper() not in SAFE_METHODS) for name, value in found)
    else:
        reads = words[:1] in ([], ["status"], ["search"], ["help"], ["version"]) or not GH_READ.isdisjoint(words[1:2])
    return "" if reads else f"`gh {' '.join(words[:2])}` can change something that others see, and at night `gh` only reads. Note it for the morning, or {ASIDE}"


def go(folders, night):
    """The last of these folders, each seen from the one before."""
    place = night.cwd
    for folder in folders:
        place = guard_core._expand(os.path.expandvars(folder), place, os.environ)
    return str(place)


def cd_folders(base, args):
    """Where `cd` or `pushd` goes; nothing for `cd -`, which only goes back."""
    folders = [arg for arg in args if arg == "-" or not arg.startswith("-")][:1] or (["~"] if base == "cd" else [])
    return [] if folders == ["-"] else folders


def check_folder(folders, night):
    """Whether the shell or git may go there."""
    place = go(folders, night)
    if not folders or is_inside(place, night.tree) or not night.write(os.path.join(place, "file")):
        return ""
    return f"{place} is outside the night worktree, where all work happens at night. Stay in {night.tree}, and read other files by their full path"


def sends_out(what):
    return f"`{what}` sends work to others, and nothing is pushed, deployed or published at night. Leave it for the morning, or {ASIDE}"


def check_git(args, night):
    found, words = leading(args, {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"})
    if words[:1] == ["send-email"] or (words[:1] in (["subtree"], ["lfs"]) and "push" in words):
        return sends_out(f"git {words[0]}")
    return check_folder([value for name, value in found if name == "-C"], night)


def check_database(base, args):
    """A `$NAME` may pass: the start of the night checked where each setting leads, and `check_settings` sees new ones."""
    places = []
    for before, word in zip(["", *args], args):
        if before in NOT_A_PLACE or (before == "-u" and not base.endswith("-cli")):
            continue
        if night_data.DATA.match(word):
            places += night_data.hosts(word)
        elif before in ("-h", "--host", "--hostname") or (base == "sqlcmd" and before == "-S"):
            places.append(word)
        elif word.startswith("--host="):
            places.append(word.partition("=")[2])
        elif re.match(r"-h[\w.]", word) and base != "sqlcmd":
            places.append(word[2:])
        elif re.match(r"\s*\w+\s*=", word):  # psql "host=db dbname=x"
            places += re.findall(r"\bhost(?:addr)?\s*=\s*([^\s']+)", word)
            if re.search(r"\bservice\s*=", word):
                places.append("a named service")
    if other := next((place for place in places if "$" not in place and (" " in place or not night_data.is_here(place))), ""):
        return f"`{base}` would use the database at {other}, and at night only one on this computer may be used. Use a local one, or {ASIDE}"
    return ""


def check_settings(argv, args):
    """Settings in front of a command, or for `export` and `docker run -e`, that lead to data elsewhere. Elsewhere, as for `grep`, they are only text."""
    for word in argv if args and program(args[0]) in SETS else argv[: len(argv) - len(args)]:
        name, equals, value = word.partition("=")
        if not equals or not re.fullmatch(r"[A-Za-z_]\w*", name):
            continue
        if name == "PGSERVICE" or (name == "DOCKER_HOST" and not value.startswith("unix:") and not is_local(value)):
            return f"{name} leads to another computer, and all work at night happens on this one. Do it without, or {ASIDE}"
        if place := night_data.leads_to(name, value):
            return f"{name} would lead to {place}, and at night only data on this computer may be used. Use a local one, or {ASIDE}"
        if name.endswith("_ENV") and value == "production" and "generate" not in args and any(MIGRATES.search(arg) for arg in args):
            return f"{name}=production can reach live data. Use the test or development one, or {ASIDE}"
    return ""


def check_env_files(argv, night):
    """The night worktree has its own `.env`, which was checked. The one of the user's checkout can lead to live data."""
    for word in argv:
        path = word.rpartition("=")[2]
        if "/" in path and night_data.FILE.fullmatch(os.path.basename(path)) and not night_data.EXAMPLE.search(os.path.basename(path)):
            place = go([path], night)
            if not is_inside(place, night.tree) and os.path.exists(place):
                return f"{place} is outside the night worktree and can lead to live data. Use what is in the worktree, or {ASIDE} with what is missing"
    return ""


def check_computer(base, args, outer):
    if "sudo" in map(os.path.basename, outer) and base not in SYSTEM:
        return f"`sudo` changes the computer itself, which is never allowed at night. Do it without, or {ASIDE}"
    if base == "kill" and args[-1:] in (["-1"], ["0"]):
        return "this ends every program, not only yours. Use the process id of the one that you started"
    if base in ("pkill", "killall"):
        return f"`{base}` can end programs of the user. End your own one with `kill` and its process id"
    looks = not args or not LOOKS.isdisjoint([args[0], *[arg for arg in args if not arg.startswith("-")][:1]])
    if base in COMPUTER and (not looks or base in ("shutdown", "reboot", "halt", "poweroff")):
        return f"`{base}` changes how this computer runs, which is never allowed at night. Do it without, or {ASIDE}"
    return ""


def check_sending(argv):
    """A program that deploys or publishes, also when a package manager, a shell or `python -m` starts it."""
    base, args = program(argv[0]).removesuffix(".cmd"), argv[1:]
    if base in SCRIPTS:
        for words in verbs_of(base, args):
            inner = words[1:] if words[0] in ("exec", "x", "dlx") else words
            inner = inner[1:] if inner[:1] == ["--"] else inner
            if inner and program(inner[0]) not in SCRIPTS and (why := check_sending(inner)):
                return why
        return ""
    if base == "python" and args[:1] == ["-m"]:
        return check_sending(args[1:]) if args[1:] else ""
    words = [arg for arg in args if not arg.startswith("-")]
    if base in guard_core.DEPLOY_CLIS and not (words[:1] or args[:1] or ["help"])[0].startswith(tuple(guard_core.DEPLOY_READ | LOCAL_VERBS)):
        return sends_out(f"{base} {' '.join(words[:1])}".strip())
    if base in ALWAYS_SENDS and not {"--dry-run", "--help", "--version", "--check"} & {*args}:
        return sends_out(base)
    if base in CAN_SEND and any(SENDS.fullmatch(word) or word in ("submit", "upload") for word in words):
        return sends_out(base)
    file = argv[0] if "/" in argv[0] else words[0] if base in RUNS_FILES and words else ""
    return sends_out(os.path.basename(file)) if SENDING_FILE.fullmatch(os.path.splitext(os.path.basename(file))[0]) else ""


def check_docker(base, args):
    found, rest = leading(args, {"-H", "--host", "-c", "--context", "--config", "-l", "--log-level"})
    if rest[:1] == ["compose"]:
        found += leading(rest[1:], {"-H", "--host", "-c", "--context", "-f", "--file", "-p", "--project-name", "--profile", "--env-file"})[0]
    if other := next((value for name, value in found if name in ("-H", "--host", "-c", "--context") and value not in ("default", "desktop-linux", "") and not value.startswith("unix:")), ""):
        return f"`{base}` would work on {other}, and all work at night happens on this computer. Use the local one, or {ASIDE}"
    for at, arg in enumerate(args):
        if arg in DATABASES and {"exec", "run"} & {*args[:at]} and (why := check_database(arg, args[at + 1:])):
            return why
    for words in readings(args):
        verbs = {words[0], *(inner[0] for inner in readings(words[1:]) if words[0] in ("compose", "image", "manifest"))}
        if "push" in verbs or ("--push" in words and words[0] in ("build", "buildx", "compose", "image")):
            return sends_out(f"{base} {words[0]}")
    return ""


def verbs_of(base, args):
    """`readings`, past yarn's `workspace NAME` and `global`."""
    for words in readings(args):
        if base == "yarn" and words[0] in ("workspace", "global"):
            words = words[2 if words[0] == "workspace" else 1:]  # noqa: PLW2901
        if words:
            yield words


def check_script(base, args):
    if base in ("make", "just", "task"):
        names = [arg for arg in args if not arg.startswith("-")]
    else:
        names = [name for words in verbs_of(base, args) for name in (words[0], *(inner[0] for inner in readings(words[1:]) if words[0] in ("run", "run-script")))]
    return next((sends_out(f"{base} {name}") for name in names if SENDS.fullmatch(name) and not ONLY_CHECKS.match(name)), "")


def plain_name(package):
    """A package without version, extras and case, and without the channel of conda. For Java it is `group:artifact`."""
    name = package.strip().lower()
    if "://" in name:
        return name
    if java := re.match(r"[\w.-]+:[a-z][\w.-]*(?=$|:)", name):
        return java[0]
    return re.split(r"(?<!^)@|[\[<>=!~;:^\s]", name.rpartition("::")[2], maxsplit=1)[0]


def address_name(package):
    """The name in the address of a repository, like swift-log in https://github.com/apple/swift-log.git; anything else stays as it is."""
    package = package.strip()
    if not re.match(r"[\w+.-]+://|git@|[\w-]+(\.[\w-]+)+/[^/]+/[^/]", package):
        return package
    return re.sub(r"(\.git)?(@[^/]*)?$", "", re.split(r"[?#]", package)[0].rstrip("/").rpartition("/")[2]).lower()


def named(args, valued):
    return [arg for before, arg in zip(["", *args], args) if before not in valued and not arg.startswith("-")]


def check_names(names, packages):
    allowed = {plain_name(package) for package in packages} if names else ()
    # `.` and `./x` are the project itself.
    if wrong := [name for name in map(plain_name, names) if name and name not in allowed and not name.startswith(".")]:
        return f"{', '.join(wrong)} is not on the list of packages that the user approved for tonight. Build it with what is there, or set the ticket aside"
    return ""


def is_installed(program, night):
    """Whether node_modules has it, in the current folder or one above it in the night worktree."""
    folder = os.path.realpath(night.cwd)
    while "/" not in program and is_inside(folder, night.tree):
        if os.path.exists(os.path.join(folder, "node_modules", ".bin", program)):
            return True
        folder = os.path.dirname(folder)
    return False


def create_name(package):
    """`npm create vite` runs the package create-vite, and `@a/b` stands for @a/create-b."""
    scope, slash, name = package.rpartition("/")
    if package.startswith("@") and not slash:
        return f"{plain_name(package)}/create"
    return f"{scope}{slash}create-{name}"


def check_fetch(base, args, night):
    for reading in [args] if base in FETCH else readings(args):
        size = 0 if base in FETCH else 2 if reading[0] == "tool" else 1  # of the verb
        call, rest = " ".join([base, *reading[:size]]), reading[size:]
        found, words = leading(rest, FETCH_VALUED)
        names = []
        if call in CREATE:
            names = [create_name(word) for word in words[:1]]
        elif call in FETCH_ALL:
            names = named(rest, FETCH_VALUED)
        elif call == "go run":
            names = [word for word in words[:1] if "@" in word]
        elif call in FETCH and not (call in LOCAL_FIRST and {"--no-install", "--no"} & {name for name, _ in found}):
            sources = SOURCE - {"-p"} if call.startswith("uv") else SOURCE  # there, `-p` is the Python version
            names = [value for name, value in found if name in sources] or [word for word in words[:1] if not (call in LOCAL_FIRST and is_installed(word, night))]
        if base in ("uv", "uvx", "pipx"):
            own = rest if call in FETCH_ALL else rest[: len(rest) - len(words)]  # what follows the program is not for uv
            pairs = zip(own, [*own[1:], ""])
            names += [name for arg, after in pairs if arg.partition("=")[0] in ("--with", "-w") for name in (arg.partition("=")[2] or after).split(",") if plain_name(name)]
        if why := check_names(names, night.packages):
            return why
    return ""


def check_install(base, args, packages):
    if base in SYSTEM:
        return f"`{base}` changes the system's own packages, which is never allowed at night. Use what is installed, or {ASIDE}"
    if base == "python" and "-m" in args and args[args.index("-m") + 1:][:1] == ["pip"]:
        return check_install("pip", args[args.index("-m") + 2:], packages)
    if base == "swift":
        names = named(args[args.index("add-dependency") + 1:], {"--from", "--exact", "--branch", "--revision", "--up-to-next-minor-from", "--to", "--type"}) if "add-dependency" in args else []
        return check_names([address_name(name) for name in names], [address_name(package) for package in packages])
    if base == "dotnet":  # `add [PROJECT] package NAME`, and the newer `package add NAME`
        names = named(args, {"-v", "--version", "-s", "--source", "-f", "--framework", "--package-directory", "--project"})
        adds = names[:2] == ["package", "add"] or (names[:1] == ["add"] and "package" in names[1:3])
        return check_names(names[2 if names[0] == "package" else names.index("package") + 1:], packages) if adds else ""
    for words in verbs_of(base, args):
        verb = words[0]
        if (base, verb) == ("uv", "pip"):
            return check_install("pip", words[1:], packages)
        if not guard_core._is_install(base, words, "dev") and verb not in MORE_INSTALLS.get(base, ()):
            continue
        names = named(words[1:], VALUED | MORE_VALUED.get(base, set()))
        if why := check_names(names, packages):
            return why
        if not names and verb in ("update", "up", "upgrade"):
            return f"`{base} {verb}` changes packages that the user has not approved for tonight. Name an approved one, or {ASIDE}"
    return ""


def program(word):
    """Its name without folder, and pip and python also without version."""
    return re.sub(r"^(pip|python)[\d.]+$", r"\1", os.path.basename(word))


def check_command(argv, night, own=False):
    """`own` is for a part of the run's checks, which may use packages that are not on the list."""
    inner = guard_core._unwrap(argv)
    if why := check_settings(argv, inner) or check_env_files(argv, night):
        return why
    for at in range(len(argv) - len(inner) + 1):  # `_unwrap` also takes off npx and `uv run`
        if argv[at:] and not own and (why := check_fetch(program(argv[at]), argv[at + 1:], night)):
            return why
    if not inner or inner[1:2] == ["="]:  # `x = 1` is code in a heredoc
        return ""
    base, args = program(inner[0]), inner[1:]
    if why := check_computer(base, args, argv[: len(argv) - len(inner)]) or (check_database(base, args) if base in DATABASES else "") or check_sending(inner):
        return why
    if base == "find" and "-delete" in args:
        return check_folder([arg for arg in args[:1] if not arg.startswith("-")], night)
    if (base in REMOTE and args) or (base == "rsync" and any(OTHER_HOST.match(arg) for arg in args if not arg.startswith("-"))):
        return f"`{base}` reaches other computers, accounts or apps, which is not allowed at night. Work on this computer only, or {ASIDE}"
    if base in ("cd", "pushd"):
        return check_folder(cd_folders(base, args), night)
    if base == "git":
        return check_git(args, night)
    if base == "gh":
        return check_gh(args)
    if base in WEB:
        return check_web(base, args, night)
    if base in ("docker", "docker-compose", "podman"):
        return check_docker(base, args)
    if base in ("make", "just", "task", *SCRIPTS) and (why := check_script(base, args)):
        return why
    return "" if own and base not in SYSTEM else check_install(base, args, night.packages)


def check_line(command, night):
    """`check_command` for each part of a shell command in turn; a `cd` counts for the ones after it."""
    # The text of a heredoc is no command, unless a shell runs it.
    rest = guard_core._HEREDOC.sub(r"\1", command)
    command = command if guard_core._RUNS_TEXT.search(rest) else rest
    checks = [argv for check in night.checks for argv, _ in guard_core._split_shell(check)]
    once = list(guard_core._read_shell(command, "#", 0))
    # `_split_shell` can give the same parts again, read in another way, and a second `cd ..` would lead too far.
    for argv, _ in [*once, *(part for part in guard_core._split_shell(command) if part not in once)]:
        if why := check_command(argv, night, argv in checks):
            return why
        if (inner := guard_core._unwrap(argv)) and inner[0] in ("cd", "pushd"):
            night = night._replace(cwd=go(cd_folders(inner[0], inner[1:]), night))
    return ""

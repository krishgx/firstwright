"""Which settings of a project lead to data on another computer, which tests at night could change.

It reads the `.env` files of the night worktree and the environment. It tells names and hosts, never a value.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

DEEP = 4  # folders below the worktree
SKIP = {"node_modules", "vendor", "venv", "dist", "build", "target", "Pods"}
FILE = re.compile(r"\.env(\..+)?|.+\.env|\.envrc|\.dev\.vars")
EXAMPLE = re.compile(r"example|sample|template|dist$", re.IGNORECASE)
PYTHON = ("pyproject.toml", "requirements.txt", "manage.py", "Pipfile", "setup.py")
LINE = re.compile(r"\s*(?:export\s+)?([A-Za-z_]\w*)\s*[=:]\s*(.*)")
DATA = re.compile(r"(jdbc:)?(prisma\+)?(postgres|postgresql|mysql2?|mariadb|mongodb|rediss?|amqps?|mssql|sqlserver|libsql|cockroachdb|clickhouse|nats|kafka)(\+\w+)?://", re.IGNORECASE)
SERVICE = re.compile(r"https?://[^/\s]*\.(supabase\.co|firebaseio\.com|convex\.cloud|turso\.io|upstash\.io|neon\.tech)\b", re.IGNORECASE)
PARTS = re.compile(r"(?:^|;)\s*(?:server|data source|host)\s*=\s*(?:tcp:)?([^;]+)", re.IGNORECASE)  # Server=db;Database=x
HOST_NAME = re.compile(r"(^|_)(DB|DATABASE|PG|POSTGRES|POSTGRESQL|MYSQL|MARIADB|MONGO|MONGODB|REDIS)_?(HOST|HOSTADDR|HOSTNAME|SERVER)$", re.IGNORECASE)
LIVE_KEY = re.compile(r"[sr]k_live_")
HERE = {"", "localhost", "127.0.0.1", "0.0.0.0", "::1", "host.docker.internal"}


def bare(host):
    """A host without its port, as in `localhost:5432`, `127.0.0.1,1433`, `[::1]:5432` and `rs0/localhost:27017`."""
    host = host.strip().rpartition("/")[2] if not host.startswith("/") else host
    if host.startswith("["):
        return host[1:].partition("]")[0]
    return host if host.count(":") > 1 else re.split(r"[:,]", host)[0]


def is_here(host):
    """Whether a host is this computer. A name without a dot is a container of the project, such as `db`."""
    host = bare(host).lower()
    return host in HERE or host.startswith("/") or ("." not in host and ":" not in host) or host.endswith((".localhost", ".test"))


def hosts(url):
    """The hosts in the address of a database, which can name more than one."""
    rest = url.partition("://")[2]
    first = re.split(r"[/?#\s]", rest, maxsplit=1)[0]
    if "@" in first or "@" not in rest or re.fullmatch(r"[\w.-]+(:\d+)?", first):
        rest = first
    # Else a password holds one of these signs, and only what follows the last `@` is the host.
    return [bare(part) for part in re.split(r"[/?#\s]", rest.rpartition("@")[2], maxsplit=1)[0].split(",")]


def plain(text):
    """The value of a line, without quotes and without the comment behind it."""
    text = text.strip()
    quoted = re.match(r"(['\"])(.*?)\1", text)
    return quoted[2] if quoted else re.split(r"\s+#", text)[0].strip()


def leads_to(name, text):
    """Where a setting leads when that is not this computer, or ""."""
    value = plain(text)
    if LIVE_KEY.match(value):
        return "a live payment account"
    if DATA.match(value) or SERVICE.match(value):
        found = hosts(value)
    elif HOST_NAME.search(name) and re.fullmatch(r"[\w.:,\[\]-]+", value):
        found = [bare(value)]
    else:
        found = [bare(match[1])] if ";" in value and (match := PARTS.search(value)) else []
    return next((host for host in found if "$" not in host and not is_here(host)), "")


def env_files(tree):
    """[(the file, how to call it)]"""
    for folder, inner, names in os.walk(tree):
        depth = os.path.relpath(folder, tree).count(os.sep) + (folder != str(tree))
        inner[:] = [name for name in inner if depth < DEEP and name not in SKIP and not name.startswith(".")]
        for name in sorted(names):
            if FILE.fullmatch(name) and not EXAMPLE.search(name):
                file = os.path.join(folder, name)
                yield file, Path(os.path.relpath(file, tree)).as_posix()
    # Tools for Python also look in the folders above, and the night worktree is inside the main checkout.
    if any(Path(tree, name).exists() for name in PYTHON) and not Path(tree, ".env").is_file():
        for folder in Path(tree).parents:
            if (folder / ".env").is_file():  # a folder of this name is an environment of Python
                yield folder / ".env", f"{(folder / '.env').as_posix()} (Python tools find it when the worktree has none)"
            if (folder / ".env").is_file() or (folder / ".git").exists():
                return


def elsewhere(tree, allowed=()):
    """[(`NAME in PLACE`, where it leads)] without the ones that the user allowed."""
    found = [(name, "the environment", value) for name, value in os.environ.items()]
    for file, called in env_files(tree):
        try:
            with open(file, encoding="utf-8", errors="replace") as lines:
                found += [(match[1], called, match[2]) for match in map(LINE.match, lines) if match]
        except FileNotFoundError:  # a link to a file that is not there; one that cannot be read stops the night
            continue
    named = ((f"{name} in {where}", leads_to(name, value)) for name, where, value in found)
    return [(what, place) for what, place in named if place and what not in allowed]


def wrong(run, tree, advice):
    """[why the night, or a ticket of it, cannot go on] because of these settings."""
    return [f"{what} leads to {place}, which is not on this computer, and tests at night could change what is there. {advice}" for what, place in elsewhere(tree, run.get("allowed_data", ()))]

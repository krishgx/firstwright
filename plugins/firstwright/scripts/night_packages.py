"""Which packages a finished ticket added, read from the package files in two git trees. `autopilot.py` uses it.

A package file that cannot be read for sure counts as a new package, so it is refused rather than missed.
"""

from __future__ import annotations

import json
import os
import re

from night_commands import plain_name
from night_files import git, read, toml, yaml_entries


def python_name(text):
    """The package of a line like `Name[extra]>=1; marker`. Raises ValueError for anything else."""
    if match := re.match(r"\s*([A-Za-z0-9][\w.-]*)\s*(\[[^\]]*\])?\s*($|[<>=!~;@,(]|--)", text):
        return re.sub(r"[-_.]+", "-", match[1]).lower()
    raise ValueError(f"cannot read {text}")


def from_package_json(text):
    data = json.loads(text)
    for group in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
        for name, version in data.get(group, {}).items():
            if not version.startswith(("workspace:", "file:", "link:", "portal:")):  # these are the project's own
                yield plain_name(version[4:] if version.startswith("npm:") else name)


def from_composer(text):
    data = json.loads(text)
    # Without a slash it is PHP itself or an extension of it.
    return [name.lower() for group in ("require", "require-dev") for name in dict(data.get(group) or {}) if "/" in name]


def from_requirements(text):
    for line in re.sub(r"\\\n", " ", text).split("\n"):
        item = re.sub(r"^(-e|--editable)[\s=]+", "", re.sub(r"(^|\s)#.*", "", line).strip())
        if egg := re.search(r"://.*#(?:.*&)?egg=([\w.-]+)", item):
            yield python_name(egg[1])
        elif item and not item.startswith(("-", ".", "/")):
            yield python_name(item)


def tables_of(pairs, is_group):
    """Names in tables like `[dependencies]`. `is_group` gets the names above a package."""
    found = {}
    for path, value in pairs:
        for at in range(1, len(path)):
            if is_group(path[:at]):
                found.setdefault(path[: at + 1], {})["".join(path[at + 1:at + 2])] = value.strip("\"'")
                break
    return [values.get("package", path[-1]) for path, values in found.items() if "path" not in values]


def from_pyproject(text):
    pairs, own, found = toml(text), "", []
    for path, value in pairs:
        if path == ("project", "name"):
            own = python_name(value.strip("\"'"))
        elif path in (("project", "dependencies"), ("build-system", "requires"), ("tool", "uv", "dev-dependencies")) or path[:-1] in (("project", "optional-dependencies"), ("dependency-groups",)):
            texts = re.findall(r"\"([^\"]*)\"|'([^']*)'", re.sub(r"\{[^}]*\}", "", value))
            found += [python_name(double or single) for double, single in texts]
    poetry = tables_of(pairs, lambda path: path[:2] == ("tool", "poetry") and (path[2:] in (("dependencies",), ("dev-dependencies",)) or (path[2:3] == ("group",) and path[4:] == ("dependencies",))))
    return [name for name in [*found, *map(python_name, poetry)] if name not in (own, "python")]


def from_pipfile(text):
    return map(python_name, tables_of(toml(text), lambda path: len(path) == 1 and path[0] not in ("source", "requires", "scripts", "pipenv")))


def from_cargo(text):
    return [name.lower() for name in tables_of(toml(text), lambda path: path[-1] in ("dependencies", "dev-dependencies", "build-dependencies"))]


def from_go(text):
    block = ""
    for line in text.split("\n"):
        words = line.partition("//")[0].split()
        if words[1:] == ["("]:
            block = words[0]
        elif words == [")"]:
            block = ""
        elif words and (verb := block or words.pop(0)) in ("require", "replace"):
            if verb == "replace":
                words = words[words.index("=>") + 1:]
            if words[0].startswith((".", "/")):
                continue
            if len(words) != 2:
                raise ValueError(f"cannot read {line}")
            if not re.search(r"//\s*indirect\b", line):  # Go writes these down for what an approved package needs
                yield words[0].lower()


def from_gemfile(text):
    for line in text.split("\n"):
        if call := re.search(r"(?:^|[;{|]|\bdo\b)\s*gem\b[\s(]*(.*)", line.partition("#")[0]):
            name = re.match(r"(['\"])([\w.-]+)\1", call[1])
            if not name:
                raise ValueError(f"cannot read {line}")
            if not re.search(r"\bpath(:|\s*=>)", call[1]):
                yield name[2].lower()


def from_pubspec(text):
    for group in ("dependencies", "dev_dependencies"):
        for name, lines in yaml_entries(text, group).items():
            if not any(re.match(r"\{?\s*(path|sdk):", line) for line in lines):
                yield name.lower()


READERS = {
    "package.json": ("npm", from_package_json), "pyproject.toml": ("python", from_pyproject), "pipfile": ("python", from_pipfile), "cargo.toml": ("rust", from_cargo),
    "go.mod": ("go", from_go), "gemfile": ("ruby", from_gemfile), "composer.json": ("php", from_composer), "pubspec.yaml": ("dart", from_pubspec),
}
REQUIREMENTS = re.compile(r"(.*/)?([\w.-]*requirements[\w.-]*|requirements/[^/]+)\.(txt|in)")


def reader(path):
    """(the language, how to read the names in this package file), or None."""
    return ("python", from_requirements) if REQUIREMENTS.fullmatch(path.lower()) else READERS.get(path.rpartition("/")[2].lower())


def package_files(folder, tree):
    """{path: id} of the package files in a tree."""
    items = [item.partition(b"\t") for item in git(folder, "ls-tree", "-r", "-z", "--full-tree", tree).split(b"\0") if item]
    return {path: info.split()[2].decode() for info, _, raw in items if reader(path := os.fsdecode(raw)) and info.split()[1] == b"blob"}


def names_in(folder, path, blob):
    """{(language, package)} of a file, or None when it cannot be read for sure."""
    language, names = reader(path)
    try:
        return {(language, name) for name in names(read(folder, blob))}
    except (ValueError, AttributeError, TypeError, IndexError, KeyError):
        return None


def added_packages(folder, old, new):
    """The names of packages that the package files of `new` name and those of `old` do not, sorted."""
    before, after = package_files(folder, old), package_files(folder, new)
    changed = {path: names_in(folder, path, blob) for path, blob in after.items() if before.get(path) != blob}
    if not changed:
        return []
    known = set().union(*(names_in(folder, path, blob) or () for path, blob in before.items()))
    unread = {path for path, names in changed.items() if names is None}
    return sorted({name for names in changed.values() for _, name in (names or set()) - known} | unread)


def unapproved(names, approved):
    """The names that are not on the approved list."""

    def plain(name):
        return re.sub(r"[-_.]+", "-", plain_name(name))

    allowed = {plain(name) for name in approved}
    return [name for name in names if plain(name) not in allowed]

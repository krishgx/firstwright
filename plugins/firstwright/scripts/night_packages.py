"""Which packages a finished ticket added, read from the package files in two git trees. `autopilot.py` uses it.

A package file that cannot be read for sure counts as a new package, so it is refused rather than missed.
"""

from __future__ import annotations

import ast
import configparser
import json
import os
import re
from xml.etree import ElementTree

from night_commands import address_name, plain_name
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


def unclear(text):
    """A part that names a package in a way that cannot be read. It stands for itself: the same part in the old file is no news."""
    return " ".join(text.split()).lower()


def from_ruby(verb):
    def names(text):
        for line in text.split("\n"):
            if call := re.search(rf"(?:^|[;{{|]|\bdo\b)\s*{verb}\b[\s(]*(.*)", line.partition("#")[0]):
                name = re.match(r"(['\"])([\w.+-]+)(/[^'\"]*)?\1", call[1])  # a pod can have parts, like Firebase/Auth
                if not name:
                    yield unclear(line)
                elif not re.search(r"\bpath(:|\s*=>)", call[1]):
                    yield name[2].lower()

    return names


def without_comments(text):
    return re.sub(r"(\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*')|//[^\n]*|/\*.*?\*/", lambda match: match[1] or "", text, flags=re.DOTALL)


def from_swift(text):
    for call in re.split(r"\.package\s*\(", without_comments(text))[1:]:
        source = re.match(r"\s*(?:name:\s*\"[^\"]*\"\s*,\s*)?(url|id|path):\s*\"([^\"\\]+)\"", call)
        if not source:
            yield unclear(call[:80])
        elif source[1] != "path":
            yield address_name(source[2]).lower()


def from_gradle(text):
    """`libs.x` is read in the version catalog, and `project(...)` is the project's own."""
    text = without_comments(text)
    for call in re.finditer(r"^\s*(?:\w*(?:[iI]mplementation|[aA]pi|[cC]ompileOnly|[rR]untimeOnly|[aA]nnotationProcessor)|classpath|kapt|ksp)\b[ \t(]+(?![ \t={])(.+)", text, re.MULTILINE):
        if not re.search(r"\b(projects?|files|fileTree|libs|kotlin|gradleApi|gradleTestKit|localGroovy|group)\b|[\"'][\w.-]+:[A-Za-z]", call[1]):
            yield unclear(call[0])
    yield from (name.lower() for name in re.findall(r"[\"']([\w.-]+:[A-Za-z][\w.-]*)(?=[:@\"'])", text))
    for group, name in re.findall(r"\bgroup\s*[:=]\s*[\"']([\w.-]+)[\"']\s*,\s*name\s*[:=]\s*[\"']([\w.-]+)[\"']", text):
        yield f"{group}:{name}".lower()
    yield from (name.lower() for name in re.findall(r"\bid\b[\s(]*[\"']([\w.-]+)[\"']\)?\s*version\b", text))
    yield from (f"org.jetbrains.kotlin:kotlin-{name}" for name in re.findall(r"\bkotlin\(\s*[\"']([\w.-]+)[\"']", text))


def from_catalog(text):
    entries = {}
    for path, value in toml(text):
        if path[0] in ("libraries", "plugins"):
            entries.setdefault(path[:2], {})[".".join(path[2:])] = value.strip("\"'")
    for (kind, _), entry in entries.items():
        short = entry.get("", "").split(":")
        if kind == "plugins":
            yield (entry.get("id") or entry[""].partition(":")[0]).lower()
        else:
            yield (entry.get("module") or (":".join(short[:2]) if short[1:] else f"{entry['group']}:{entry['name']}")).lower()


def elements(root, *names):
    return (element for element in root.iter() if element.tag.rpartition("}")[2] in names)


def from_pom(text):
    def parts(element):
        return {child.tag.rpartition("}")[2]: (child.text or "").strip() for child in element}

    root = ElementTree.fromstring(text)
    own = {"${project.groupId}", "${groupId}", parts(root).get("groupId")}
    for element in elements(root, "dependency", "plugin"):
        found = parts(element)
        group = found.get("groupId") or "org.apache.maven.plugins"
        if group not in own:
            yield f"{group}:{found['artifactId']}".lower()


def from_dotnet(text):
    for element in elements(ElementTree.fromstring(text), "PackageReference", "PackageVersion", "GlobalPackageReference"):
        if name := element.get("Include"):
            yield name.strip().lower()


def from_mix(text):
    text = re.sub(r"#(?!\{).*", "", text)
    lists = re.findall(r"\bdefp?\s+deps\b[^\n]*\bdo\b(.*?)^\s*end\b", text, re.DOTALL | re.MULTILINE)
    if not lists and re.search(r"\bdeps\b", text):
        raise ValueError("cannot find the list of packages")
    entry = r"\{\s*:(\w+)\s*,([^{}]*)\}"
    for body in lists:
        if re.search(r"[a-z_]\w*\s*\(|\+\+|\{", rest := re.sub(rf"{entry}|,", " ", body)):
            yield unclear(rest)
        yield from (name.lower() for name, rest in re.findall(entry, body) if not re.search(r"\b(path|in_umbrella):", rest))


def from_conda(text):
    inside = in_pip = False
    for line in re.sub(r"(^|\s)#.*", "", text, flags=re.MULTILINE).split("\n"):
        item = line.strip()
        if item and not line[0].isspace() and item[0] != "-":
            key, _, value = item.partition(":")
            inside, in_pip = key == "dependencies", False
            if inside and value.strip():
                raise ValueError(f"cannot read {item}")
        elif inside and item:
            item = item.lstrip("- ").strip("\"'") if not re.match(r"-\s+-", item) else item[1:].strip()
            if item == "pip:":
                in_pip = True
            elif in_pip:
                yield from from_requirements(item)
            elif (name := python_name(re.split(r"[\s=<>!~]", item.rpartition("::")[2])[0])) not in ("python", "pip"):
                yield name


def from_setup_cfg(text):
    parser = configparser.RawConfigParser(strict=False, allow_no_value=True)
    parser.read_string(text)
    options, extras = (dict(parser.items(name)) if parser.has_section(name) else {} for name in ("options", "options.extras_require"))
    values = [options.get("install_requires"), options.get("setup_requires"), *extras.values()]
    own = parser.get("metadata", "name", fallback="").strip().lower()
    for value in values:
        if value and not value.strip().startswith("file:"):
            yield from (name for name in from_requirements(value) if name != re.sub(r"[-_.]+", "-", own))


def setup_needs(text):
    """The values in a setup.py that name packages, and the constants that these use."""
    tree = ast.parse(text)
    constants = {target.id: node.value for node in tree.body if isinstance(node, ast.Assign) for target in node.targets if isinstance(target, ast.Name)}
    needs = [node.value for node in ast.walk(tree) if isinstance(node, ast.keyword) and node.arg in ("install_requires", "extras_require", "setup_requires")]
    needs = [constants.get(need.id, need) if isinstance(need, ast.Name) else need for need in needs]
    return needs, [constants[node.id] for need in needs for node in ast.walk(need) if isinstance(node, ast.Name) and node.id in constants]


def from_setup(text):
    def texts(value):
        if isinstance(value, str):
            yield value
        else:
            for item in value.values() if isinstance(value, dict) else value:
                yield from texts(item)

    for need in setup_needs(text)[0]:
        for item in texts(ast.literal_eval(need)):
            yield from from_requirements(item)


def same_needs(folder, path, old, new):
    """Whether a setup.py names its packages as before, also in a way that cannot be read."""
    if not old or path.rpartition("/")[2].lower() != "setup.py":
        return False
    try:
        before, after = ([ast.dump(node) for part in setup_needs(read(folder, blob)) for node in part] for blob in (old, new))
    except (SyntaxError, ValueError):
        return False
    return before == after


def from_pubspec(text):
    for group in ("dependencies", "dev_dependencies"):
        for name, lines in yaml_entries(text, group).items():
            if not any(re.match(r"\{?\s*(path|sdk):", line) for line in lines):
                yield name.lower()


READERS = {
    "package.json": ("npm", from_package_json), "pyproject.toml": ("python", from_pyproject), "pipfile": ("python", from_pipfile), "cargo.toml": ("rust", from_cargo),
    "go.mod": ("go", from_go), "gemfile": ("ruby", from_ruby("gem")), "composer.json": ("php", from_composer), "pubspec.yaml": ("dart", from_pubspec),
    "package.swift": ("swift", from_swift), "build.gradle": ("java", from_gradle), "build.gradle.kts": ("java", from_gradle), "libs.versions.toml": ("java", from_catalog),
    "pom.xml": ("java", from_pom), "directory.packages.props": ("dotnet", from_dotnet), "podfile": ("pods", from_ruby("pod")), "mix.exs": ("elixir", from_mix),
    "setup.cfg": ("python", from_setup_cfg), "setup.py": ("python", from_setup),
}
PATTERNS = (
    (re.compile(r"(.*/)?([\w.-]*requirements[\w.-]*|requirements/[^/]+)\.(txt|in)"), ("python", from_requirements)),
    (re.compile(r"(.*/)?environment([._-][\w.-]+)?\.ya?ml"), ("python", from_conda)),
    (re.compile(r".*\.(cs|fs|vb)proj"), ("dotnet", from_dotnet)),
)


def reader(path):
    """(the language, how to read the names in this package file), or None."""
    path = path.lower()
    return READERS.get(path.rpartition("/")[2]) or next((found for pattern, found in PATTERNS if pattern.fullmatch(path)), None)


def package_files(folder, tree):
    """{path: id} of the package files in a tree."""
    items = [item.partition(b"\t") for item in git(folder, "ls-tree", "-r", "-z", "--full-tree", tree).split(b"\0") if item]
    return {path: info.split()[2].decode() for info, _, raw in items if reader(path := os.fsdecode(raw)) and info.split()[1] == b"blob"}


def names_in(folder, path, blob):
    """{(language, package)} of a file, or None when it cannot be read for sure."""
    language, names = reader(path)
    try:
        return {(language, name) for name in names(read(folder, blob))}
    except (ValueError, AttributeError, TypeError, IndexError, KeyError, SyntaxError, configparser.Error):  # broken XML is a SyntaxError too
        return None


def added_packages(folder, old, new):
    """The names of packages that the package files of `new` name and those of `old` do not, sorted."""
    before, after = package_files(folder, old), package_files(folder, new)
    changed = {path: names_in(folder, path, blob) for path, blob in after.items() if before.get(path) != blob and not same_needs(folder, path, before.get(path), blob)}
    if not changed:
        return []
    known = set().union(*(names_in(folder, path, blob) or () for path, blob in before.items()))
    unread = {path for path, names in changed.items() if names is None}
    return sorted({name for names in changed.values() for _, name in (names or set()) - known} | unread)


def unapproved(names, approved):
    """The names that are not on the approved list."""

    def plain(name):
        return re.sub(r"[-_.]+", "-", plain_name(name))

    allowed = {plain(form) for name in approved for form in (name, address_name(name))}
    return [name for name in names if plain(name) not in allowed]

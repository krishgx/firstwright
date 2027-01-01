"""Whether a finished ticket left existing tests, CI files and check settings as they were. `autopilot.py` uses it.

It compares two git trees and never looks at the working folder.
It guards against honest mistakes: what it cannot read for sure counts as a reason, and hidden tricks are not searched for.
"""

from __future__ import annotations

import configparser
import json
import os
import posixpath
import re
from collections import Counter
from pathlib import PureWindowsPath

import guard_core
from night_files import git, read, toml, yaml_entries
from night_packages import reader

CI = re.compile(r"(\.github/(workflows|actions)|\.circleci|\.buildkite|\.gitlab/ci|\.azure-pipelines)/|(.*/)?(\.gitlab-ci|\.travis|bitbucket-pipelines|azure-pipelines[\w.-]*)\.ya?ml$|(.*/)?jenkinsfile[\w.-]*$")
SETTING = re.compile(
    r"(.*/)?(\.husky/.*|\.?(pytest|mypy|tox)\.ini|tox\.toml|\.coveragerc|\.?ruff\.toml|\.flake8|\.?pylintrc(\.toml)?|pyrightconfig\.json"
    r"|\.(eslint|prettier|stylelint)(rc[\w.-]*|ignore)|\.(mocha|nyc|c8|lintstaged)rc[\w.-]*|(eslint|prettier|stylelint|jest|vitest|cypress|playwright|playwright-ct|ava|lint-staged)\.config\.\w+"
    r"|\.?biome\.jsonc?|[tj]sconfig[\w.-]*\.json|vitest\.workspace\.\w+|cypress\.json|karma\.conf\.\w+|wdio\.[\w.-]*conf\.\w+|\.golangci\.\w+|\.?(rustfmt|clippy)\.toml"
    r"|\.rubocop[\w.-]*\.yml|\.swiftlint\.ya?ml|\.pre-commit-config\.ya?ml|\.?lefthook(-local)?\.\w+)"
)
PACKAGE_KEYS = ("jest", "eslintConfig", "prettier", "stylelint", "mocha", "ava", "c8", "nyc", "lint-staged", "husky", "vitest")
TOOLS = {"pytest", "ruff", "mypy", "coverage", "pyright", "basedpyright", "pylint", "black", "isort", "tox", "flake8"}
CFG_SECTION = re.compile(r"(tool:pytest|flake8|mypy|coverage|isort|pylint|pycodestyle|tox)\b.*")
CHECK_TASK = re.compile(r"(tests?|lint|check|type-?check|ci)([-_:.].*)?")
LOCK = re.compile(r"(package-lock\.json|npm-shrinkwrap\.json|pnpm-lock\.yaml|composer\.lock|bun\.lockb?|go\.sum|[\w.-]+\.lock)")
DATA = re.compile(r"(^|/)(__snapshots__|snapshots|fixtures|testdata|goldens?)/|\.(snap|ambr|golden)$")
INTERPRETER = re.compile(r"(ba|z|da)?sh|source|\.|python[\d.]*|node|deno|bun|tsx|ts-node|ruby|perl|php|pwsh")
SETTING_OPTION = re.compile(r"-[cfp]|--[\w-]*(config|file|project)[\w-]*")

SLASHES =r"//|/\*|\*(\s|/|$)"
JVM = (SLASHES, r"import\s", r"@(Ignore|Disabled|EnabledIf|EnabledOn)|\bassume(True|False|That)\(")
SCRIPT = (
    SLASHES, r"import\b(?!\s*\()|export\s.*\sfrom\s|((const|let|var)\s.*=\s*)?require\(",
    (r"(?<![\w.])(it|test|describe|suite|context|specify|bench)(\.\w+)*\.(skip|only|fixme|fails?|failing|skipIf|runIf)\b"
    r"|(?<![\w.])[xf](it|test|describe|context|specify)\s*[(.]|\b(this|t|ctx)\.skip\(|\b(skip|only)\s*:\s*(true\b|['\"`])|\bignore\s*:\s*true\b"),
)
# For each language: how a comment and an import start, and what switches a test off.
LANGUAGES = {
    "py": (
        "#", r"from\s+[\w.]+\s+import\b|import\s+\w",
        (r"\bpytest\.(skip|xfail|importorskip)\b|\bmark\.(skip|xfail)|\b(skipTest|SkipTest|expectedFailure|collect_ignore|pytest_ignore_collect|pytest_collection_modifyitems)"
        r"|@(unittest\.)?skip|^\s*(skip|xfail)\(|__test__\s*=\s*False"),
    ),
    **dict.fromkeys(("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts", "vue", "svelte", "dart"), SCRIPT),
    **dict.fromkeys(("java", "kt", "kts", "scala", "groovy"), JVM),
    "go": (r"//(?!go:build|\s*\+build)|/\*|\*(\s|/|$)", r"import\b", r"\b[tbf]\.Skip(f|Now)?\(|^//(go:build|\s*\+build)"),  # a build tag can leave the file out
    "rs": (SLASHES, r"(pub\s+)?use\s", r"#!?\[\s*(ignore\b|cfg_attr\(.*\bignore\b)"),
    "swift": (SLASHES, r"(@\w+\s+)*import\s", r"\bXCTSkip|\bXCTExpectFailure|\bwithKnownIssue|@(Test|Suite)\b.*\.(disabled|enabled)\(|#if\s+(false|0)\b"),
    "cs": (SLASHES, r"(global\s+)?using\s+(static\s+)?[\w.]+\s*(=.*)?;", r"\[[^\]]*\b(Ignore|Explicit)\b|\bSkip\s*=|\bAssert\.(Ignore|Inconclusive)\(|#if\s+false\b"),
    "rb": (
        "#", r"require(_relative)?\b",
        r"^\s*(skip|pending)\b(?!\s*[=.])|\b(skip|pending|focus)\s*:\s*(true\b|['\"])|,\s*:(skip|pending|focus)\b|^\s*[xf](it|describe|context|specify|scenario|feature)\b",
    ),
}
OTHER = (r"(?!)", r"(?!)", r"\bmarkTest(Skipped|Incomplete)\b|@(module|describe)?tag:?\s+:?skip|^\s*skip\b")
OTHER_CODE = {"sh", "bash", "zsh", "bats", "php", "ex", "exs", "lua", "c", "cc", "cpp", "h", "hpp", "m", "mm", "feature", "robot", "zig", "ps1"}


# --- existing tests ---


def import_lines(text, starts):
    """The numbers of the lines that belong to an import, also one over several lines."""
    found, depth = set(), 0
    for number, line in enumerate(text.split("\n"), 1):
        if depth > 0 or re.match(starts, line.strip()):
            found.add(number)
            depth += len(re.findall(r"[({]", line)) - len(re.findall(r"[)}]", line))
    return found


def rust_tests(text):
    """The numbers of the lines under `#[cfg(test)]`: a test module counts to the end of the file, anything else to its own end."""
    lines, found = text.split("\n"), set()
    for at, line in enumerate(lines):
        if head := re.match(r"(\s*)#(!?)\[cfg\((all\()?test\b", line):
            whole = head[2] or re.match(r"(\s*(#\[.*\]|//.*))*\s*(pub(\(\w+\))?\s+)?mod\s+\w+\s*\{", "\n".join(lines[at:]))
            ends = () if whole else (i for i in range(at, len(lines)) if re.match(rf"{head[1]}(\}}|\S.*[;}},]$)", lines[i]))
            found.update(range(at + 1, next(iter(ends), len(lines)) + 2))
    return found


def without_respaced(gone, came):
    """Both without the lines of which only the spaces outside a text changed, as gofmt does it."""

    def tight(line):
        return re.sub(r"(\"(?:\\.|[^\"\\])*\"|`[^`]*`)|\s+", r"\1", line)

    def rest(lines):
        left = both.copy()
        for at, line in lines:
            if left[tight(line)]:
                left[tight(line)] -= 1
            else:
                yield at, line

    both = Counter(tight(line) for _, line in gone) & Counter(tight(line) for _, line in came)
    return list(rest(gone)), list(rest(came))


def switches(count):
    return f"{count} new line{'s switch' if count != 1 else ' switches'} tests off" if count else ""


def test_change(folder, old, new, path, tests=None):
    """What is wrong with the change of an existing test file, or "". `tests` finds the lines that count, when not all do."""
    extension = path.rpartition(".")[2].lower()
    comment, imports, off = LANGUAGES.get(extension, OTHER)
    text = read(folder, old)
    free = import_lines(text, imports)
    before, after = (tests(text), tests(read(folder, new))) if tests else (None, None)
    diff = git(folder, "diff", "--no-color", "--no-ext-diff", "--no-textconv", "--text", "--minimal", "--ignore-cr-at-eol", "-U0", old, new)
    lost = switched = 0
    for hunk in re.split(r"^@@ -", diff.decode("utf-8", "replace"), flags=re.MULTILINE)[1:]:
        head, *lines = hunk.split("\n")
        starts = re.match(r"(\d+)\S* \+(\d+)", head)
        gone, came = ([(at, line[1:].rstrip("\r")) for at, line in enumerate((line for line in lines if line.startswith(sign)), int(start))] for sign, start in zip("-+", starts.groups()))
        if gone and any(gone[-1][1] == line for _, line in came) and any(line.startswith("\\") for line in lines):  # only its line end is new
            gone.pop()
        if extension == "go":
            gone, came = without_respaced(gone, came)
        gone, came = ([(at, line.strip(), line) for at, line in part if only is None or at in only] for part, only in ((gone, before), (came, after)))
        lost += sum(bool(text) and at not in free and not re.match(comment, text) for at, text, _ in gone)
        switched += sum(bool(re.search(off, line)) and not re.match(comment, text) for _, text, line in came)
        if "/" in comment:  # a comment that opens here and ends further on takes existing tests with it
            switched += sum(text.startswith("/*") for _, text, _ in came) > sum(text.endswith("*/") for _, text, _ in came)
    parts = [f"{lost} existing line{'s' * (lost != 1)} changed or removed" if lost else "", switches(switched)]
    return " and ".join(filter(None, parts))


def new_plugin(text, name):
    """What is wrong with a new Python file that pytest loads for all tests, or ""."""
    if name != "conftest.py" and not re.search(r"^def pytest_\w+\(", text, re.MULTILINE):
        return ""
    comment, _, off = LANGUAGES["py"]
    return switches(sum(bool(re.search(off, line)) and not re.match(comment, line.strip()) for line in text.split("\n")))


def snapshots(text):
    """The entries of a snapshot file of Jest, Vitest, syrupy or go-snaps; a file of another kind is one entry."""
    return {entry.rstrip() for entry in re.split(r"^(?=exports\[|# name: |\[.+ - \d+\]$)", text, flags=re.MULTILINE)}


def used_by(checks):
    """The files that the check commands run, or read as their settings."""
    found = set()
    for check in checks:
        place = ""
        for argv, _ in guard_core._read_shell(check, "#", 0):
            words = guard_core._unwrap(argv)
            if words[:1] == ["cd"]:
                place = posixpath.join(place, *words[1:2])
                continue
            files = words[:1]
            if words and INTERPRETER.fullmatch(posixpath.basename(words[0])) and "--test" not in words:
                files += [word for word in words[1:] if word != "run" and not word.startswith("-")][:1]
            for before, word in zip(words, words[1:]):
                option, has, value = word.partition("=")
                files += [value] if has and SETTING_OPTION.fullmatch(option) else [word] if SETTING_OPTION.fullmatch(before) else []
            found.update(posixpath.normpath(posixpath.join(place, file)) for file in files)
    return found


# --- files that hold check settings next to other things ---


def tasks(text, name):
    """{task: (what it needs, its recipe)} of a Makefile, justfile or Taskfile."""
    if name.startswith("taskfile"):
        return {task: (set(), [line for line in lines if not re.match(r"(desc|summary):", line)]) for task, lines in yaml_entries(text, "tasks").items()}
    found, current = {}, []
    for line in text.split("\n"):
        if line[:1].isspace() or re.match(r"(ifn?(eq|def)|else|endif)\b", line):
            for task in current if line.strip() else ():
                found[task][1].append(line.strip())
        elif line.strip() and line[0] != "#":
            head = re.match(r"@?([\w.-][^:=]*|[\w-][^:]*):{1,2}(?!=)(.*)", line)
            words = head[1].split() if head else []
            current = words[:1] if name.endswith("justfile") else words
            for task in current:
                found.setdefault(task, (set(), []))[0].update(re.sub(r"(^|\s)#.*", "", head[2]).split())
    return found


def package_json(old, new):
    old, new = (json.loads(text or "{}") for text in (old, new))
    scripts, now = old.get("scripts", {}), new.get("scripts", {})
    changed = [f"the script {name} was changed or removed" for name in scripts if now.get(name) != scripts[name]]
    for name in now:
        base = re.sub(r"^(pre|post)", "", name)
        if name not in scripts and base != name and base in scripts and CHECK_TASK.fullmatch(base):
            changed.append(f"the script {name} was added, and it runs with {base}")
    return changed + [f"the settings in {key} were changed" for key in PACKAGE_KEYS if old.get(key) != new.get(key)]


def pyproject(old, new):
    old, new = ([(path, value) for path, value in toml(text) if path[0] == "tool" and path[1:2] and path[1] in TOOLS] for text in (old, new))
    return [f"the settings in {tool} were changed" for tool in sorted(TOOLS) if sorted(p for p in old if p[0][1] == tool) != sorted(p for p in new if p[0][1] == tool)]


def setup_cfg(old, new):
    def sections(text):
        parser = configparser.RawConfigParser(strict=False, allow_no_value=True)
        parser.read_string(text)
        return {name: dict(parser.items(name)) for name in parser.sections() if CFG_SECTION.fullmatch(name)}

    old, new = sections(old), sections(new)
    return [f"the settings in {name} were changed" for name in sorted({*old, *new}) if old.get(name) != new.get(name)]


def task_file(name):
    def compare(old, new):
        now = tasks(new, name)
        return [
            f"the task {task} was changed or removed" for task, (needs, recipe) in tasks(old, name).items()
            if CHECK_TASK.fullmatch(task) and not (task in now and needs <= now[task][0] and recipe == now[task][1])
        ]

    return compare


def mixed(name):
    """How to compare a file that holds check settings next to other things, or None."""
    if re.fullmatch(r"(gnu)?makefile|\.?justfile|taskfile(\.dist)?\.ya?ml", name):
        return task_file(name)
    return {"package.json": package_json, "pyproject.toml": pyproject, "setup.cfg": setup_cfg}.get(name)


def why_not(folder, old, new, status, path, used):
    """What is wrong with the change of one file, or "". `used` are the files that the checks need."""
    name = path.rpartition("/")[2].lower()
    extension = name.rpartition(".")[2]
    if (ci := CI.match(path.lower())) or SETTING.fullmatch(path.lower()):
        return f"this {'CI file' if ci else 'check setting'} was {({'A': 'added', 'D': 'removed'}).get(status, 'changed')}"
    if compare := mixed(name):
        try:
            return " and ".join(compare(read(folder, old), read(folder, new)))
        except (ValueError, AttributeError, TypeError, KeyError, configparser.Error):
            return "it cannot be read, so its check settings cannot be compared"
    by_name = name in ("tests.py", "tests.rs") or guard_core.TEST_FILE.search(path.rpartition("/")[2])
    is_test = by_name or guard_core.TEST_DIR.search(path)
    if status == "A":
        return new_plugin(read(folder, new), name) if extension == "py" and (name == "conftest.py" or not by_name) else ""
    if path in used and not by_name:
        return f"a check of the plan uses this file, and it was {'removed' if status == 'D' else 'changed'}"
    if extension == "rs" and not is_test and rust_tests(read(folder, old)):
        return "the tests in this file were removed or moved" if status == "D" else test_change(folder, old, new, path, rust_tests)
    if name.endswith(".log") or LOCK.fullmatch(name) or (reader(path) and not DATA.search(path)) or not is_test:
        return ""
    if status == "D":
        return "this test file was removed or moved"
    if extension in ("snap", "ambr") and snapshots(read(folder, old)) <= snapshots(read(folder, new)):
        return ""
    if DATA.search(path) or not (by_name or extension in LANGUAGES or extension in OTHER_CODE):
        return "this snapshot or test data was changed"
    return test_change(folder, old, new, path)


def weakened(folder, old, new, may_change, checks=()):
    """Reasons (texts for the user) why existing tests, CI files or check settings are not as they were. `checks` are the check commands of the run."""
    free, used = [PureWindowsPath(path).as_posix() for path in may_change], used_by(checks)
    parts = git(folder, "diff-tree", "-r", "-z", "--raw", "--no-abbrev", "--no-renames", old, new).split(b"\0")
    reasons = []
    for info, raw in zip(parts[::2], parts[1::2]):
        path = os.fsdecode(raw)
        _, _, before, after, status = info.decode().split()
        if before != after and not any(path == item or path.startswith(item + "/") for item in free) and (why := why_not(folder, before, after, status, path, used)):
            reasons.append(f"{path}: {why}; the plan does not allow that")
    return reasons

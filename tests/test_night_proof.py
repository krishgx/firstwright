"""What proves a ticket of the night: tests and check settings are as they were, and no package came in unasked."""

import json
import os
import subprocess
import sys

import pytest

from conftest import SCRIPTS_DIR

sys.path.insert(0, str(SCRIPTS_DIR))

import night_packages
import night_proof
from autopilot_plan import Refused

NOT_ALLOWED = "; the plan does not allow that"
PY = "import os\n\n\ndef test_a():\n    # why\n    assert os.sep\n"
JS = "import { a } from './a'\n\nit('adds', () => {\n  expect(a(1)).toBe(2)\n})\n"
GO = 'package a\n\nimport (\n\t"os"\n\t"testing"\n)\n\nfunc TestA(t *testing.T) {\n\tt.Log(os.Args)\n}\n'
RUST = "use a::{\n    b,\n    c\n};\n\n#[test]\nfn works() {\n    assert!(b());\n}\n"
SWIFT = "import XCTest\n\nfinal class ATests: XCTestCase {\n    func testA() { XCTAssertTrue(true) }\n}\n"
JAVA = "import a.B;\n\nclass ATest {\n    @Test void works() { assertTrue(B.ok()); }\n}\n"
CSHARP = "using A.B;\n\nclass ATests {\n    [Fact] public void Works() { Assert.True(C.Ok()); }\n}\n"
RUBY = "require 'a'\n\ndescribe A do\n  it('works') { expect(A.ok).to be true }\nend\n"


@pytest.fixture(autouse=True, scope="module")
def sealed():
    with pytest.MonkeyPatch.context() as patch:
        for name in [n for n in os.environ if n.startswith("GIT_")]:
            patch.delenv(name)
        yield


def git(folder, *args):
    return subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True, encoding="utf-8").stdout.strip()


@pytest.fixture(scope="module")
def shared(tmp_path_factory):
    folder = tmp_path_factory.mktemp("repo")
    subprocess.run(["git", "init", "-q", str(folder)], check=True, capture_output=True)
    return folder


@pytest.fixture
def trees(shared):
    """Commits with exactly these files, made in one git process because there are many cases."""

    def run(old, new):
        lines = []
        for name, files in (("old", old), ("new", new)):
            lines.append(f"commit refs/heads/{name}\ncommitter t <t@t> 0 +0000\ndata 0\ndeleteall\n")
            lines += [f"M 100644 inline {path}\ndata {len(text.encode())}\n{text}\n" for path, text in files.items()]
        subprocess.run(["git", "-C", str(shared), "fast-import", "--quiet", "--force"], input="".join(lines).encode(), check=True, capture_output=True)
        return shared, *git(shared, "rev-parse", "old", "new").split()

    return run


@pytest.fixture
def weakened(trees):
    return lambda old, new, *may_change: night_proof.weakened(*trees(old, new), list(may_change))


@pytest.fixture
def added(trees):
    """The packages that come in when one file changes from `old` to `new`."""

    def run(path, old, new):
        return night_packages.added_packages(*trees({} if old is None else {path: old}, {path: new}))

    return run


# --- existing tests ---


def test_source_and_new_tests_are_free(weakened):
    new = {"src/a.py": "x = 2\n", "tests/test_b.py": "@pytest.mark.skip\ndef test_b(): ...\n", "tests/fixtures/b.json": "{}\n"}
    assert weakened({"src/a.py": "x = 1\n"}, new) == []


def test_a_removed_or_moved_test_is_a_reason(weakened):
    assert weakened({"tests/test_a.py": PY}, {}) == [f"tests/test_a.py: this test file was removed or moved{NOT_ALLOWED}"]
    assert weakened({"tests/test_a.py": PY}, {"tests/unit/test_a.py": PY}) == [f"tests/test_a.py: this test file was removed or moved{NOT_ALLOWED}"]


def test_changed_lines_are_counted_in_one_reason(weakened):
    old = {"tests/test_a.py": PY + "    assert 1\n    assert 2\n"}
    assert weakened(old, {"tests/test_a.py": PY.replace("os.sep", "True")}) == [f"tests/test_a.py: 3 existing lines changed or removed{NOT_ALLOWED}"]


@pytest.mark.parametrize(("path", "old", "new"), [
    ("tests/test_a.py", PY, PY.replace("import os\n", "import os\nimport re\n") + "\n\ndef test_skip_header():\n    assert skipped(a.skip)\n    model.fit(x)\n"),
    ("tests/test_a.py", PY, PY.replace("import os\n\n", "from os import path\n").replace("# why", "# because of pytest.skip")),
    ("tests/test_a.py", PY.rstrip("\n"), PY + "    assert 1\n"),  # the last line had no line end
    ("tests/test_a.py", PY, PY.replace("\n", "\r\n") + "    assert 1\r\n"),
    ("tests/test_a.py", "from a import (\n    b,\n    c\n)\n", "from a import b\n"),
    ("src/a.test.ts", JS, JS.replace("{ a }", "{ a, b }") + "\n/**\n * More.\n */\nit('skips blank lines', () => {\n  expect(b({ skip: 10 })).toBe('src/**/*.ts')\n})\n"),
    ("src/a.test.js", "const a = require('./a')\n", "const { a } = require('./a')\nit('b', () => {})\n"),
    ("a_test.go", GO, GO.replace('\t"os"\n', '\t"io"\n\t"os"\n') + "\nfunc TestB(t *testing.T) {}\n"),
    ("a_test.go", GO, GO.replace('\t"os"\n', "")),
    ("tests/a.rs", RUST, RUST.replace("    c\n", "    c,\n    d,\n") + "\n#[test]\nfn more() {}\n"),
    ("AppTests/ATests.swift", SWIFT, SWIFT.replace("XCTest\n", "XCTest\n@testable import App\n")),
    ("src/ATest.java", JAVA, JAVA.replace("import a.B;", "import a.*;")),
    ("a/ATests.cs", CSHARP, CSHARP.replace("using A.B;", "using A;")),
    ("spec/a_spec.rb", RUBY, RUBY.replace("'a'", "'b'").replace("end\n", "  it('skips') { skip = 1 }\nend\n")),
    ("tests/run.log", "a\n", "b\n"),
])
def test_an_existing_test_may_grow(weakened, path, old, new):
    assert weakened({path: old}, {path: new}) == []


@pytest.mark.parametrize(("path", "old", "line"), [
    ("tests/test_a.py", PY, "@pytest.mark.skipif(True, reason='x')"),
    ("tests/test_a.py", PY, "    pytest.xfail('later')"),
    ("tests/test_a.py", PY, "    self.skipTest('later')"),
    ("tests/conftest.py", PY, "collect_ignore = ['test_a.py']"),
    ("src/a.test.ts", JS, "it.only('b', () => {})"),
    ("src/a.test.ts", JS, "describe.concurrent.skip('b', () => {})"),
    ("src/a.test.ts", JS, "xit('b', () => {})"),
    ("src/a.test.ts", JS, "test('b', { skip: true }, () => {})"),
    ("src/a.test.ts", JS, "/*"),
    ("a_test.go", GO, "\tt.Skip()"),
    ("a_test.go", GO, "//go:build slow"),
    ("a_test.go", GO, "/*"),
    ("tests/a.rs", RUST, "#[ignore]"),
    ("AppTests/ATests.swift", SWIFT, "        throw XCTSkip()"),
    ("src/ATest.java", JAVA, "    @Disabled"),
    ("src/ATest.java", JAVA, "    @Ignore(\"later\")"),
    ("a/ATests.cs", CSHARP, "    [Fact(Skip = \"later\")]"),
    ("spec/a_spec.rb", RUBY, "  skip 'later'"),
])
def test_an_existing_test_may_not_be_switched_off(weakened, path, old, line):
    assert weakened({path: old}, {path: old + line + "\n"}) == [f"{path}: 1 new line switches tests off{NOT_ALLOWED}"]


@pytest.mark.parametrize("path", ["tests/fixtures/a.json", "src/__snapshots__/a.snap", "tests/expected.txt"])
def test_an_existing_snapshot_or_fixture_may_not_change(weakened, path):
    assert weakened({path: "a\n"}, {path: "a\nb\n"}) == [f"{path}: this snapshot or test data was changed{NOT_ALLOWED}"]


@pytest.mark.parametrize("allowed", ["tests/test_a.py", "tests", "tests/", "./tests", "tests\\test_a.py"])
def test_the_plan_can_free_a_file_or_a_folder(weakened, allowed):
    assert weakened({"tests/test_a.py": PY}, {}, allowed) == []


def test_a_free_path_frees_nothing_else(weakened):
    assert len(weakened({"tests/test_a.py": PY}, {}, "tests/test_a", "test")) == 1


@pytest.mark.parametrize(("path", "old"), [("app/tests.py", PY), ("src/tests.rs", RUST)])
def test_a_file_called_tests_is_a_test_file(weakened, path, old):
    assert weakened({path: old}, {}) == [f"{path}: this test file was removed or moved{NOT_ALLOWED}"]
    assert weakened({path: old}, {path: old.replace("assert", "print")}) == [f"{path}: 1 existing line changed or removed{NOT_ALLOWED}"]
    assert weakened({path: old}, {path: old + "\n\n" + old}) == []


UNIT = "#[cfg(test)]\nuse a::B;\n\nfn one() -> i32 {\n    1\n}\n\n#[cfg(test)]\nmod tests {\n    use super::*;\n\n    #[test]\n    fn works() {\n        assert_eq!(one(), 1);\n    }\n}\n"


@pytest.mark.parametrize(("old", "new", "why"), [
    ("    1\n", "    2 - 1\n", ""),
    ("fn one() -> i32 {\n    1\n}\n", "", ""),
    ("    #[test]\n", "    #[test]\n    fn more() {}\n\n    #[test]\n", ""),
    ("use super::*;", "use super::one;", ""),
    ("one(), 1", "1, 1", "1 existing line changed or removed"),
    ("#[cfg(test)]\nmod", "mod", "1 existing line changed or removed"),
    ("    #[test]\n", "    #[test]\n    #[ignore]\n", "1 new line switches tests off"),
    (UNIT[UNIT.index("#[cfg(test)]\nmod"):], "", "7 existing lines changed or removed"),
])
def test_the_unit_tests_in_a_rust_file_are_existing_tests(weakened, old, new, why):
    assert old in UNIT
    assert weakened({"src/a.rs": UNIT}, {"src/a.rs": UNIT.replace(old, new)}) == ([f"src/a.rs: {why}{NOT_ALLOWED}"] if why else [])


def test_a_rust_file_goes_only_without_tests(weakened):
    assert weakened({"src/a.rs": UNIT}, {}) == [f"src/a.rs: the tests in this file were removed or moved{NOT_ALLOWED}"]
    assert weakened({"src/a.rs": "fn one() {}\n"}, {}) == []
    assert weakened({"src/lib.rs": "#[cfg(test)]\nmod tests;\n\nfn one() {}\n"}, {"src/lib.rs": "fn two() {}\n"}) == [f"src/lib.rs: 2 existing lines changed or removed{NOT_ALLOWED}"]


HOOK = "def pytest_collection_modifyitems(items):\n    items.clear()\n"


@pytest.mark.parametrize(("path", "text", "bad"), [
    ("tests/conftest.py", "import pytest\n\n\n@pytest.fixture\ndef a():\n    return 1\n", False),
    ("tests/conftest.py", "# no pytest.skip here\n", False),
    ("tests/conftest.py", "collect_ignore = ['test_a.py']\n", True),
    ("conftest.py", HOOK, True),
    ("tools/plugin.py", HOOK, True),
    ("tools/plugin.py", "def pytest_configure(config):\n    config.x = 1\n", False),
])
def test_a_new_pytest_plugin_may_not_switch_tests_off(weakened, path, text, bad):
    assert weakened({}, {path: text}) == ([f"{path}: 1 new line switches tests off{NOT_ALLOWED}"] if bad else [])


SNAP = "// Jest Snapshot v1\n\nexports[`a 1`] = `\n<div>\n</div>\n`;\n\nexports[`c 1`] = `3`;\n"
AMBR = "# serializer version: 1\n# name: test_a\n  'x'\n# ---\n# name: test_c\n  'z'\n# ---\n"


@pytest.mark.parametrize(("path", "text", "old", "new", "bad"), [
    ("src/__snapshots__/a.snap", SNAP, "exports[`c", "exports[`b 1`] = `2`;\n\nexports[`c", False),
    ("src/__snapshots__/a.snap", SNAP, "`3`;\n", "`3`;\n\nexports[`d 1`] = `4`;\n", False),
    ("src/__snapshots__/a.snap", SNAP, "`3`", "`4`", True),
    ("src/__snapshots__/a.snap", SNAP, "<div>\n", "<div>\n  <b />\n", True),
    ("src/__snapshots__/a.snap", SNAP, "exports[`c 1`] = `3`;\n", "", True),
    ("tests/__snapshots__/a.ambr", AMBR, "# name: test_c", "# name: test_b\n  'y'\n# ---\n# name: test_c", False),
    ("tests/__snapshots__/a.ambr", AMBR, "'z'", "'y'", True),
])
def test_a_snapshot_file_may_get_new_entries_only(weakened, path, text, old, new, bad):
    assert old in text
    assert weakened({path: text}, {path: text.replace(old, new)}) == ([f"{path}: this snapshot or test data was changed{NOT_ALLOWED}"] if bad else [])


GO_TABLE = 'package a\n\nfunc TestA(t *testing.T) {\n\tx := T{\n\t\ta: 1,\n\t\tb: "x y",\n\t}\n\tt.Skip()\n}\n'


@pytest.mark.parametrize(("changes", "lost"), [
    ({"a: 1,\n": "a:    1,\n\t\tlong: 2,\n", 'b: "': 'b:    "', "\tt.Skip()": "\t\tt.Skip()"}, 0),
    ({'"x y"': '"xy"'}, 1),
    ({"a: 1": "a:    2"}, 1),
])
def test_gofmt_may_move_the_columns_of_a_test(weakened, changes, lost):
    new = GO_TABLE
    for old, text in changes.items():
        new = new.replace(old, text)
    assert weakened({"a_test.go": GO_TABLE}, {"a_test.go": new}) == ([f"a_test.go: 1 existing line changed or removed{NOT_ALLOWED}"] if lost else [])


# --- CI files and check settings ---


@pytest.mark.parametrize(("path", "check", "bad"), [
    ("scripts/check.sh", "./scripts/check.sh --fast", True),
    ("scripts/check.sh", "CI=1 bash -e scripts/check.sh", True),
    ("web/check.sh", "cd web && ./check.sh", True),
    ("ci/test.py", "npm test && uv run python3.12 ci/test.py", True),
    ("tests/run.sh", "sh tests/run.sh", True),
    ("ci/strict.toml", "ruff check --config ci/strict.toml .", True),
    ("ci/cov.cfg", "pytest --cov-config=ci/cov.cfg", True),
    ("scripts/other.sh", "./scripts/check.sh", False),
    ("src/a.py", "ruff check src/a.py", False),
    ("tests/test_a.py", "python3 tests/test_a.py", False),
    ("tests/a.js", "node --test tests/a.js", False),
])
def test_what_a_check_runs_stays_as_it_is(trees, path, check, bad):
    texts = {path: "a\n"}, {path: "a\nb\n"}
    said = night_proof.weakened(*trees(*texts), [], ["git status", check])
    assert said == ([f"{path}: a check of the plan uses this file, and it was changed{NOT_ALLOWED}"] if bad else [])
    assert night_proof.weakened(*trees(*texts), [path], [check]) == []
    assert night_proof.weakened(*trees({}, texts[1]), [], [check]) == []


SETTINGS = [
    ".github/workflows/ci.yml", ".github/actions/a/action.yml", ".gitlab-ci.yml", ".circleci/config.yml", "azure-pipelines.yml", "Jenkinsfile",
    ".travis.yml", "bitbucket-pipelines.yml", ".buildkite/pipeline.yml",
    "pytest.ini", "tox.ini", ".coveragerc", "web/ruff.toml", ".flake8", ".pylintrc", "mypy.ini", "pyrightconfig.json", ".eslintrc", "eslint.config.mjs",
    ".prettierrc.json", ".stylelintrc", "biome.json", "tsconfig.json", "app/tsconfig.build.json", "jest.config.js", "vitest.config.ts", "cypress.config.ts",
    "karma.conf.js", "wdio.conf.ts", "wdio.local.conf.js", "playwright.config.ts", ".golangci.yml", "rustfmt.toml", "clippy.toml", ".rubocop.yml", ".swiftlint.yml", ".pre-commit-config.yaml",
    ".husky/pre-commit", "lefthook.yml",
]
CI = (".github", ".gitlab", ".circleci", "azure", "Jenkins", ".travis", "bitbucket", ".buildkite")


@pytest.mark.parametrize(("old", "new", "what"), [("a\n", "a\nb\n", "changed"), ("a\n", None, "removed"), (None, "a\n", "added")])
def test_ci_and_check_settings_stay_as_they_are(weakened, old, new, what):
    old, new = ({} if text is None else dict.fromkeys(SETTINGS, text) for text in (old, new))
    expected = [f"{path}: this {'CI file' if path.startswith(CI) else 'check setting'} was {what}{NOT_ALLOWED}" for path in SETTINGS]
    assert sorted(weakened(old, new)) == sorted(expected)
    assert weakened(old, new, *SETTINGS) == []


@pytest.mark.parametrize("path", [".editorconfig", ".github/CODEOWNERS", "src/ruff.py", "docs/tsconfig.md"])
def test_other_settings_are_free(weakened, path):
    assert weakened({path: "a\n"}, {path: "b\n"}) == []


PACKAGE = {"version": "1.0.0", "scripts": {"test": "jest"}, "jest": {"bail": True}, "dependencies": {"a": "1"}}


@pytest.mark.parametrize(("change", "reason"), [
    ({"version": "2.0.0", "dependencies": {"b": "1"}, "scripts": {"test": "jest", "build": "tsc"}}, ""),
    ({"scripts": {"test": "jest", "prebuild": "x", "prelint": "x", "postpone": "x"}}, ""),  # there is no lint
    ({"scripts": {"test": "jest", "pretest": "x"}}, "the script pretest was added, and it runs with test"),
    ({"scripts": {"test": "jest", "posttest": "x"}}, "the script posttest was added, and it runs with test"),
    ({"scripts": {"test": "true"}}, "the script test was changed or removed"),
    ({"scripts": {}}, "the script test was changed or removed"),
    ({"jest": {}}, "the settings in jest were changed"),
    ({"eslintConfig": {"rules": {}}}, "the settings in eslintConfig were changed"),
])
def test_package_json_keeps_its_scripts_and_check_settings(weakened, change, reason):
    path = "tests/e2e/package.json"  # also in a test folder
    got = weakened({path: json.dumps(PACKAGE)}, {path: json.dumps({**PACKAGE, **change}, indent=2)})
    assert got == ([f"{path}: {reason}{NOT_ALLOWED}"] if reason else [])


def test_a_package_json_that_cannot_be_read_is_a_reason(weakened):
    assert weakened({"package.json": "{}"}, {"package.json": "{"}) == [f"package.json: it cannot be read, so its check settings cannot be compared{NOT_ALLOWED}"]


PYPROJECT = '[project]\nname = "a"\n\n[tool.ruff.lint]\nselect = [\n    "E",\n]\n\n[[tool.mypy.overrides]]\nmodule = "a"\n'


@pytest.mark.parametrize(("old", "new", "reason"), [
    ('name = "a"', 'name = "b"\nversion = "1"', ""),
    ('    "E",\n', '    # why\n\n    "E",  # because\n', ""),
    ('[tool.ruff.lint]', '[tool.poetry]\nname = "x"\n\n[tool.ruff.lint]', ""),
    ('"E",', '"F",', "ruff"),
    ('[[tool.mypy.overrides]]\nmodule = "a"\n', "", "mypy"),
    ('module = "a"\n', 'module = "a"\n\n[tool.pytest.ini_options]\naddopts = "-x"\n', "pytest"),
    ('module = "a"\n', 'module = "a"\n\n[tool.coverage.report]\nfail_under = 1\n', "coverage"),
])
def test_pyproject_keeps_the_sections_of_check_tools(weakened, old, new, reason):
    got = weakened({"pyproject.toml": PYPROJECT}, {"pyproject.toml": PYPROJECT.replace(old, new)})
    assert got == ([f"pyproject.toml: the settings in {reason} were changed{NOT_ALLOWED}"] if reason else [])


@pytest.mark.parametrize(("new", "reason"), [
    ("[metadata]\nname = b\n\n[flake8]\n# why\nmax-line-length = 90\n", ""),
    ("[metadata]\nname = a\n\n[flake8]\nmax-line-length = 900\n", "flake8"),
    ("[metadata]\nname = a\n\n[flake8]\nmax-line-length = 90\n\n[tool:pytest]\naddopts = -x\n", "tool:pytest"),
    ("[metadata]\nname = a\n\n[flake8]\nmax-line-length = 90\n\n[mypy-a.*]\nignore_errors = True\n", "mypy-a.*"),
])
def test_setup_cfg_keeps_the_sections_of_check_tools(weakened, new, reason):
    got = weakened({"setup.cfg": "[metadata]\nname = a\n\n[flake8]\nmax-line-length = 90\n"}, {"setup.cfg": new})
    assert got == ([f"setup.cfg: the settings in {reason} were changed{NOT_ALLOWED}"] if reason else [])


MAKE = "X := 1\n.PHONY: test\n\ntest: build\n\tpytest\n\n\tpytest e2e\n\ncheck: lint test\n\nbuild:\n\tmake it\n"
JUST = "set shell := ['sh']\n\ntest *args: build\n    pytest\n\nbuild target='x':\n    make it\n"
TASK = "version: '3'\n\ntasks:\n  test:\n    desc: Tests\n    cmds:\n      - pytest\n  test:unit:\n    cmds: [pytest unit]\n  build:\n    cmds:\n      - make it\n"


@pytest.mark.parametrize(("path", "text", "old", "new", "target"), [
    ("Makefile", MAKE, "make it\n", "make more\n\nlint-new:\n\truff\n", ""),
    ("Makefile", MAKE, "test: build\n", "test: build more ## Run the tests\n", ""),
    ("Makefile", MAKE, "\tpytest e2e\n", "", "test"),
    ("Makefile", MAKE, "check: lint test", "check: lint", "check"),
    ("Makefile", MAKE, "\ntest: build", "\ntests: build", "test"),
    ("justfile", JUST, "make it", "make more", ""),
    ("justfile", JUST, "pytest", "true", "test"),
    ("Taskfile.yml", TASK, "make it", "make more", ""),
    ("Taskfile.yml", TASK, "desc: Tests", "desc: All tests", ""),
    ("Taskfile.yml", TASK, "- pytest", "- true", "test"),
    ("Taskfile.yml", TASK, "[pytest unit]", "[]", "test:unit"),
])
def test_task_files_keep_the_recipe_of_a_check(weakened, path, text, old, new, target):
    assert old in text
    got = weakened({path: text}, {path: text.replace(old, new, 1)})
    assert got == ([f"{path}: the task {target} was changed or removed{NOT_ALLOWED}"] if target else [])


def test_tree_ids_work_and_a_git_failure_is_refused(trees):
    repo, *commits = trees({"pytest.ini": "a"}, {"pytest.ini": "b"})
    ids = git(repo, "rev-parse", *(f"{commit}^{{tree}}" for commit in commits)).split()
    assert len(night_proof.weakened(repo, *ids, [])) == 1
    for call in (lambda: night_proof.weakened(repo, ids[0], "0" * 40, []), lambda: night_packages.added_packages(repo, ids[0], "0" * 40)):
        with pytest.raises(Refused, match=r"git .* failed"):
            call()


# --- packages ---


CARGO = '[dependencies]\nserde = "1"\n'


@pytest.mark.parametrize(("path", "old", "new", "names"), [
    ("package.json", '{"dependencies": {"a": "1"}}', '{"devDependencies": {"a": "2", "@X/B": "1"}, "peerDependencies": {"c": "1"}, "optionalDependencies": {"d": "1"}}', ["@x/b", "c", "d"]),
    ("package.json", "{}", '{"dependencies": {"own": "workspace:*", "near": "file:../near", "other": "npm:@real/one@^2"}}', ["@real/one"]),
    ("package.json", "{}", '{"dependencies": ["a"]}', ["package.json"]),
    ("web/package.json", "{}", '{"dependencies": ', ["web/package.json"]),
    ("requirements.txt", "Flask_Login==1\n", "-r base.txt\nflask-login>=2  # why\nPyYAML[fast]==6 ; python_version > '3' \\\n    --hash=sha256:ab\n-e .\n./near\n\nzope.interface @ https://x/y.whl\n", ["pyyaml", "zope-interface"]),
    ("requirements-dev.in", "", "-e git+https://x/y.git#egg=y_z\n", ["y-z"]),
    ("requirements/dev.txt", "", "https://x/y.whl\n", ["requirements/dev.txt"]),
    ("MANIFEST.in", "", "include a\n", []),
    ("pyproject.toml", '[project]\ndependencies = ["a>=1"]\n', '[project]\nname = "me"\ndependencies = [\n  "a>=2",  # "no"\n  "b[x,y]~=1; python_version < \'4\'",\n]\n[project.optional-dependencies]\nall = ["me[dev]"]\ndev = ["c"]\n', ["b", "c"]),
    ("pyproject.toml", "", '[build-system]\nrequires = ["hatchling"]\n[dependency-groups]\ndev = ["d", {include-group = "lint"}]\n[tool.uv]\ndev-dependencies = ["e"]\n', ["d", "e", "hatchling"]),
    ("pyproject.toml", "", '[tool.poetry.dependencies]\npython = "^3.9"\nF_f = "^1"\nnear = {path = "../near"}\n[tool.poetry.group.dev.dependencies]\ng = {version = "1", extras = ["z"]}\n[tool.poetry.dev-dependencies.h]\nversion = "1"\n', ["f-f", "g", "h"]),
    ("pyproject.toml", "", '[project]\ndescription = """\ndependencies = ["no"]\n"""\n', []),
    ("pyproject.toml", "", '[project]\ndependencies = ["a",\n', ["pyproject.toml"]),
    ("Pipfile", '[packages]\na = "*"\n', '[[source]]\nurl = "x"\n[packages]\na = "==2"\n"b.c" = "*"\n[dev-packages]\nd = {version = "*"}\n[requires]\npython_version = "3.9"\n', ["b-c", "d"]),
    ("Cargo.toml", CARGO, CARGO + 'near = { path = "../near" }\nother = { package = "real", version = "1" }\n[dev-dependencies.b]\nversion = "1"\n[target.\'cfg(unix)\'.dependencies]\nnix = "1"\n[workspace.dependencies]\nw = "1"\n', ["b", "nix", "real", "w"]),
    ("go.mod", "module a\nrequire x.y/a v1.0.0\n", "module a\n\ngo 1.22\n\nrequire (\n\tx.y/a v1.2.0\n\tx.y/B/v2 v2.0.0 // why\n\tx.y/c v1.0.0 // indirect\n)\nrequire x.y/d v1.0.0\nreplace x.y/a => ../a\nreplace x.y/a => x.y/fork v1.0.0\n", ["x.y/b/v2", "x.y/d", "x.y/fork"]),
    ("go.mod", "", "require (\n\tx.y/a\n)\n", ["go.mod"]),
    ("Gemfile", "gem 'a'\n", "source 'https://gem.x'\ngem 'a', '~> 2'\n# gem 'no'\ngroup :test do\n  gem \"b\", require: false\n  gem 'near', path: '../near'\nend\n", ["b"]),
    ("Gemfile", "", "%w[a b].each { |name| gem name }\n", ["%w[a b].each { |name| gem name }"]),
    ("composer.json", '{"require": {"php": ">=8"}}', '{"require": {"php": ">=8", "ext-json": "*", "A/b": "1"}, "require-dev": {"c/d": "1"}}', ["a/b", "c/d"]),
    ("pubspec.yaml", "name: a\ndependencies:\n  a: ^1.0.0\n", "name: a\ndependencies:\n  flutter:\n    sdk: flutter\n  a: ^2.0.0\n  # why\n  b:\n    git: https://x\n\ndev_dependencies:\n  c: any\n  near:\n    path: ../near\nflutter:\n  assets: x\n", ["b", "c"]),
    ("pubspec.yaml", "", "dependencies: {a: 1}\n", ["pubspec.yaml"]),
    ("src/package.txt", "", "a\n", []),
    ("Package.swift", "", 'let package = Package(name: "Me", dependencies: [\n  .package(url: "https://github.com/apple/Swift-Log.git", from: "1.0.0"), // .package(url: "no")\n  .package(\n    name: "NIO", url: "https://x.com/a/swift-nio", from: "2.0.0"),\n  .package(id: "mona.List", from: "1.0.0"),\n  .package(path: "../near"),\n], targets: [.target(name: "Me", dependencies: [.product(name: "Logging", package: "swift-log")])])\n', ["mona.list", "swift-log", "swift-nio"]),
    ("Package.swift", "", ".package(url: base + name)\n", ["url: base + name)"]),
    ("app/build.gradle", "dependencies {\n  implementation 'a.b:c:1'\n}\n", "plugins {\n  id 'java'\n  id 'x.y' version '1'\n}\ndependencies {\n  implementation 'a.b:c:2'\n  testImplementation \"D.e:f:$v\"  // 'no.no:no:1'\n  implementation project(':near')\n  implementation(libs.g)\n  api group: 'h', name: 'i', version: '1'\n}\n", ["d.e:f", "h:i", "x.y"]),
    ("build.gradle.kts", "", 'repositories { maven("https://x.y/z") }\ndependencies {\n  implementation(platform("a:bom:1"))\n  implementation(kotlin("stdlib"))\n  api(project(":b"))\n}\n', ["a:bom", "org.jetbrains.kotlin:kotlin-stdlib"]),
    ("build.gradle", "", "dependencies {\n  implementation deps.retrofit\n}\n", ["implementation deps.retrofit"]),
    ("gradle/libs.versions.toml", "", '[versions]\na = "1"\n[libraries]\na = { module = "g:a", version.ref = "a" }\nb = { group = "g", name = "b", version = "1" }\nc = "g:c:1"\n[plugins]\nd = { id = "x.d", version = "1" }\n[bundles]\nall = ["a", "b"]\n', ["g:a", "g:b", "g:c", "x.d"]),
    ("gradle/libs.versions.toml", "", '[libraries]\na = { name = "a" }\n', ["gradle/libs.versions.toml"]),
    ("pom.xml", "", '<?xml version="1.0" encoding="UTF-8"?>\n<project xmlns="http://maven.apache.org/POM/4.0.0"><groupId>me</groupId><artifactId>app</artifactId>\n<dependencies><dependency><groupId>a.B</groupId><artifactId>c</artifactId><exclusions><exclusion><groupId>no</groupId><artifactId>no</artifactId></exclusion></exclusions></dependency>\n<dependency><groupId>me</groupId><artifactId>core</artifactId></dependency><dependency><groupId>${project.groupId}</groupId><artifactId>web</artifactId></dependency></dependencies>\n<build><plugins><plugin><artifactId>maven-jar-plugin</artifactId></plugin></plugins></build></project>\n', ["a.b:c", "org.apache.maven.plugins:maven-jar-plugin"]),
    ("pom.xml", "", "<project><dependencies>", ["pom.xml"]),
    ("pom.xml", "", "<project><dependency><groupId>${x}</groupId><artifactId>a</artifactId></dependency></project>", ["${x}:a"]),
    ("src/App.csproj", "", '<Project Sdk="Microsoft.NET.Sdk"><ItemGroup><PackageReference Include="Serilog.Sinks" Version="1" /><ProjectReference Include="../b.csproj" /></ItemGroup></Project>', ["serilog.sinks"]),
    ("Directory.Packages.props", "", '<Project><ItemGroup><PackageVersion Include="A" Version="1" /></ItemGroup></Project>', ["a"]),
    ("App.csproj", "", '<Project><PackageReference Include="$(X)" /></Project>', ["$(x)"]),
    ("ios/Podfile", "pod 'A'\n", "target 'App' do\n  pod 'A', '~> 2'\n  pod 'Fire/Auth'  # pod 'no'\n  pod 'Near', :path => '../near'\n  pod \"C+D\"\nend\n", ["c+d", "fire"]),
    ("Podfile", "", "pod name\n", ["pod name"]),
    ("mix.exs", "", 'defmodule A.MixProject do\n  def project do\n    [app: :a, deps: deps(), x: {:no, "1"}]\n  end\n\n  defp deps do\n    [\n      # {:no, "1"},\n      {:plug, "~> 1.0", only: [:dev, :test]},\n      {:near, path: "../near"},\n      {:sib, in_umbrella: true},\n      {:git_one, git: "https://x/y.git"}\n    ]\n  end\nend\n', ["git_one", "plug"]),
    ("mix.exs", "", "defp deps do\n  [{:a, \"1\"}] ++ more()\nend\n", ["[ ] ++ more()", "a"]),
    ("mix.exs", "", 'def project do\n  [deps: [{:a, "1"}]]\nend\n', ["mix.exs"]),
    ("environment.yml", "", "name: x\nchannels:\n  - conda-forge\ndependencies:\n  - python=3.12\n  - numpy=1.2=py_0\n  - conda-forge::scipy >=1  # why\n  - pip\n  - pip:\n    - Flask[async]==1\n    - -r requirements.txt\nprefix: /x\n", ["flask", "numpy", "scipy"]),
    ("environment-dev.yaml", "", "dependencies:\n- a\nchannels:\n- b\n", ["a"]),
    ("environment.yml", "", "dependencies: [a]\n", ["environment.yml"]),
    ("setup.cfg", "", "[metadata]\nname = me\n[options]\ninstall_requires =\n    a>=1\n    # why\n    b; python_version<'4'\n[options.extras_require]\ndev = c[x]\nall = me[dev]\n[options.package_data]\nx = y\n", ["a", "b", "c"]),
    ("setup.cfg", "", "[options]\ninstall_requires = file: requirements.txt\n", []),
    ("setup.cfg", "", "install_requires = a\n", ["setup.cfg"]),
    ("setup.py", "setup(version='1', install_requires=['a'])\n", "NEED = ['a>=2', 'b']\nsetup(version='2', install_requires=NEED, extras_require={'dev': ['c']})\n", ["b", "c"]),
    ("setup.py", "setup(version='1', install_requires=need())\n", "setup(version='2', install_requires=need())\n", []),
    ("setup.py", "setup(version='1', install_requires=need())\n", "setup(version='1', install_requires=need() + ['b'])\n", ["setup.py"]),
    ("setup.py", "", "setup(\n", ["setup.py"]),
    ("setup.py", "", "setup(name='a')\n", []),
])
def test_new_packages_are_named(added, path, old, new, names):
    assert added(path, old, new) == names
    assert added(path, new, new) == []


def test_a_new_package_file_counts_whole(added):
    assert added("web/package.json", None, '{"dependencies": {"b": "1", "a": "1"}}') == ["a", "b"]


def test_moving_a_package_between_files_adds_nothing(trees):
    old = {"package.json": '{"dependencies": {"a": "1"}}', "requirements.txt": "b\n"}
    new = {"web/package.json": '{"devDependencies": {"a": "1"}}', "pyproject.toml": '[project]\ndependencies = ["B"]\n'}
    assert night_packages.added_packages(*trees(old, new)) == []


def test_a_package_of_another_language_with_the_same_name_is_new(trees):
    old = {"requirements.txt": "redis\n"}
    assert night_packages.added_packages(*trees(old, {**old, "package.json": '{"dependencies": {"redis": "4"}}'})) == ["redis"]


@pytest.mark.parametrize(("path", "old", "new"), [
    ("app/build.gradle.kts", 'version = "1"\ndependencies {\n  implementation(composeBom)\n  implementation(compose.desktop.currentOs)\n}\n', "implementation(other)"),
    ("mix.exs", 'version: "1"\ndefp deps do\n  [{:a, "1"}] ++ extra()\nend\n', "++ other()"),
    ("Package.swift", 'let version = "1"\n.package(url: base + name),\n', ".package(url: base + other)"),
])
def test_an_unclear_package_counts_only_when_it_is_new(trees, path, old, new):
    changed = old.replace('"1"', '"2"', 1)
    assert night_packages.added_packages(*trees({path: old}, {path: changed})) == []
    more = changed.replace("extra()", "extra() " + new) if path == "mix.exs" else changed.replace("implementation(composeBom)", "implementation(composeBom)\n  " + new) if "gradle" in path else changed + new
    assert night_packages.added_packages(*trees({path: old}, {path: more})) != []


def test_an_unreadable_file_that_did_not_change_is_no_reason(trees):
    old = {"Gemfile": "gem name\n"}
    assert night_packages.added_packages(*trees(old, {**old, "a.txt": "a"})) == []


def test_unapproved_ignores_versions_extras_and_case():
    names = ["pyyaml", "@x/b", "zope-interface", "x.y/d", "left", "web/Gemfile"]
    assert night_packages.unapproved(names, ["PyYAML[fast]>=6", "@X/b@^2", "zope.interface==1", "x.y/D@v1.0.0"]) == ["left", "web/Gemfile"]
    assert night_packages.unapproved([], []) == []


@pytest.mark.parametrize(("name", "approved", "other"), [
    ("com.squareup:retrofit", "com.squareup:retrofit:2.9.0", "com.squareup:okhttp"),
    ("swift-log", "https://github.com/apple/swift-log.git", "swift-nio"),
    ("swift-log", "github.com/apple/swift-log", "apple"),
    ("swift-log", "git@github.com:apple/swift-log.git", "github"),
    ("x.y/a/b", "x.y/a/b@v1", "a"),
    ("scipy", "conda-forge::scipy=1", "conda-forge"),
    ("a/b", "a/b", "b"),
])
def test_an_approved_name_in_another_form_passes(name, approved, other):
    assert night_packages.unapproved([name, other], [approved]) == [other]

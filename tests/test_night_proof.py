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


# --- CI files and check settings ---


SETTINGS = [
    ".github/workflows/ci.yml", ".github/actions/a/action.yml", ".gitlab-ci.yml", ".circleci/config.yml", "azure-pipelines.yml", "Jenkinsfile",
    ".travis.yml", "bitbucket-pipelines.yml", ".buildkite/pipeline.yml",
    "pytest.ini", "tox.ini", ".coveragerc", "web/ruff.toml", ".flake8", ".pylintrc", "mypy.ini", "pyrightconfig.json", ".eslintrc", "eslint.config.mjs",
    ".prettierrc.json", ".stylelintrc", "biome.json", "tsconfig.json", "app/tsconfig.build.json", "jest.config.js", "vitest.config.ts", "cypress.config.ts",
    "karma.conf.js", "playwright.config.ts", ".golangci.yml", "rustfmt.toml", "clippy.toml", ".rubocop.yml", ".swiftlint.yml", ".pre-commit-config.yaml",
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
    ("Gemfile", "", "%w[a b].each { |name| gem name }\n", ["Gemfile"]),
    ("composer.json", '{"require": {"php": ">=8"}}', '{"require": {"php": ">=8", "ext-json": "*", "A/b": "1"}, "require-dev": {"c/d": "1"}}', ["a/b", "c/d"]),
    ("pubspec.yaml", "name: a\ndependencies:\n  a: ^1.0.0\n", "name: a\ndependencies:\n  flutter:\n    sdk: flutter\n  a: ^2.0.0\n  # why\n  b:\n    git: https://x\n\ndev_dependencies:\n  c: any\n  near:\n    path: ../near\nflutter:\n  assets: x\n", ["b", "c"]),
    ("pubspec.yaml", "", "dependencies: {a: 1}\n", ["pubspec.yaml"]),
    ("src/package.txt", "", "a\n", []),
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


def test_an_unreadable_file_that_did_not_change_is_no_reason(trees):
    old = {"Gemfile": "gem name\n"}
    assert night_packages.added_packages(*trees(old, {**old, "a.txt": "a"})) == []


def test_unapproved_ignores_versions_extras_and_case():
    names = ["pyyaml", "@x/b", "zope-interface", "x.y/d", "left", "web/Gemfile"]
    assert night_packages.unapproved(names, ["PyYAML[fast]>=6", "@X/b@^2", "zope.interface==1", "x.y/D@v1.0.0"]) == ["left", "web/Gemfile"]
    assert night_packages.unapproved([], []) == []

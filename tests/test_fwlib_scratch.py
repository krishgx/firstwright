"""fwlib scratch-path helpers added for the guard: temp roots, scratchpad layouts, loose scratch."""

import json
import os
import tempfile

import pytest

from conftest import REPO_ROOT, SCRIPTS_DIR

SID = "0c4a5d64-1111-2222-3333-444455556666"


def test_scratch_roots_cover_python_temp_folders_but_never_the_current_folder(probe):
    body = "print(json.dumps(fwlib.scratch_roots()))\n"
    roots = probe(body, cwd=REPO_ROOT).json
    assert os.path.realpath(tempfile.gettempdir()) in roots
    if os.name == "posix" and os.path.isdir("/tmp"):
        assert os.path.realpath("/tmp") in roots  # shared temp, even when TMPDIR is elsewhere
    assert all(os.path.realpath(r) != os.path.realpath(REPO_ROOT) for r in roots)


def test_scratch_roots_never_include_a_filesystem_root(probe):
    anchor = os.path.abspath(os.sep)
    body = "print(json.dumps(fwlib.scratch_roots()))\n"
    roots = probe(body, env={"TMP": anchor, "TEMP": anchor}).json
    assert roots and all(os.path.dirname(r) != r for r in roots)


ROOTS = ["/private/tmp", "/tmp", r"C:\Users\me\AppData\Local\Temp", r"C:\Temp"]


@pytest.mark.parametrize(
    "path,session,expected",
    [
        (f"/private/tmp/claude-501/-Users-x-proj/{SID}/scratchpad/f.txt", SID, True),
        # The claude folder must sit directly in a scratch root.
        (f"/Users/me/claude-501/-Users-x-proj/{SID}/scratchpad/f.txt", SID, False),
        ("/Users/me/claude/s/123456789012/scratchpad/f.txt", None, False),
        ("/tmp/deeper/claude/s/123456789012/scratchpad/f.txt", None, False),
        (r"D:\claude\s\123456789012\scratchpad\f.txt", None, False),
        (f"/private/tmp/claude-501/-Users-x-proj/{SID}/scratchpad/f.txt", "other", False),
        (f"/private/tmp/claude-501/-Users-x-proj/{SID}/scratchpad/f.txt", None, False),
        (f"/x/notclaude/-Users-x-proj/{SID}/scratchpad/f.txt", SID, False),
        (rf"C:\Users\me\AppData\Local\Temp\claude\C--proj\{SID}\scratchpad\f.txt", SID, True),
        ("/tmp/claude/s/123456789012/scratchpad/f.txt", None, True),
        ("/tmp/claude-1000/s/123456789012/scratchpad", SID, True),
        (r"C:\Temp\claude\s\123456789012\scratchpad\f.txt", None, True),
        ("/tmp/claude/s/12345678901/scratchpad/f.txt", None, False),
        ("/tmp/claude/s/1234567890123/scratchpad/f.txt", None, False),
        ("/tmp/claude/x/123456789012/scratchpad/f.txt", None, False),
        ("/tmp/other/s/123456789012/scratchpad/f.txt", None, False),
        ("/tmp/claude/s/123456789012/notes/f.txt", None, False),
    ],
)
def test_session_scratchpad_layouts(probe, path, session, expected):
    body = f"print(json.dumps(fwlib.is_session_scratchpad({path!r}, {session!r}, {ROOTS!r})))\n"
    assert probe(body).json is expected


def test_session_scratchpads_default_to_the_real_scratch_roots(probe):
    temp = tempfile.gettempdir()
    inside = os.path.join(temp, "claude", "s", "123456789012", "scratchpad", "f.txt")
    outside = os.path.join(os.path.abspath(os.sep), "nowhere", "claude", "s", "123456789012", "scratchpad", "f")
    body = f"print(json.dumps([fwlib.is_session_scratchpad(p, None) for p in {[inside, outside]!r}]))\n"
    assert probe(body).json == [True, False]


@pytest.mark.skipif(os.name == "nt", reason="symlinks need extra rights on Windows")
def test_a_link_in_scratch_to_elsewhere_is_not_scratch(probe, tmp_path):
    (tmp_path / "link").symlink_to(REPO_ROOT, target_is_directory=True)
    paths = [str(tmp_path / "link" / "a.py"), str(tmp_path / "plain.txt")]
    body = f"print(json.dumps([fwlib.is_scratch_path(p) for p in {paths!r}]))\n"
    assert probe(body).json == [False, True]


def test_read_input_decodes_utf8_whatever_the_console_encoding(probe):
    body = "print(json.dumps(fwlib.read_input()))\n"
    data = {"agent_type": "firstwright:surgeon-reviewer", "tool_input": {"content": "あ"}}
    stdin = json.dumps(data, ensure_ascii=False)
    assert probe(body, stdin=stdin, env={"PYTHONIOENCODING": "cp1252:replace"}).json == data


def test_loose_scratch_is_absolute_scratch_outside_git_work_trees(probe, tmp_path):
    loose = tmp_path / "loose" / "a.txt"
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    paths = {
        "loose": str(loose),
        "in_repo": str(repo / "src" / "a.txt"),
        "relative": "a.txt",
        "project": str(REPO_ROOT / "src" / "a.py"),
    }
    body = (
        f"paths = {paths!r}\n"
        "print(json.dumps({k: fwlib.is_loose_scratch(v) for k, v in paths.items()}))\n"
    )
    # Run from inside temp, so a relative path would resolve into scratch if it were trusted.
    assert probe(body, cwd=tmp_path).json == {
        "loose": True,
        "in_repo": False,
        "relative": False,
        "project": False,
    }


def test_git_root_is_the_nearest_folder_holding_git(probe, tmp_path):
    outer = tmp_path / "outer"
    inner = outer / "pkg" / "inner"
    (outer / ".git").mkdir(parents=True)
    (inner / ".git").mkdir(parents=True)
    body = (
        f"print(json.dumps([fwlib.git_root({str(inner / 'a.py')!r}),"
        f" fwlib.git_root({str(outer / 'pkg' / 'b.py')!r}), fwlib.git_root({str(tmp_path / 'c')!r})]))\n"
    )
    assert probe(body).json == [
        os.path.realpath(inner),
        os.path.realpath(outer),
        None,
    ]


NATIVE = ["/tmp", "/tmp/a/b.txt", "/c/Users/me/x", "/D", "/usr/bin/git", "//server/share", r"C:\x", "rel/a"]


@pytest.mark.skipif(os.name == "nt", reason="Windows maps Git Bash paths")
def test_native_path_keeps_paths_unchanged_off_windows(probe):
    body = f"print(json.dumps([fwlib.native_path(p) for p in {NATIVE!r}]))\n"
    assert probe(body).json == NATIVE


def test_native_path_maps_git_bash_paths_on_windows(run_script, tmp_path):
    """Simulated with ntpath, the way Python's os.path behaves on Windows."""
    script = tmp_path / "winsim.py"
    script.write_text(
        "import json, ntpath, os, sys, tempfile\n"
        "os.path = ntpath\n"
        "sys.modules['os.path'] = ntpath\n"
        f"sys.path.insert(0, {str(SCRIPTS_DIR)!r})\n"
        "import fwlib\n"
        f"print(json.dumps([tempfile.gettempdir()] + [fwlib.native_path(p) for p in {NATIVE!r}]))\n"
    )
    result = run_script(script)
    assert result.code == 0, result.stderr
    temp, *mapped = result.json
    assert mapped == [
        temp,
        temp + "\\a\\b.txt",
        "C:\\Users\\me\\x",
        "D:\\",
        "/usr/bin/git",
        "//server/share",
        r"C:\x",
        "rel/a",
    ]

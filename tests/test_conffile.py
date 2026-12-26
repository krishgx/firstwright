"""The small reader behind fleet.conf: values with line numbers, problems instead of exceptions."""

import os
import signal
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from conftest import SCRIPTS_DIR

sys.path.insert(0, str(SCRIPTS_DIR))

import conffile


@pytest.fixture
def read(tmp_path):
    def run(content):
        path = tmp_path / "some.conf"
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return conffile.read(path)

    return run


def values(sections):
    return {name: {key: entry.value for key, entry in keys.items()} for name, keys in sections.items()}


def test_values_come_with_their_line_numbers(read):
    sections, problems = read("# top\n\n[One]\nKey = some value\n; note\nother=2\n[two]\n")
    assert values(sections) == {"one": {"key": "some value", "other": "2"}, "two": {}}
    assert [entry.line for entry in sections["one"].values()] == [4, 6]
    assert problems == []


def test_a_comment_after_a_value_needs_a_space_before_it(read):
    sections, problems = read("[a] # section\nx = 1 # note\ny = c#sharp\nz = # nothing\nw = a = b ; c\n")
    assert values(sections) == {"a": {"x": "1", "y": "c#sharp", "z": "", "w": "a = b ; c"}}
    assert problems == []


@pytest.mark.parametrize("ending", ["\n", "\r\n", "\r"])
@pytest.mark.parametrize("bom", [b"", b"\xef\xbb\xbf"])
def test_bom_and_any_line_ending(read, ending, bom):
    sections, problems = read(bom + ending.join(["[a]", "x = café", "", "y = 2"]).encode("utf-8"))
    assert values(sections) == {"a": {"x": "café", "y": "2"}}
    assert sections["a"]["y"].line == 4
    assert problems == []


def test_repeated_sections_add_up_and_the_last_repeated_key_wins(read):
    sections, [problem] = read("[a]\nx = 1\n[b]\n[A]\ny = 2\nX = 3\n")
    assert values(sections) == {"a": {"x": "3", "y": "2"}, "b": {}}
    assert (problem.line, problem.section, problem.key) == (6, "a", "x")
    assert "line 2" in problem.text


def test_a_broken_line_costs_only_itself(read):
    sections, problems = read("early = 1\n[a]\nx = 1\ndeveloper: claude\n= 2\ny = 2\n")
    assert values(sections) == {"a": {"x": "1", "y": "2"}}
    assert [(p.line, p.section, p.key) for p in problems] == [(1, "", "early"), (4, "a", "developer"), (5, "a", "")]


def test_lines_under_a_broken_section_name_do_not_join_the_section_above(read):
    sections, [problem] = read("[a]\nx = 1\n[b\nx = 2\n[c]\nx = 3\n")
    assert values(sections) == {"a": {"x": "1"}, "c": {"x": "3"}}
    assert problem.line == 3


def test_a_missing_file_is_empty_and_no_problem(tmp_path):
    assert conffile.read(tmp_path / "nope.conf") == ({}, [])
    (tmp_path / "file").write_text("")
    assert conffile.read(tmp_path / "file" / "nope.conf") == ({}, [])


@pytest.mark.parametrize("content", [b"[a]\nx = caf\xe9\n", b"[a]\nx = \x00\x01\n", "[a]\nx = 1\n".encode("utf-16")])
def test_a_file_that_is_not_utf8_text_is_one_problem(read, content):
    sections, [problem] = read(content)
    assert sections == {}
    assert problem.line == 0 and "UTF-8" in problem.text


def test_a_file_that_cannot_be_opened_is_one_problem(tmp_path):
    sections, [problem] = conffile.read(tmp_path)
    assert sections == {}
    assert problem.line == 0 and "could not be read" in problem.text


@pytest.fixture
def no_stall():
    """Stop a read that never ends."""

    def stop(*_args):
        raise AssertionError("the read did not end")

    before = signal.signal(signal.SIGALRM, stop)
    signal.setitimer(signal.ITIMER_REAL, 1)
    yield
    signal.setitimer(signal.ITIMER_REAL, 0)
    signal.signal(signal.SIGALRM, before)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs FIFOs and devices")
@pytest.mark.parametrize("kind", ["device", "fifo", "link to fifo"])
def test_only_a_regular_file_is_read(tmp_path, no_stall, kind):
    path = tmp_path / "some.conf"
    if kind == "device":
        path.symlink_to("/dev/zero")
    elif kind == "fifo":
        os.mkfifo(path)
    else:
        os.mkfifo(tmp_path / "pipe")
        path.symlink_to(tmp_path / "pipe")
    sections, [problem] = conffile.read(path)
    assert sections == {}
    assert problem.line == 0 and "is not a regular file" in problem.text
    with pytest.raises(ValueError, match="regular file"):
        conffile.save(path, {("a", "x"): "1"})


def test_a_file_over_64_kb_is_one_problem(read):
    start = "[a]\nx = 1\n#"
    assert values(read(start.ljust(65536, "x"))[0]) == {"a": {"x": "1"}}
    sections, [problem] = read(start.ljust(65537, "x"))
    assert sections == {}
    assert problem.line == 0 and "64 KB" in problem.text


# --- writing ---------------------------------------------------------------------


@pytest.fixture
def save(tmp_path):
    """Save changes over some content: returns the new content."""

    def run(content, changes, **kwargs):
        path = tmp_path / "some.conf"
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        before = path.read_bytes()
        assert conffile.save(path, changes, **kwargs) is (path.read_bytes() != before)
        return path.read_bytes() if isinstance(content, bytes) else path.read_bytes().decode("utf-8")

    return run


def test_a_new_value_keeps_everything_around_it(save):
    text = "# top\n\n[One]\n  Key   =  old   # why\n; note\nother=2\n\n\n[two]\nkey = x\n"
    assert save(text, {("one", "key"): "new"}) == text.replace("old", "new")
    assert save(text, {("one", "other"): "3 4"}) == text.replace("other=2", "other=3 4")
    assert save(text, {("one", "key"): "old"}) == text


def test_an_empty_value_unsets_and_keeps_the_line_with_its_comment(save):
    assert save("[a]\nx = 1  # why\ny = 2\n", {("a", "x"): ""}) == "[a]\nx =  # why\ny = 2\n"
    assert save("[a]\nx =  # why\ny =\n", {("a", "x"): "1", ("a", "y"): "2"}) == "[a]\nx = 1  # why\ny = 2\n"
    assert save("[a]\n", {("a", "x"): "", ("b", "y"): ""}) == "[a]\n"


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("", "[a]\nx = 1\n"),
        ("[a]\n", "[a]\nx = 1\n"),
        ("[a]\n# about a\n\n# about b\n[b]\n", "[a]\n# about a\nx = 1\n\n# about b\n[b]\n"),
        ("[a]\ny = 2\n\n# about b\n[b]\nx = 3\n", "[a]\ny = 2\nx = 1\n\n# about b\n[b]\nx = 3\n"),
        ("[a]\ny = 2", "[a]\ny = 2\nx = 1\n"),
        ("[b]\ny = 2", "[b]\ny = 2\n\n[a]\nx = 1\n"),
        ("[b]\ny = 2\n\n", "[b]\ny = 2\n\n[a]\nx = 1\n"),
        ("[a\nx = 3\n", "[a\nx = 3\n\n[a]\nx = 1\n"),
        ("[a]\nx = 3\n[a]\nx = 4\n", "[a]\nx = 3\n[a]\nx = 1\n"),
    ],
)
def test_where_a_value_goes(save, before, after):
    assert save(before, {("a", "x"): "1"}) == after


@pytest.mark.parametrize("ending", [b"\n", b"\r\n", b"\r"])
@pytest.mark.parametrize("bom", [b"", b"\xef\xbb\xbf"])
def test_line_endings_and_bom_stay(save, ending, bom):
    before = bom + ending.join([b"[a]", b"x = 1 # caf\xc3\xa9", b"", b"[b]", b"z = 1", b""])
    after = bom + ending.join([b"[a]", b"x = 2 # caf\xc3\xa9", b"y = 3", b"", b"[b]", b"z = 1", b"", b"[c]", b"w = 4", b""])
    assert save(before, {("a", "x"): "2", ("a", "y"): "3", ("c", "w"): "4"}) == after


@pytest.mark.parametrize("value", ["two\nlines", "two\rlines", "run # fast", "run\t#fast", "# all", " spaces ", "nul\0"])
def test_a_value_the_format_cannot_hold_is_refused(tmp_path, value):
    path = tmp_path / "some.conf"
    path.write_text("[a]\nx = 1\n")
    with pytest.raises(ValueError, match="'y'"):
        conffile.save(path, {("a", "x"): "2", ("a", "y"): value})
    assert path.read_text() == "[a]\nx = 1\n"


def test_a_file_it_cannot_read_is_not_changed(tmp_path):
    path = tmp_path / "some.conf"
    path.write_bytes(b"[a]\nx = caf\xe9\n")
    with pytest.raises(ValueError, match="UTF-8"):
        conffile.save(path, {("a", "x"): "2"})
    assert path.read_bytes() == b"[a]\nx = caf\xe9\n"
    with pytest.raises(ValueError, match="could not be read"):
        conffile.save(tmp_path, {("a", "x"): "2"})


def test_only_a_new_file_gets_the_starting_text(tmp_path, save):
    path = tmp_path / "folder" / "new.conf"
    assert conffile.save(path, {("a", "x"): ""}) is False
    assert not path.exists()
    assert conffile.save(path, {("a", "x"): "1"}, start="# hi\n\n[a]\nx = 0\n") is True
    assert path.read_text() == "# hi\n\n[a]\nx = 1\n"
    assert save("", {("a", "x"): "1"}, start="# hi\n") == "[a]\nx = 1\n"
    assert [p.name for p in path.parent.iterdir()] == ["new.conf"]


def test_a_linked_file_stays_a_link(tmp_path):
    real = tmp_path / "dotfiles.conf"
    real.write_text("[a]\nx = 1\n")
    link = tmp_path / "some.conf"
    link.symlink_to(real)
    assert conffile.save(link, {("a", "x"): "2"}) is True
    assert link.is_symlink() and real.read_text() == "[a]\nx = 2\n"


@pytest.mark.skipif(os.name == "nt", reason="needs file modes")
def test_a_file_keeps_its_mode_and_a_new_one_gets_the_normal_mode(tmp_path):
    before = os.umask(0o027)
    try:
        path, new = tmp_path / "some.conf", tmp_path / "new.conf"
        for mode in (0o600, 0o666):
            path.write_text("[a]\nx = 1\n")
            path.chmod(mode)
            conffile.save(path, {("a", "x"): "2"})
            assert path.stat().st_mode & 0o777 == mode
        conffile.save(new, {("a", "x"): "2"})
        assert new.stat().st_mode & 0o777 == 0o640
    finally:
        os.umask(before)


def test_saves_at_the_same_time_all_count(tmp_path, monkeypatch):
    pytest.importorskip("fcntl")
    path, change, start = tmp_path / "folder" / "some.conf", conffile._change, threading.Barrier(4)

    def slow(*args):
        time.sleep(0.03)
        return change(*args)

    def save(number):
        start.wait()
        return conffile.save(path, {("a", f"x{number}"): "1"})

    monkeypatch.setattr(conffile, "_change", slow)
    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(save, range(4))) == [True] * 4
    assert set(conffile.read(path)[0]["a"]) == {"x0", "x1", "x2", "x3"}
    assert [p.name for p in path.parent.iterdir()] == ["some.conf"]


def test_a_save_does_not_wait_for_long(tmp_path, monkeypatch):
    fcntl = pytest.importorskip("fcntl")
    path = tmp_path / "some.conf"
    path.write_text("[a]\nx = 1\n")
    monkeypatch.setattr(conffile, "LOCK_WAIT", 0.1)
    folder = os.open(tmp_path, os.O_RDONLY)
    try:
        fcntl.flock(folder, fcntl.LOCK_EX)
        with pytest.raises(OSError, match="nothing was changed"):
            conffile.save(path, {("a", "x"): "2"})
        assert path.read_text() == "[a]\nx = 1\n"
    finally:
        os.close(folder)
    assert conffile.save(path, {("a", "x"): "2"}) is True


def test_a_system_without_locks_still_saves(tmp_path, monkeypatch):
    monkeypatch.setattr(conffile, "fcntl", None)
    assert conffile.save(tmp_path / "some.conf", {("a", "x"): "2"}) is True


def test_a_failed_write_leaves_the_old_file_and_nothing_else(tmp_path, monkeypatch):
    path = tmp_path / "some.conf"
    path.write_text("[a]\nx = 1\n")

    def full_disk(*_args):
        raise OSError("no space left")

    monkeypatch.setattr(conffile.os, "replace", full_disk)
    with pytest.raises(OSError, match="no space left"):
        conffile.save(path, {("a", "x"): "2"})
    assert path.read_text() == "[a]\nx = 1\n"
    assert [p.name for p in tmp_path.iterdir()] == ["some.conf"]

"""Reader and writer for firstwright's text config files: `[section]`, `key = value` and `#` comments.

Unlike `configparser` it keeps the line number of every value, a mistake costs only its own line,
and saving a value leaves the rest of the file as the user wrote it.

It imports nothing from firstwright, because scripts/sync_plugins.py copies it into the tracker add-ons.
"""

import contextlib
import os
import re
import stat
import time
from pathlib import Path
from typing import NamedTuple

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

MAX_BYTES = 64 * 1024
LOCK_WAIT = 2  # seconds
_SECTION = re.compile(r"\[([^\[\]]+)\](?:\s+#.*)?")
_LINE_END = re.compile(r"(\r\n|\r|\n)")


class Entry(NamedTuple):
    value: str
    line: int


class Problem(NamedTuple):
    line: int  # 0 when it is about the whole file
    text: str
    section: str = ""
    key: str = ""  # for a broken line: its first word


def _open_at_once(path, flags):
    return os.open(path, flags | getattr(os, "O_NONBLOCK", 0))  # a pipe would wait for a writer


def _text(path):
    """(the text, or None without a readable file; what is wrong with the file)

    A project's file can link to anything, and a hook that waits for it misses its time limit.
    """
    data = b""
    try:
        with open(path, "rb", buffering=0, opener=_open_at_once) as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                return None, "is not a regular file"
            while more := handle.read(MAX_BYTES + 1 - len(data)):
                data += more
        if len(data) > MAX_BYTES:
            return None, f"is larger than {MAX_BYTES // 1024} KB"
        text = data.decode("utf-8")
    except (FileNotFoundError, NotADirectoryError):
        return None, ""
    except OSError as exc:
        return None, f"could not be read ({exc.strerror})"
    except ValueError:
        text = "\0"
    return (None, "is not UTF-8 text") if "\0" in text else (text, "")


def _section(line):
    """The name in a `[section]` line, or None when the line is broken."""
    match = _SECTION.fullmatch(line)
    return (match.group(1).strip().lower() or None) if match else None


def _value(text):
    """What counts of the text after `=`."""
    return re.split(r"\s#", text, maxsplit=1)[0].strip()


def read(path):
    """({section: {key: Entry}}, [Problem]), with names in lower case. A missing file is empty. Never raises."""
    text, wrong = _text(path)
    if text is None:
        return {}, [Problem(0, f"the file {wrong}, so it is ignored")] if wrong else []

    sections, problems = {}, []
    section = ""  # None below a broken section name
    for number, raw in enumerate(_LINE_END.split(text.removeprefix("\ufeff"))[::2], 1):
        line = raw.strip()
        if not line or line[0] in "#;":
            continue
        if line[0] == "[":
            section = _section(line)
            if section:
                sections.setdefault(section, {})
            else:
                problems.append(Problem(number, "broken section name, so the lines below it are ignored"))
            continue
        if section is None:
            continue
        key, equals, value = line.partition("=")
        key = key.strip().lower()
        if not section or not equals or not key:
            why = "expected `key = value`" if section else "this line comes before the first [section]"
            word = re.split(r"[\s:=]", line, maxsplit=1)[0].lower()
            problems.append(Problem(number, f"{why}, so it is ignored", section, word))
            continue
        if earlier := sections[section].get(key):
            problems.append(Problem(number, f"'{key[:40]}' is already set on line {earlier.line}; this later one is used", section, key))
        sections[section][key] = Entry(_value(value), number)
    return sections, problems


def fits(value):
    """Whether a value reads back from a file as it was saved."""
    return not re.search(r"[\r\n\0]", value) and _value(f" {value}") == value


def _change(text, section, key, value):
    """The text with one value set. An empty value leaves `key =`, so the line keeps its comment."""
    parts = _LINE_END.split(text)
    lines, ends = parts[::2], parts[1::2] + [""]
    eol = ends[0] or "\n"
    current, found, last, empty = "", None, None, False  # last: the line in the section that a new key goes below
    for i, raw in enumerate(lines):
        line = raw.strip()
        if line[:1] == "[":
            current = _section(line)
            if current == section:
                last, empty = i, True
        elif current != section or not line:
            continue
        elif line[0] in "#;":
            if empty and last == i - 1:
                last = i  # a comment right below the section name is about the section
        else:
            last, empty = i, False
            name, equals, _ = line.partition("=")
            if equals and name.strip().lower() == key:
                found = i  # the last one counts
    if found is not None:
        name, _, rest = lines[found].partition("=")
        comment = re.search(r"\s+#.*", rest)
        body, tail = (rest[:comment.start()], comment.group()) if comment else (rest, "")
        # Without an old value there is no spacing to keep.
        space = body[: len(body) - len(body.lstrip())] if body.strip() else " "
        lines[found] = f"{name}={space if value else ''}{value}{tail}"
    elif not value:
        return text
    elif last is not None:
        ends[last] = ends[last] or eol
        lines.insert(last + 1, f"{key} = {value}")
        ends.insert(last + 1, eol)
    else:
        if lines[-1]:
            ends[-1] = eol
            lines.append("")
            ends.append("")
        gap = eol if len(lines) > 1 and lines[-2].strip() else ""
        lines[-1] = f"{gap}[{section}]{eol}{key} = {value}{eol}"
    return "".join(line + end for line, end in zip(lines, ends))


def refuse_outside(folder, *paths):
    """Raise ValueError when a link leads one of the paths out of the folder.

    A project brings its own links, and saving a project's setting must not change a file somewhere else.
    """
    root = os.path.realpath(folder)
    for path in paths:
        real = os.path.realpath(path)
        if os.path.commonpath([root, real]) != root:
            raise ValueError(f"{path} is a link to {real}, outside the project, so nothing was changed. Edit that file yourself, or replace the link.")


def write_atomic(path, data):
    """Write bytes through a temp file in the same folder, so a failed write leaves the old file.

    A linked file stays a link, and a file that exists keeps its mode.
    """
    path = Path(os.path.realpath(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        mode = None
    tmp = path.with_name(f".{path.name}.{os.urandom(8).hex()}.tmp")
    try:
        with open(tmp, "xb", opener=lambda name, flags: os.open(name, flags, 0o666 if mode is None else mode)) as handle:
            handle.write(data)
        if mode is not None:
            with contextlib.suppress(OSError):  # some disks have no modes
                os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


@contextlib.contextmanager
def locked(path):
    """Let one program at a time change the files next to this one. Raises TimeoutError after LOCK_WAIT seconds.

    The lock is on the folder, so it leaves no file. A system or disk without such locks goes on without one.
    """
    folder = None
    try:
        if fcntl:
            with contextlib.suppress(OSError):
                folder = os.open(os.path.dirname(os.path.realpath(path)), os.O_RDONLY)
        end = time.monotonic() + LOCK_WAIT
        while folder is not None:
            try:
                fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= end:
                    raise TimeoutError(f"another program is changing {path}, so nothing was changed. Try again.") from None
                time.sleep(0.02)
            except OSError:
                break
        yield
    finally:
        if folder is not None:
            os.close(folder)


def save(path, changes, start=""):
    """Set `{(section, key): value}` in the file, where "" unsets. True when that changed the file.

    A new file begins with the text `start`. Raises ValueError for a file that cannot be read or a value
    that the format cannot hold, and OSError when writing fails; the file is then as it was.
    """
    path = Path(os.path.realpath(path))  # messages name the real file
    for (_, key), value in changes.items():
        if not fits(value):
            raise ValueError(f"'{key}' was not saved: a value cannot have a line break, or a # after a space, because that starts a comment.")
    if not path.exists():
        if not start and not any(changes.values()):
            return False
        path.parent.mkdir(parents=True, exist_ok=True)  # the lock needs it
    with locked(path):
        return _save(path, changes, start)


def _save(path, changes, start):
    text, wrong = _text(path)
    if wrong:
        raise ValueError(f"{path} {wrong}, so it was not changed.")
    before, text = text or "", start if text is None else text
    bom = "\ufeff" if text.startswith("\ufeff") else ""
    text = text[len(bom):]
    for (section, key), value in changes.items():
        text = _change(text, section, key, value)
    if bom + text == before:
        return False
    data = (bom + text).encode("utf-8")
    if len(data) > MAX_BYTES:
        raise ValueError(f"{path} would become larger than {MAX_BYTES // 1024} KB, so it was not changed.")
    write_atomic(path, data)
    return True

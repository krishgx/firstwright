"""Files in a git tree, and small readers for the TOML and YAML that package and task files use. For night_proof.py and night_packages.py."""

from __future__ import annotations

import re
import subprocess

from autopilot_plan import Refused


def git(folder, *args):
    done = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, check=False)
    if done.returncode:
        raise Refused(f"git {args[0]} failed: {done.stderr.decode('utf-8', 'replace').strip()}")
    return done.stdout


def read(folder, blob):
    """The text of a file in git; "" for one that is not there, which has an id of zeros."""
    return git(folder, "cat-file", "blob", blob).decode("utf-8-sig", "replace").replace("\r\n", "\n") if blob.strip("0") else ""


def toml(text):
    """[(the full name of a value as a tuple, the value as text)]; tables in braces are taken apart. Raises ValueError."""
    strings, pairs, tables, table, waiting = [], [], {}, (), ""

    def keep(match):
        if match[1] is None:
            return ""
        strings.append(match[1])
        return f"\0{len(strings) - 1}\0"

    def back(part):
        return re.sub(r"\0(\d+)\0", lambda match: strings[int(match[1])], part)

    def names(key):
        parts = [part.strip() for part in key.split(".")]
        if not all(re.fullmatch(r"[\w-]+|\0\d+\0", part) for part in parts):
            raise ValueError(f"cannot read the name {back(key)}")
        return tuple(back(part).strip("\"'") for part in parts)

    def add(above, pair):
        key, equals, value = pair.partition("=")
        if not equals or not value.strip():
            raise ValueError(f"cannot read {back(pair)}")
        path, value = above + names(key), " ".join(value.split())
        if value[0] == "{" and value[-1] == "}":
            for inner in re.findall(r"(?:\[[^\]]*\]|\{[^}]*\}|[^,\[{])+", value[1:-1].strip()):
                add(path, inner)
        else:
            pairs.append((path, back(value)))

    quoted = r"\"\"\"(?:\\.|[^\\])*?\"\"\"|'''.*?'''|\"(?:\\.|[^\"\\\n])*\"|'[^'\n]*'"
    for line in re.sub(rf"({quoted})|#[^\n]*", keep, text, flags=re.DOTALL).split("\n"):
        if not waiting and (head := re.fullmatch(r"\s*(\[\[?)([^\[\]]+)\]\]?\s*", line)):
            table = names(head[2])
            if head[1] == "[[":
                tables[table] = tables.get(table, 0) + 1
                table += (str(tables[table]),)
        elif line.strip():
            waiting += line + " "
            if len(re.findall(r"[\[{]", waiting)) <= len(re.findall(r"[\]}]", waiting)):
                add(table, waiting)
                waiting = ""
    if waiting:
        raise ValueError("a bracket is not closed")
    return pairs


def yaml_entries(text, top):
    """{name: its lines} of what is directly under a top-level key. Raises ValueError."""
    found, inside, indent, name = {}, False, "", ""
    for line in text.split("\n"):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line[0].isspace():
            inside = line.partition(":")[0].strip() == top
            if inside and line.partition(":")[2].partition("#")[0].strip():
                raise ValueError(f"cannot read {top}")
        elif inside:
            space = line[: len(line) - len(line.lstrip())]
            indent = indent or space
            entry = re.match(r"(['\"]?)([\w:.-]+?)\1\s*:(?=\s|$)(.*)", line.strip())
            if len(space) > len(indent):
                found[name].append(line.strip())
            elif space == indent and entry:
                name = entry[2]
                found[name] = [entry[3].strip()]
            else:
                raise ValueError(f"cannot read {line.strip()}")
    return found

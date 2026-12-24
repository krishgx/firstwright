"""Join a split design system into one text, so the DESIGN.md checker sees every component.

Usage: python3 join_design.py [project folder] > joined.md
Reads DESIGN.md and the part files in docs/design/. Changes nothing.
It stops instead of joining when a component could be missed. The counts go to stderr.
"""

import re
import sys
from pathlib import Path

FRONT = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
PART = re.compile(r"docs/design/[^\s|)`'\"<>]+\.md")
ENTRY = re.compile(r"^  ([\w-]+):")


def split_front(text, name):
    """Return (front block, rest)."""
    match = FRONT.match(text)
    if not match:
        raise ValueError(f"{name} does not start with a block between --- lines")
    return match[1], text[match.end():]


def component_names(body, name):
    """The entries of a components: block. Anything that would hide an entry from the checker is an error."""
    lines = [line for line in body.split("\n") if line.strip() and not line.lstrip().startswith("#")]
    if not lines or not ENTRY.match(lines[0]):
        raise ValueError(f"{name}: the first component must be indented by exactly two spaces")
    for line in lines:
        if not line.startswith("  "):
            raise ValueError(f"{name}: the block may hold only components:, not {line.strip()!r}")
    return [match[1] for match in map(ENTRY.match, lines) if match]


def join(root):
    """Return (joined text, component names, part files, files left out)."""
    root = Path(root)
    front, prose = split_front((root / "DESIGN.md").read_text(encoding="utf-8"), "DESIGN.md")
    if re.search(r"^components:", front, re.MULTILINE):
        raise ValueError("DESIGN.md holds component values; move them to docs/design/, or check DESIGN.md directly")
    named = set(PART.findall(prose))
    values, seen, parts, left_out = [], {}, [], []
    for path in sorted((root / "docs" / "design").glob("*.md")):
        name, text = f"docs/design/{path.name}", path.read_text(encoding="utf-8")
        if name not in named and not re.search(r"^components:", text, re.MULTILINE):
            left_out.append(name)  # another design document, such as an older spec
            continue
        if name not in named:
            raise ValueError(f"DESIGN.md does not name {name}, so nobody would open it")
        block, _ = split_front(text, name)
        head, _, body = block.partition("components:\n")
        if head.strip() or not body.strip():
            raise ValueError(f"{name} must start with a components: block and nothing else")
        for component in component_names(body, name):
            if component in seen:
                raise ValueError(f"{component} is defined in both {seen[component]} and {name}")
            seen[component] = name
        values.append(body.rstrip("\n"))
        parts.append(name)
    missing = sorted(named - set(parts))
    if missing:
        raise ValueError(f"DESIGN.md names {', '.join(missing)}, which is not a part file in docs/design/")
    if not parts:
        raise ValueError("DESIGN.md names no part files by path (docs/design/<name>.md); check DESIGN.md directly")
    front += "\ncomponents:\n" + "\n".join(values)
    return f"---\n{front}\n---\n{prose}", list(seen), parts, left_out


def main():
    try:
        text, components, parts, left_out = join(sys.argv[1] if len(sys.argv) > 1 else ".")
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    sys.stdout.buffer.write(text.encode("utf-8"))
    print(f"joined {len(components)} components from {len(parts)} part files", file=sys.stderr)
    for name in left_out:
        print(f"left out {name}: it has no components: block and DESIGN.md does not name it", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

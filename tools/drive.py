"""Drive a real Claude Code TUI in a pty and print rendered screens (reverse video shown as «…»).

Development only: takes panel screenshots. Claude Code starts with `--plugin-dir` for the
core and panel plugins of this checkout, so nothing is installed, and with
FIRSTWRIGHT_CORE_DIR pointing the panel at this checkout's core.

usage: uv run --no-project --with pyte==0.8.2 python -I tools/drive.py <cols> <rows> <cwd> <steps...>
  step: text:<s> | key:<up|down|left|right|enter|esc|tab|stab|bs|pgup|pgdn> | wait:<sec> | snap:<label>
  env: OUT=<folder> also saves each snap as <folder>/<label>.txt; CROP=<first column to print>;
       MODEL=<model> (default haiku)
"""

import fcntl
import os
import pty
import re
import select
import struct
import sys
import termios
import time
from pathlib import Path

import pyte

REPO = Path(__file__).resolve().parent.parent
PLUGINS = [REPO / "plugins" / "firstwright", REPO / "plugins" / "firstwright-panel"]
KEYS = {
    "up": "\x1b[A", "down": "\x1b[B", "right": "\x1b[C", "left": "\x1b[D", "enter": "\r",
    "esc": "\x1b", "tab": "\t", "stab": "\x1b[Z", "bs": "\x7f", "pgup": "\x1b[5~", "pgdn": "\x1b[6~",
}
PRIVATE_CSI = re.compile(rb"\x1b\[[<>=][0-9;]*[A-Za-z]|\x1b\[\?[0-9;]*u")


def uv_caches():
    """Folders uv keeps its cache in: UV_CACHE_DIR, else the XDG or ~/.cache default."""
    found = [os.environ.get("UV_CACHE_DIR", "")]
    found.append(os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "uv"))
    found.append(os.path.expanduser("~/Library/Caches/uv"))
    return [os.path.realpath(f) + os.sep for f in found if f]


def throwaway(entry):
    """True for a PATH entry inside this script's environment or a uv cache folder."""
    real = os.path.realpath(entry) + os.sep
    return real.startswith(os.path.realpath(sys.prefix) + os.sep) or any(real.startswith(c) for c in uv_caches())


def main():
    cols, rows, cwd, *steps = sys.argv[1:]
    cols, rows = int(cols), int(rows)
    screen = pyte.Screen(cols, rows)
    stream = pyte.ByteStream(screen)
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(cwd)
        env = dict(os.environ, TERM="xterm-256color", COLUMNS=str(cols), LINES=str(rows),
                   FIRSTWRIGHT_CORE_DIR=str(PLUGINS[0]))
        # `uv run` puts throwaway environments on PATH (this one and any uv run above it);
        # the session should see the user's own python3.
        env.pop("VIRTUAL_ENV", None)
        env["PATH"] = os.pathsep.join(p for p in env["PATH"].split(os.pathsep) if not throwaway(p))
        argv = ["claude", "--model", os.environ.get("MODEL", "haiku")]
        for plugin in PLUGINS:
            argv += ["--plugin-dir", str(plugin)]
        os.execvpe("claude", argv, env)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    held = b""

    def feed(data):
        # pyte does not know the private CSI modes Claude Code sets on each redraw (kitty
        # keyboard `ESC[>5u`/`ESC[<u`/`ESC[?u`, `ESC[>4;2m`, `ESC[>0q`) and draws their final
        # byte at the cursor: the stray `u` in the prompt. Drop them, holding back a
        # sequence cut off at the end of a read.
        nonlocal held
        data = held + data
        cut = re.search(rb"\x1b(\[[<>=?0-9;]*)?$", data)
        held, data = (data[cut.start():], data[:cut.start()]) if cut else (b"", data)
        stream.feed(PRIVATE_CSI.sub(b"", data))

    def pump(sec):
        end = time.time() + sec
        while time.time() < end:
            ready, _, _ = select.select([fd], [], [], 0.05)
            if ready:
                try:
                    feed(os.read(fd, 65536))
                except OSError:
                    return

    crop = int(os.environ.get("CROP", "0"))
    out = Path(os.environ["OUT"]) if os.environ.get("OUT") else None

    def snap(label):
        lines = []
        for y in range(rows):
            row, text, rev = screen.buffer[y], "", False
            for x in range(crop, cols):
                ch = row[x]
                if ch.reverse != rev:
                    text += "«" if ch.reverse else "»"
                    rev = ch.reverse
                text += ch.data
            if rev:
                text += "»"
            lines.append(text.rstrip())
        body = "\n".join(lines).rstrip() + "\n"
        print(f"===== {label} =====\n{body}")
        if out:
            out.mkdir(parents=True, exist_ok=True)
            (out / f"{label}.txt").write_text(body, encoding="utf-8")

    pump(6)
    for step in steps:
        kind, _, val = step.partition(":")
        if kind == "text":
            for ch in val:
                os.write(fd, ch.encode())
                pump(0.04)
        elif kind == "key":
            os.write(fd, KEYS[val].encode())
        elif kind == "wait":
            pump(float(val))
            continue
        elif kind == "snap":
            snap(val)
            continue
        pump(0.6)
    try:
        os.write(fd, b"\x03")
        pump(0.3)
        os.write(fd, b"\x03")
        pump(0.5)
        os.kill(pid, 9)
    except OSError:
        pass


if __name__ == "__main__":
    main()

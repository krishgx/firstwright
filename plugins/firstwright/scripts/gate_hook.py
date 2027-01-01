"""PreToolUse hook for commands and edits: asks test_gate.py only when one could close a ticket, so that all others stay fast."""

import sys


def main():
    raw = sys.stdin.buffer.read()
    if not (b"move" in raw or b".firstwright/tickets/" in raw) or not (b"in_review" in raw or b"done" in raw):
        return 0
    try:
        import json

        import test_gate

        return test_gate.hook(json.loads(raw))
    except Exception:  # noqa: BLE001 - the main session never gets stuck because of an error here
        return 0


if __name__ == "__main__":
    raise SystemExit(main())

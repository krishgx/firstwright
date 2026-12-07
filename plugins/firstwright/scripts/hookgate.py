"""Version gate for the hook scripts: stop on a Python older than 3.10 before any 3.10-only code.

scripts/launch.sh caches the Python it picks, and a cached choice can still start an old
Python (a shim manager such as pyenv, asdf, mise or Python Install Manager picks the version
per folder, or the cache is stale). fwlib imports this module before anything else runs, so
it acts on import. For the hook scripts only (named in hooks.json; other scripts that import
fwlib pass through) on a Python older than 3.10, it deletes the launcher's cache, so the
next call probes again, then does what the launcher does with no usable Python: guard.py
and agent_model.py exit 2 with one line on stderr when stdin names a non-empty
`agent_type`, else exit 0; the other hooks exit 0 with a note.

This file must parse and run on Python 3.8 and 3.9: stdlib only, no 3.10 syntax.
"""

import os
import re
import sys

MINIMUM = (3, 10)
HOOKS = ("addenda.py", "agent_model.py", "cleanup.py", "first_run.py", "guard.py", "policy.py", "slots.py")
FAIL_CLOSED = ("guard.py", "agent_model.py")
# The launcher's rule: an `"agent_type"` key whose value is a non-empty string.
_NAMES_AN_AGENT = re.compile(r'"agent_type"\s*:\s*"[^"]')


def _clear_cache():
    data = os.environ.get("CLAUDE_PLUGIN_DATA")
    if not data:
        return
    try:
        os.remove(os.path.join(data, "python-choice"))
    except OSError:
        pass  # missing or not ours to delete: the launcher probes again either way


def check():
    script = os.path.basename(sys.argv[0]) if sys.argv and sys.argv[0] else ""
    if script not in HOOKS or tuple(sys.version_info[:2]) >= MINIMUM:
        return
    _clear_cache()
    have = ".".join(str(n) for n in sys.version_info[:3])
    reason = (
        f"firstwright: {script} started on Python {have}, but it needs 3.10 or newer; the launcher will"
        " look for another Python on the next call. Install Python 3.10+ (on Windows also Git for"
        " Windows), then run /firstwright:doctor."
    )
    if script in FAIL_CLOSED:
        data = sys.stdin.buffer.read().decode("utf-8", "replace")
        if _NAMES_AN_AGENT.search(data):
            sys.stderr.write(reason + "\n")
            sys.exit(2)
        sys.exit(0)
    sys.stderr.write(reason + "\n")
    sys.exit(0)


check()

# Start a firstwright hook script with the first usable Python 3.10 or newer.
#
#     sh launch.sh <script>.py [args...]
#
# Every hooks.json entry runs through here (shell form: Git Bash on Windows, `sh -c`
# elsewhere). Candidates, in order: `python3`, `python`, `py -3`. A candidate is skipped
# when it is not on the PATH, when `--version` fails (the Microsoft Store stub exits
# 9009), or when its output does not start with `Python <major>.<minor>` (minor followed
# by `.` or the end) for 3.10 or newer. The chosen interpreter replaces this shell
# (`exec`), so stdin, stdout, stderr and the exit code pass through. doctor.py reports the
# same choice with the same version rule; keep the two in step.
#
# The choice is cached in "$CLAUDE_PLUGIN_DATA/python-choice": the PATH, the working folder
# ($PWD) and the candidate, one per line. The folder is part of the key because shim
# managers (pyenv, asdf, mise, Python Install Manager) pick the Python per folder while the
# PATH stays the same. A call whose PATH and folder match, whose candidate is exactly one
# of the three above and whose command is still on the PATH runs it with no probe. Anything
# else probes, and a found Python rewrites the cache (temp file, then rename, done by that
# Python with the bytes as given; failures are ignored). No-Python results are never
# cached. Should a cached Python still turn out older than 3.10, the hook scripts' version
# gate (scripts/hookgate.py) deletes the cache and fails like the no-Python path below.
#
# With no usable Python, guard.py and agent_model.py fail closed for every agent: when
# stdin has an `"agent_type"` whose value is a non-empty string (firstwright, ejected,
# role-mapped or built-in agents alike), print one line naming the fix to stderr and exit
# 2 (Claude Code blocks the call). Anything else, the main session included, passes with
# exit 0 so the user can still run the doctor. The other hooks only add context, so they
# exit 0 with a short note.
#
# Only shell builtins run besides the interpreter: PATH may hold nothing else. A cache hit
# forks nothing before the `exec`.

script=$1
[ "$#" -gt 0 ] && shift
here=${0%/*}
[ "$here" = "$0" ] && here=.

cache=
[ -n "${CLAUDE_PLUGIN_DATA:-}" ] && cache=$CLAUDE_PLUGIN_DATA/python-choice

if [ -n "$cache" ] && [ -f "$cache" ] &&
    { IFS= read -r cached_path && IFS= read -r cached_pwd && IFS= read -r cached; } 2>/dev/null <"$cache"; then
    case $cached in python3 | python | "py -3") ;; *) cached= ;; esac
    if [ -n "$cached" ] && [ "$cached_path" = "$PATH" ] && [ "$cached_pwd" = "$PWD" ] &&
        command -v "${cached%% *}" >/dev/null 2>&1; then
        # shellcheck disable=SC2086
        exec $cached "$here/$script" "$@"
    fi
fi

usable() {
    command -v "$1" >/dev/null 2>&1 || return 1
    version=$("$@" --version 2>&1) || return 1
    version=${version%[[:cntrl:]]}
    case $version in 'Python '[0-9]*.[0-9]*) ;; *) return 1 ;; esac
    version=${version#Python }
    major=${version%%.*}
    minor=${version#*.}
    minor=${minor%%.*}
    case $major in '' | *[!0-9]*) return 1 ;; esac
    case $minor in '' | *[!0-9]*) return 1 ;; esac
    [ "$major" -gt 3 ] || { [ "$major" -eq 3 ] && [ "$minor" -ge 10 ]; }
}

# Writes the cache from stdin (three lines) byte for byte, so a PATH or folder in any
# encoding still matches; run by the chosen Python, output discarded.
save_choice='import os, sys
path = sys.argv[1]
tmp = "%s.%d.tmp" % (path, os.getpid())
try:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(tmp, "wb") as out:
        out.write(sys.stdin.buffer.read())
    os.replace(tmp, path)
except OSError:
    try:
        os.remove(tmp)
    except OSError:
        pass'

for candidate in python3 python "py -3"; do
    # $candidate is split on purpose: `py -3` is a command and its flag.
    # shellcheck disable=SC2086
    if usable $candidate; then
        if [ -n "$cache" ]; then
            # The PATH goes through stdin: Git Bash would rewrite it as an argument.
            # shellcheck disable=SC2086
            printf '%s\n%s\n%s\n' "$PATH" "$PWD" "$candidate" | $candidate -c "$save_choice" "$cache" >/dev/null 2>&1
        fi
        # shellcheck disable=SC2086
        exec $candidate "$here/$script" "$@"
    fi
done

names_an_agent() {
    rest=$1
    while :; do
        case $rest in *'"agent_type"'*) ;; *) return 1 ;; esac
        rest=${rest#*'"agent_type"'}
        value=$rest
        while :; do case $value in [[:space:]]*) value=${value#?} ;; *) break ;; esac; done
        case $value in :*) value=${value#:} ;; *) continue ;; esac
        while :; do case $value in [[:space:]]*) value=${value#?} ;; *) break ;; esac; done
        case $value in '""'*) continue ;; '"'*) return 0 ;; esac
    done
}

reason="firstwright: no Python 3.10 or newer found (tried python3, python, py -3) to run $script;"
reason="$reason install Python 3.10+ (on Windows also Git for Windows), then run /firstwright:doctor."

case $script in
    guard.py | agent_model.py)
        input=
        while IFS= read -r line || [ -n "$line" ]; do
            input="$input$line
"
        done
        if names_an_agent "$input"; then
            printf '%s\n' "$reason" >&2
            exit 2
        fi
        exit 0
        ;;
esac
printf '%s\n' "$reason" >&2
exit 0

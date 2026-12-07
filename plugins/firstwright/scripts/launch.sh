# Start a firstwright hook script with the first usable Python 3.10 or newer.
#
#     sh launch.sh <script>.py [args...]
#
# Every hooks.json entry runs through here (shell form: Git Bash on Windows, `sh -c`
# elsewhere). Candidates, in order: `python3`, `python`, `py -3`. A candidate is skipped
# when it is not on the PATH, when its path has a WindowsApps folder (the Microsoft Store
# stub), or when `--version` does not report Python 3.10 or newer. The chosen interpreter
# replaces this shell (`exec`), so stdin, stdout, stderr and the exit code pass through.
# doctor.py reports the same choice; keep the two in step.
#
# With no usable Python, guard.py and agent_model.py fail closed for firstwright agents:
# when stdin has an `"agent_type"` whose value starts with `firstwright:`, print one line
# naming the fix to stderr and exit 2 (Claude Code blocks the call). Anything else, the
# main session included, passes with exit 0 so the user can still run the doctor. An
# agent ejected into the user's own agents folder has a plain role name that only Python
# can map back to firstwright, so a plain text match cannot catch it: ejected agents fail
# open here. The other hooks only add context, so they exit 0 with a short note.
#
# Only shell builtins run besides the interpreter: PATH may hold nothing else, and each
# hook call costs one `--version` probe per candidate tried, nothing cached on disk.

script=$1
[ "$#" -gt 0 ] && shift
here=${0%/*}
[ "$here" = "$0" ] && here=.
cr=$(printf '\r')

usable() {
    found=$(command -v "$1") || return 1
    case $found in *[Ww]indows[Aa]pps*) return 1 ;; esac
    version=$("$@" --version 2>&1) || return 1
    version=${version%"$cr"}
    version=${version#Python }
    major=${version%%.*}
    minor=${version#*.}
    minor=${minor%%.*}
    case $major in '' | *[!0-9]*) return 1 ;; esac
    case $minor in '' | *[!0-9]*) return 1 ;; esac
    [ "$major" -gt 3 ] || { [ "$major" -eq 3 ] && [ "$minor" -ge 10 ]; }
}

for candidate in python3 python "py -3"; do
    # $candidate is split on purpose: `py -3` is a command and its flag.
    # shellcheck disable=SC2086
    if usable $candidate; then
        exec $candidate "$here/$script" "$@"
    fi
done

names_firstwright_agent() {
    rest=$1
    while :; do
        case $rest in *'"agent_type"'*) ;; *) return 1 ;; esac
        rest=${rest#*'"agent_type"'}
        value=$rest
        while :; do case $value in [[:space:]]*) value=${value#?} ;; *) break ;; esac; done
        case $value in :*) value=${value#:} ;; *) continue ;; esac
        while :; do case $value in [[:space:]]*) value=${value#?} ;; *) break ;; esac; done
        case $value in '"firstwright:'*) return 0 ;; esac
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
        if names_firstwright_agent "$input"; then
            printf '%s\n' "$reason" >&2
            exit 2
        fi
        exit 0
        ;;
esac
printf '%s\n' "$reason" >&2
exit 0

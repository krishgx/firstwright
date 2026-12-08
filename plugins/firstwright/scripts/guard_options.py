"""Option tables for the commands on the guard's built-in lists, and the check-only rules
for linters, formatters and a few build tools (data and pure functions; guard.py acts on them).

A table maps every option a command takes (GNU and BSD/macOS forms together) to a kind:
  f  flag                          v  takes a value (attached or the next word)
  o  optional value, attached only (`--color=auto`, `-T0`)
  w  value is a file the command writes data into     W  value is a file it creates
  t  value is a folder it writes into                 x  value is a program it runs
  X  the rest of the words, up to `;`, are a command it runs (fd -x)
  m  writes files the guard cannot name (flag)        M  same, with a value
  d  always denied (reads options or commands from elsewhere)
  i  edits its file operands in place                 2  takes two values (jq --arg)
Any option a table does not list is denied. Commands without a table (user additions in
guard.json) are not option-checked.
"""

import re

VALUED = set("vwWtxM")
RISKY = set("wWtxXmMdi")


def T(f="", v="", o="", w="", W="", t="", x="", X="", m="", M="", d="", i="", two="",
      numeric=False, posix=False, operand=None, negate=False, expand=False, like=None):
    """Build a table from space-separated tokens: `--long`, `-a` (one letter), `-abc` (the
    letters a, b and c) and `~word` (the whole word `-word`, like `xxd -cols`).

    numeric: `-5` style counts are accepted; posix: options end at the first operand;
    operand: a regex for dash words that are operands (`chmod -x`, `kill -9`);
    negate: `--no-<flag>` turns any flag off (curl); expand: `--expand-<option>` (curl).
    """
    opts = dict(like["opts"]) if like else {}
    for kind, text in (("f", f), ("v", v), ("o", o), ("w", w), ("W", W), ("t", t), ("x", x),
                       ("X", X), ("m", m), ("M", M), ("d", d), ("i", i), ("2", two)):
        for token in text.split():
            if token.startswith("~"):
                opts["-" + token[1:]] = kind
            elif token.startswith("--") or len(token) == 2:
                opts[token] = kind
            else:
                for letter in token[1:]:
                    opts["-" + letter] = kind
    base = like or {}
    return {"opts": opts, "numeric": numeric or base.get("numeric", False),
            "posix": posix, "operand": operand or base.get("operand"),
            "negate": negate, "expand": expand, "risky": any(k in RISKY for k in opts.values())}


_HV = "--help --version"
_SIGNAL = r"-([0-9]+|(SIG)?[A-Z][A-Z0-9+-]*)"
_GREP = T(
    f="-abcEFGHhIiJLlMnOopqRrSsTUuVvwXxyZz " + _HV + " --extended-regexp --fixed-strings "
      "--basic-regexp --perl-regexp --ignore-case --no-ignore-case --word-regexp --line-regexp "
      "--null-data --no-messages --invert-match --byte-offset --line-number --line-buffered "
      "--with-filename --no-filename --only-matching --quiet --silent --text --recursive "
      "--dereference-recursive --files-without-match --files-with-matches --count "
      "--initial-tab --null --no-group-separator --binary --unix-byte-offsets --bz2decompress "
      "--decompress --lzma --xz --mmap",
    v="-ABCDdefm --regexp --file --max-count --label --binary-files --directories --devices "
      "--include --exclude --exclude-from --exclude-dir --include-dir --before-context "
      "--after-context --group-separator",
    o="--color --colour --context", numeric=True)
_SUMS = T(f="-bctzw " + _HV + " --binary --check --text --tag --zero --ignore-missing --quiet "
            "--status --strict --warn")
_DIFF = T(
    f="-iEZbwBatTlrNPsqcuyednp " + _HV + " --ignore-case --ignore-tab-expansion "
      "--ignore-trailing-space --ignore-space-change --ignore-all-space --ignore-blank-lines "
      "--strip-trailing-cr --text --initial-tab --expand-tabs --paginate --recursive --new-file "
      "--unidirectional-new-file --report-identical-files --brief --no-dereference --minimal "
      "--speed-large-files --suppress-common-lines --suppress-blank-empty --left-column "
      "--side-by-side --ed --normal --rcs --show-c-function --no-ignore-file-name-case "
      "--ignore-file-name-case",
    v="-CUDFISWxX --label --ifdef --show-function-line --ignore-matching-lines --starting-file "
      "--width --tabsize --exclude --exclude-from --from-file --to-file --horizon-lines "
      "--line-format --old-line-format --new-line-format --unchanged-line-format "
      "--old-group-format --new-group-format --unchanged-group-format --changed-group-format "
      "--palette",
    o="--context --unified --color")
_GZIP = T(f="-cdfhkLlnNqrtvV123456789 " + _HV + " --stdout --to-stdout --decompress --uncompress "
            "--force --keep --list --license --no-name --name --quiet --recursive --test "
            "--verbose --fast --best --rsyncable --synchronous", v="-S --suffix")
_BZIP = T(f="-cdzkftsqvVL123456789 " + _HV + " --stdout --decompress --compress --keep --force "
            "--test --small --quiet --verbose --license --fast --best --repetitive-fast "
            "--repetitive-best")
_XZ = T(f="-zdtlkfcqvhHVe0123456789Q " + _HV + " --compress --decompress --uncompress --test "
          "--list --keep --force --stdout --to-stdout --single-stream --no-sparse --extreme "
          "--quiet --verbose --long-help --no-adjust --robot --info-memory --ignore-check "
          "--no-warn",
        v="-SFCTM --suffix --format --check --memlimit --memory --memlimit-compress "
          "--memlimit-decompress --memlimit-mt-decompress --threads --block-size --block-list "
          "--flush-timeout",
        o="--files --files0 --lzma1 --lzma2 --x86 --arm --arm64 --armthumb --powerpc --ia64 "
          "--sparc --riscv --delta")
_ZSTD = T(f="-zdtlkfcqvhHVr0123456789C " + _HV + " --ultra --stdout --decompress --uncompress "
            "--compress --test --list --keep --force --quiet --verbose --rm --no-progress "
            "--progress --exclude-compressed --check --no-check --sparse --no-sparse "
            "--content-size --no-content-size --no-dictID --pass-through --no-pass-through "
            "--rsyncable --single-thread --show-default-cparams --mmap-dict --no-mmap-dict "
            "--asyncio --no-asyncio",
          v="-D --memory --stream-size --size-hint --target-compressed-block-size --filelist "
            "--patch-from --threads --format --priority --maxdict --dictID --block-size",
          o="-TbeiBM --adapt --long --fast --auto-threads", W="-o",
          t="--output-dir-flat --output-dir-mirror", w="--trace",
          m="--train", M="--train-cover --train-fastcover --train-legacy")
_PGREP = T(f="-aceFfhIilLnoqrvwxAS " + _HV + " --list-name --list-full --inverse --lightweight "
             "--count --full --newest --oldest --exact --ignore-case --echo --require-handler",
           v="-dgGPstuUFOr --delimiter --pgroup --group --parent --session --terminal --euid "
             "--uid --pidfile --older --runstates --ns --nslist --signal --env --cgroup",
           operand=_SIGNAL)
# curl options whose value is a file curl writes (checked by guard.py's curl_targets).
CURL_WRITES = {"output", "dump-header", "cookie-jar", "trace", "trace-ascii", "stderr", "libcurl",
               "etag-save", "output-dir", "hsts", "alt-svc", "ssl-sessions", "config"}
_TSC_INFO = ("-v", "--version", "-h", "--help", "--all", "--showconfig", "--listfilesonly")

TABLES = {
    # search and text tools
    "grep": _GREP, "egrep": _GREP, "fgrep": _GREP,
    "rg": T(
        f="-sFivxUPSawLuhbnNHIclVz0. --case-sensitive --crlf --no-crlf --fixed-strings "
          "--no-fixed-strings --ignore-case --invert-match --line-regexp --mmap --no-mmap "
          "--multiline --no-multiline --multiline-dotall --no-multiline-dotall --no-unicode "
          "--unicode --null-data --pcre2 --no-pcre2 --smart-case --stop-on-nonmatch --text "
          "--no-text --word-regexp --auto-hybrid-regex --no-auto-hybrid-regex "
          "--no-pcre2-unicode --pcre2-unicode --binary --no-binary --follow --no-follow "
          "--glob-case-insensitive --no-glob-case-insensitive --hidden --no-hidden "
          "--ignore-file-case-insensitive --no-ignore-file-case-insensitive --no-ignore --ignore "
          "--no-ignore-global --no-ignore-dot --no-ignore-exclude --no-ignore-files "
          "--no-ignore-parent --no-ignore-vcs --no-require-git --one-file-system "
          "--no-one-file-system --unrestricted --block-buffered --no-block-buffered "
          "--byte-offset --no-byte-offset --vimgrep --column --no-column --no-context-separator "
          "--heading --no-heading --include-zero --no-include-zero --line-buffered "
          "--no-line-buffered --line-number --no-line-number --max-columns-preview "
          "--no-max-columns-preview --null --only-matching --passthru --passthrough --pretty "
          "--quiet --trim --no-trim --with-filename --no-filename --sort-files --no-sort-files "
          "--count --count-matches --files-with-matches --files-without-match --json --no-json "
          "--debug --no-ignore-messages --ignore-messages --no-messages --messages --stats "
          "--no-stats --trace --files --no-config --pcre2-version --type-list --search-zip "
          "--no-search-zip --no-pre --no-encoding " + _HV,
        v="-ABCEefgjmMrtTd --after-context --before-context --context --encoding --regexp "
          "--file --glob --threads --max-count --max-columns --replace --type --type-not "
          "--max-depth --maxdepth --pre-glob --dfa-size-limit --engine --regex-size-limit "
          "--iglob --ignore-file --max-filesize --type-add --type-clear --color --colors "
          "--context-separator --field-context-separator --field-match-separator "
          "--hyperlink-format --path-separator --sort --sortr --generate",
        x="--pre --hostname-bin"),
    "fd": T(
        f="-HIusigFalLp0q1hV --hidden --no-hidden --no-ignore --ignore --no-ignore-vcs "
          "--ignore-vcs --no-ignore-parent --no-global-ignore-file --no-require-git "
          "--require-git --unrestricted --case-sensitive --ignore-case --glob --regex "
          "--fixed-strings --absolute-path --relative-path --list-details --follow --no-follow "
          "--full-path --print0 --prune --one-file-system --show-errors --quiet "
          "--max-one-result " + _HV,
        v="-dEteScjo --max-depth --exclude --type --extension --size --changed-within "
          "--changed-before --change-newer-than --newer --change-older-than --older --color "
          "--threads --owner --max-results --base-directory --path-separator --search-path "
          "--ignore-file --min-depth --exact-depth --batch-size --and --format "
          "--gen-completions",
        o="--hyperlink --strip-cwd-prefix", X="-x -X --exec --exec-batch"),
    "bat": T(
        f="-ApdSnfuLPhV --show-all --plain --diff --chop-long-lines --number "
          "--force-colorization --list-themes --squeeze-blank --list-languages --unbuffered "
          "--diagnostic --acknowledgements --set-terminal-title --config-file --config-dir "
          "--cache-dir --no-config --no-custom-assets --lessopen --no-lessopen --no-paging "
          + _HV,
        v="-lHmr --language --highlight-line --file-name --diff-context --tabs --wrap "
          "--terminal-width --color --italic-text --decorations --paging --map-syntax "
          "--ignored-suffix --theme --theme-dark --theme-light --squeeze-limit --strip-ansi "
          "--style --line-range --completion --binary --nonprintable-notation",
        x="--pager", d="--generate-config-file"),
    "jq": T(f="-acCejMnrRsSbhV0 --seq --stream --stream-errors --slurp --raw-input --null-input "
              "--compact-output --tab --color-output --monochrome-output --ascii-output "
              "--unbuffered --sort-keys --raw-output --raw-output0 --join-output --exit-status "
              "--args --jsonargs --binary --build-configuration --debug-dump-disasm "
              "--debug-trace " + _HV,
            v="-fL --from-file --indent --library-path",
            two="--arg --argjson --slurpfile --rawfile"),
    "yq": T(f="-PeNnCMv0hVyYcSjsa --exit-status --no-doc --null-input --colors --no-colors "
              "--verbose --nul-output --yaml-output --yaml-roundtrip --indentless-lists "
              "--explicit-start --explicit-end --raw-output --compact-output --sort-keys "
              "--slurp --join-output --ascii-output --tab --seq --stream --xml-keep-namespace "
              "--xml-raw-token --xml-skip-directives --xml-skip-proc-inst --xml-strict-mode "
              "--csv-auto-parse --tsv-auto-parse --lua-globals --lua-unquoted "
              "--properties-array-brackets --security-disable-env-ops "
              "--security-disable-file-ops --string-interpolation --header-preprocess "
              "--yaml-fix-merge-anchor-to-spec " + _HV,
            o="-r --unwrapScalar --prettyPrint",
            v="-Ipow --indent --input-format --output-format --expression --from-file "
              "--front-matter --xml-attribute-prefix --xml-content-name --xml-directive-name "
              "--xml-proc-inst-prefix --csv-separator --lua-prefix --lua-suffix "
              "--properties-separator --width --yaml-output-grammar-version --indent",
            two="--arg --argjson --slurpfile --rawfile", i="-i --inplace --in-place",
            M="-s --split-exp --split-exp-file"),
    "tree": T(
        f="-adlfxqNQpugshDFvtcUriASnCXJ --gitignore --ignore-case --matchdirs --metafirst "
          "--prune --info --noreport --si --du --inodes --device --dirsfirst --filesfirst "
          "--nolinks --fflinks --fromfile --fromtabfile --hyperlink " + _HV,
        v="-LPIHT --gitfile --infofile --charset --filelimit --timefmt --sort --hintro "
          "--houtro --scheme --authority",
        w="-o", m="-R"),
    # file and text utilities
    "cat": T(f="-AbeEnstTuvl " + _HV + " --show-all --number-nonblank --show-ends --number "
               "--squeeze-blank --show-tabs --show-nonprinting"),
    "head": T(f="-qvz " + _HV + " --quiet --silent --verbose --zero-terminated",
              v="-nc --lines --bytes", numeric=True),
    "tail": T(f="-fFrqvz " + _HV + " --retry --quiet --silent --verbose --zero-terminated",
              v="-ncbs --lines --bytes --sleep-interval --pid --max-unchanged-stats",
              o="--follow", numeric=True),
    "wc": T(f="-clmwL " + _HV + " --bytes --chars --lines --words --max-line-length",
            v="--files0-from", o="--total"),
    "cut": T(f="-nswz " + _HV + " --complement --only-delimited --zero-terminated",
             v="-bcdf --bytes --characters --delimiter --fields --output-delimiter"),
    "tr": T(f="-cCdstu " + _HV + " --complement --delete --squeeze-repeats --truncate-set1"),
    "sort": T(f="-bdfgiMhnRrcCmsuVzH " + _HV + " --ignore-leading-blanks --dictionary-order "
                "--ignore-case --general-numeric-sort --ignore-nonprinting --month-sort "
                "--human-numeric-sort --numeric-sort --random-sort --reverse --version-sort "
                "--merge --stable --unique --zero-terminated --debug --mmap",
              v="-ktS --key --field-separator --buffer-size --parallel "
                "--files0-from --batch-size --random-source --sort",
              o="--check", w="-o --output", t="-T --temporary-directory",
              x="--compress-program"),
    "uniq": T(f="-cdDiuz " + _HV + " --count --repeated --ignore-case --unique --zero-terminated",
              v="-fsw --skip-fields --skip-chars --check-chars", o="--all-repeated --group",
              numeric=True),
    "shuf": T(f="-erz " + _HV + " --echo --repeat --zero-terminated",
              v="-in --input-range --head-count --random-source", w="-o --output"),
    "tee": T(f="-aip " + _HV + " --append --ignore-interrupts", o="--output-error"),
    "paste": T(f="-sz " + _HV + " --serial --zero-terminated", v="-d --delimiters"),
    "join": T(f="-iz " + _HV + " --ignore-case --check-order --nocheck-order --header "
                "--zero-terminated", v="-aejotv12"),
    "comm": T(f="-123iz " + _HV + " --check-order --nocheck-order --total --zero-terminated",
              v="--output-delimiter"),
    "column": T(f="-tnxeJdLhV " + _HV + " --table --fillrows --json --keep-empty-lines "
                  "--table-noheadings",
                v="-csoNlOEHTWRrC --columns --separator --output-separator --table-columns "
                  "--table-order --table-name --table-right --table-truncate --table-noextreme "
                  "--table-wrap --table-hide --tree --tree-id --tree-parent --output-width "
                  "--table-columns-limit --use-spaces"),
    "nl": T(f="-p " + _HV + " --no-renumber",
            v="-bdfhilnsvw --body-numbering --section-delimiter --footer-numbering "
              "--header-numbering --line-increment --join-blank-lines --number-format "
              "--number-separator --starting-line-number --number-width"),
    "fold": T(f="-bs " + _HV + " --bytes --spaces", v="-w --width", numeric=True),
    "fmt": T(f="-cstumn " + _HV + " --crown-margin --tagged-paragraph --split-only "
               "--uniform-spacing", v="-wgpdl --width --goal --prefix", numeric=True),
    "expand": T(f="-ia " + _HV + " --initial", v="-t --tabs", numeric=True),
    "unexpand": T(f="-ia " + _HV + " --first-only --all", v="-t --tabs", numeric=True),
    "rev": T(f="-0 " + _HV + " --zero"),
    "tac": T(f="-br " + _HV + " --before --regex", v="-s --separator"),
    "tsort": T(f="-dlqw " + _HV),
    "strings": T(f="-afwdo " + _HV + " --all --data --print-file-name --include-all-whitespace",
                 v="-ntesTU --bytes --radix --encoding --output-separator --target --unicode",
                 numeric=True),
    "od": T(f="-abcdDeFfhHiIlLoOsxXBv " + _HV + " --output-duplicates --traditional",
            v="-AjNtS --address-radix --endian --skip-bytes --read-bytes --format",
            o="-w --strings --width"),
    "hexdump": T(f="-bcCdoxvL " + _HV + " --one-byte-octal --one-byte-char --canonical "
                   "--two-bytes-decimal --two-bytes-octal --two-bytes-hex --no-squeezing",
                 v="-efns --format --format-file --length --skip", o="--color"),
    "xxd": T(f="-abCEeipruhvd ~ps ~postscript ~plain ~autoskip ~bits ~include ~uppercase "
               "~capitalize ~version ~help ~revert ~EBCDIC",
             v="-cglnosR ~cols ~groupsize ~len ~name ~offset ~seek"),
    "cmp": T(f="-blsxzh " + _HV + " --print-bytes --verbose --quiet --silent",
             v="-in --ignore-initial --bytes"),
    "diff": _DIFF,
    "colordiff": T(like=_DIFF, f="--verifymode", v="--difftype --color-mode"),
    "diff3": T(f="-AeE3xXimTa " + _HV + " --text --show-all --ed --show-overlap --overlap-only "
                 "--easy-only --merge --initial-tab --strip-trailing-cr",
               v="-L --label", x="--diff-program"),
    "sdiff": T(f="-abBdEHilstWZ " + _HV + " --text --ignore-blank-lines --minimal "
                 "--ignore-tab-expansion --speed-large-files --ignore-case --left-column "
                 "--suppress-common-lines --expand-tabs --ignore-all-space "
                 "--ignore-space-change --ignore-trailing-space --strip-trailing-cr",
               v="-Iw --ignore-matching-lines --width --tabsize", w="-o --output",
               x="--diff-program"),
    "md5": T(f="-pqrtx", v="-cs"),
    "md5sum": _SUMS, "sha1sum": _SUMS, "sha224sum": _SUMS, "sha256sum": _SUMS,
    "sha384sum": _SUMS, "sha512sum": _SUMS,
    "b2sum": T(like=_SUMS, v="-l --length"),
    "shasum": T(f="-bcpt0sU " + _HV + " --binary --check --text --portable --01 --UNIVERSAL "
                  "--tag --ignore-missing --quiet --status --strict --warn",
                v="-a --algorithm"),
    "cksum": T(f="-cz " + _HV + " --raw --tag --untagged --base64 --check --ignore-missing "
                 "--quiet --status --strict --warn --zero --debug",
               v="-alo --algorithm --length"),
    "sum": T(f="-rs " + _HV + " --sysv"),
    "seq": T(f="-w " + _HV + " --equal-width", v="-fst --format --separator", numeric=True),
    "sleep": T(f=_HV, numeric=True),
    "date": T(f="-jnRu " + _HV + " --utc --universal --rfc-email --debug",
              v="-dfrvz --date --file --reference --rfc-3339", o="-I --iso-8601",
              d="-s --set"),
    "dirname": T(f="-z " + _HV + " --zero"),
    "basename": T(f="-az " + _HV + " --multiple --zero", v="-s --suffix"),
    "realpath": T(f="-eLmPqsz " + _HV + " --canonicalize-existing --canonicalize-missing "
                    "--logical --physical --quiet --strip --no-symlinks --zero",
                  v="--relative-to --relative-base"),
    "readlink": T(f="-efmnqsvz " + _HV + " --canonicalize --canonicalize-existing "
                    "--canonicalize-missing --no-newline --quiet --silent --verbose --zero"),
    "stat": T(f="-LxslnqrF " + _HV + " --dereference --file-system --terse",
              v="-cft --format --printf"),
    "du": T(f="-0abcDHhkLlmPSsxAgnr " + _HV + " --null --all --apparent-size --bytes --total "
              "--dereference-args --human-readable --inodes --dereference --count-links "
              "--no-dereference --separate-dirs --si --summarize --one-file-system",
            v="-BdtXI --block-size --max-depth --threshold --time-style --exclude "
              "--exclude-from --files0-from",
            o="--time"),
    "df": T(f="-ahHiklmgPTncY " + _HV + " --all --human-readable --si --inodes --local "
              "--no-sync --sync --portability --print-type --total",
            v="-Btx --block-size --type --exclude-type", o="--output"),
    "ls": T(f="-aAbBcCdfFgGhHiklLmnNopqQrRsStuUvxXZ1@eEOPW%, " + _HV + " --all --almost-all "
              "--author --escape --ignore-backups --directory --dired --file-type --full-time "
              "--group-directories-first --no-group --human-readable --si "
              "--dereference-command-line --dereference-command-line-symlink-to-dir --inode "
              "--kibibytes --dereference --numeric-uid-gid --literal --hide-control-chars "
              "--show-control-chars --quote-name --reverse --recursive --size --context --zero",
            v="-IwTD --block-size --format --hide --ignore --indicator-style --quoting-style "
              "--sort --time --time-style --tabsize --width",
            o="--color --classify --hyperlink"),
    "file": T(f="-bcdEhiIkLlNnpprSsvzZ0 " + _HV + " --brief --mime --mime-type --mime-encoding "
                "--extension --apple --print0 --keep-going --list --no-buffer --no-dereference "
                "--dereference --no-pad --no-sandbox --preserve-date --raw --special-files "
                "--uncompress --uncompress-noreport --checking-printout --debug",
              v="-eFfmMP --exclude --exclude-quiet --separator --files-from --magic-file "
                "--parameter",
              m="-C --compile"),
    "mktemp": T(f="-dqu " + _HV + " --directory --quiet --dry-run", v="-t --suffix", t="-p",
                o="--tmpdir"),
    "iconv": T(f="-cls " + _HV + " --list --silent --verbose",
               v="-ft --from-code --to-code --byte-subst --widechar-subst --unicode-subst",
               w="-o --output"),
    "base64": T(f="-dDh " + _HV + " --decode --ignore-garbage", v="-biw --break --input --wrap",
                w="-o --output"),
    # system information
    "id": T(f="-AaFGgMnPpruZz " + _HV + " --group --groups --name --real --user --zero "
              "--context"),
    "getconf": T(f="-a", v="-v"),
    "locale": T(f="-aAkmcv " + _HV + " --all-locales --charmaps --category-name "
                  "--keyword-name --verbose"),
    "nproc": T(f="--all " + _HV, v="--ignore"),
    "printenv": T(f="-0 " + _HV + " --null"),
    "ps": T(f="-AacdEefhjLlMmrSTvwXxHyZV " + _HV + " --forest --headers --no-headers "
              "--deselect --cumulative --context --info --lines",
            v="-GgOopqtUuNkCs --format --pid --ppid --sid --tty --user --User --group --Group "
              "--sort --cols --columns --rows --width --quick-pid"),
    "pgrep": _PGREP, "pkill": _PGREP,
    "kill": T(f="-lL " + _HV + " --list --table", v="-sn --signal", operand=_SIGNAL),
    "pwd": T(f="-LP " + _HV + " --logical --physical"),
    "tput": T(f="-SVx", v="-T"),
    "tty": T(f="-s " + _HV + " --silent --quiet"),
    "uname": T(f="-amnoprsvi " + _HV + " --all --kernel-name --nodename --kernel-release "
                 "--kernel-version --machine --processor --hardware-platform "
                 "--operating-system"),
    "uptime": T(f="-psV " + _HV + " --pretty --since --raw"),
    "which": T(f="-asivV " + _HV + " --all --skip-alias --skip-functions --read-alias "
                 "--read-functions --skip-dot --skip-tilde --show-dot --show-tilde --tty-only"),
    "whereis": T(f="-abmsuBMSflq " + _HV),
    "whoami": T(f=_HV),
    "yes": T(f=_HV),
    "sw_vers": T(f="--help ~productName ~productVersion ~productVersionExtra ~buildVersion"),
    "lsof": T(f="-abChKlnNOPRtUvVXwQE " + _HV, v="-cdpukmeA", o="-iFgLorsTxz", d="-D"),
    "watch": T(f="-bcCegprtwxvh " + _HV + " --beep --color --no-color --errexit --chgexit "
                 "--precise --no-title --no-wrap --no-linewrap --exec",
               v="-nq --interval --equexit", o="-d --differences", posix=True),
    # archives and compression
    "gzip": _GZIP, "gunzip": _GZIP, "zcat": _GZIP,
    "bzip2": _BZIP, "bunzip2": _BZIP, "bzcat": _BZIP,
    "xz": _XZ, "unxz": _XZ, "xzcat": _XZ, "lzma": _XZ,
    "zstd": _ZSTD, "unzstd": _ZSTD, "zstdcat": _ZSTD,
    "unzip": T(f="-lptfuvzTnojCXqaBKLMNsUVWDcxZ12hm ~qq ~aa ~UU ~DD " + _HV, v="-dPOI"),
    "zipinfo": T(f="-12smlvhMtTUzZCx " + _HV),
    "tar": T(
        f="-AcdrtuxazjJZvwWkmoOpPSUBGhilMnqy " + _HV + " --create --append --update "
          "--extract --get --list --diff --compare --delete --catenate --concatenate "
          "--test-label --verbose --verify --interactive --confirmation --keep-old-files "
          "--skip-old-files --keep-newer-files --overwrite --overwrite-dir --no-overwrite-dir "
          "--unlink-first --recursive-unlink --no-same-owner --same-owner "
          "--no-same-permissions --same-permissions --preserve-permissions --preserve-order "
          "--preserve --to-stdout --touch --delay-directory-restore "
          "--no-delay-directory-restore --sparse --gzip --gunzip --ungzip --bzip2 --xz --lzip "
          "--lzma --lzop --zstd --compress --uncompress --auto-compress --no-auto-compress "
          "--dereference --hard-dereference --check-links --absolute-names --numeric-owner "
          "--ignore-zeros --ignore-failed-read --ignore-command-error "
          "--no-ignore-command-error --multi-volume --null --no-null --verbatim-files-from "
          "--no-verbatim-files-from --unquote --no-unquote --recursion --no-recursion "
          "--one-file-system --wildcards --no-wildcards --wildcards-match-slash "
          "--no-wildcards-match-slash --anchored --no-anchored --ignore-case --no-ignore-case "
          "--exclude-vcs --exclude-vcs-ignores --exclude-backups --exclude-caches "
          "--exclude-caches-under --exclude-caches-all --utc --full-time --show-defaults "
          "--show-omitted-dirs --show-transformed-names --show-stored-names --no-seek --seek "
          "--block-number --check-device --no-check-device --force-local --read-full-records "
          "--restrict --keep-directory-symlink --clamp-mtime --xattrs --no-xattrs --acls "
          "--no-acls --selinux --no-selinux --posix --old-archive --portability --usage "
          "--fast-read --hfsCompression --nopreserveHFSCompression --mac-metadata "
          "--no-mac-metadata --no-fflags --fflags --nodump --insecure --disable-copyfile "
          "--read-sparse --no-read-sparse --chroot --clear-nochange-fflags --no-safe-writes "
          "--safe-writes --lrzip --lz4 --grzip --incremental",
        v="-bCfHKLNsTVX --file --directory --files-from --exclude-from --exclude --exclude-tag "
          "--exclude-tag-under --exclude-tag-all --exclude-ignore --exclude-ignore-recursive "
          "--blocking-factor --record-size --format --label --tape-length --newer "
          "--after-date --newer-mtime --starting-file --strip-components --transform --xform "
          "--mode --mtime --owner --group --owner-map --group-map --suffix --pax-option "
          "--hole-detection --sparse-version --level --include --options --uid --gid --uname "
          "--gname --passphrase --newer-than --older-than --newer-mtime-than "
          "--older-mtime-than --checkpoint-action --warning --quoting-style --quote-chars "
          "--no-quote-chars --sort",
        o="--one-top-level --totals --backup --checkpoint --occurrence --atime-preserve",
        W="-g --listed-incremental", w="--volno-file --index-file", m="--remove-files",
        x="-IF --use-compress-program --to-command --rsh-command --rmt-command --info-script "
          "--new-volume-script"),
    # scratch writers and file changers (their targets are checked by guard.py)
    "cp": T(f="-abcdfHilLnpPrRsTuvxXZN " + _HV + " --archive --attributes-only --copy-contents "
              "--debug --force --interactive --link --dereference --no-clobber "
              "--no-dereference --parents --recursive --remove-destination "
              "--strip-trailing-slashes --symbolic-link --no-target-directory --verbose "
              "--keep-directory-symlink --one-file-system",
            v="-tS --no-preserve --sparse --suffix --target-directory",
            o="--backup --preserve --reflink --update --context"),
    "mv": T(f="-bfinTuvZh " + _HV + " --exchange --force --interactive --no-clobber --no-copy "
              "--strip-trailing-slashes --no-target-directory --verbose --debug",
            v="-tS --suffix --target-directory", o="--backup --update --context"),
    "rm": T(f="-dfiIPRrvWx " + _HV + " --dir --force --one-file-system --no-preserve-root "
              "--recursive --verbose", o="--interactive --preserve-root"),
    "rmdir": T(f="-pv " + _HV + " --ignore-fail-on-non-empty --parents --verbose"),
    "mkdir": T(f="-pvZ " + _HV + " --parents --verbose", v="-m --mode", o="--context"),
    "touch": T(f="-acfhm " + _HV + " --no-create --no-dereference",
               v="-Adrt --date --reference --time"),
    "ln": T(f="-bdFfhiLnPrsTvw " + _HV + " --directory --force --interactive --logical "
              "--no-dereference --physical --relative --symbolic --no-target-directory "
              "--verbose", v="-St --suffix --target-directory", o="--backup"),
    # Not on the built-in lists; read when a guard.json adds it, so a hidden or abbreviated
    # option cannot make hard links (`--link-dest`). Its folders are checked in guard.py.
    "rsync": T(
        f="-vqcarRbulLkKHpEAXogDtUNOJSnWxyCzPimhs8460IFV " + _HV + " --verbose --quiet "
          "--no-motd --checksum --archive --recursive --relative --no-implied-dirs --backup "
          "--update --inplace --append --append-verify --dirs --old-dirs --mkpath --links "
          "--copy-links --copy-unsafe-links --safe-links --munge-links --copy-dirlinks "
          "--keep-dirlinks --hard-links --perms --executability --acls --xattrs --owner --group "
          "--devices --copy-devices --write-devices --specials --times --atimes --open-noatime "
          "--crtimes --omit-dir-times --omit-link-times --super --fake-super --sparse "
          "--preallocate --dry-run --whole-file --one-file-system --existing --ignore-existing "
          "--remove-source-files --delete --delete-before --delete-during --delete-delay "
          "--delete-after --delete-excluded --ignore-missing-args --delete-missing-args "
          "--ignore-errors --force --partial --delay-updates --prune-empty-dirs --numeric-ids "
          "--ignore-times --size-only --fuzzy --compress --old-compress --new-compress "
          "--cvs-exclude --from0 --protect-args --secluded-args --trust-sender --stats "
          "--8-bit-output --human-readable --progress --itemize-changes --list-only --ipv4 "
          "--ipv6 --blocking-io --msgs2stderr --fsync --apple-xattrs",
        v="-BefTM@ --rsh --rsync-path --info --debug --stderr --backup-dir --suffix --chmod "
          "--chown --usermap --groupmap --timeout --contimeout --block-size --max-delete "
          "--max-size --min-size --max-alloc --partial-dir --temp-dir --compare-dest "
          "--copy-dest --link-dest --compress-choice --zc --compress-level --zl "
          "--skip-compress --checksum-choice --cc --checksum-seed --filter --exclude "
          "--exclude-from --include --include-from --files-from --address --port --sockopts "
          "--outbuf --out-format --log-format --log-file --log-file-format --password-file "
          "--bwlimit --stop-after --stop-at --time-limit --write-batch --only-write-batch "
          "--read-batch --protocol --iconv --modify-window --remote-option --copy-as "
          "--early-input",
        negate=True),
    "chmod": T(f="-cfhHLPRvECNiI " + _HV + " --changes --silent --quiet --verbose "
                 "--no-preserve-root --preserve-root --recursive", v="--reference",
               operand=r"-[rwxXst]+"),
    "chown": T(f="-cfhHLPRvnx " + _HV + " --changes --dereference --no-dereference "
                 "--no-preserve-root --preserve-root --quiet --silent --recursive --verbose",
               v="--from --reference"),
    "chflags": T(f="-fhvxHLPR"),
    "truncate": T(f="-co " + _HV + " --no-create --io-blocks", v="-rs --reference --size"),
    "split": T(f="-dxeu " + _HV + " --elide-empty-files --unbuffered --verbose",
               v="-abClntp --suffix-length --additional-suffix --bytes --line-bytes --lines "
                 "--number --separator",
               o="--numeric-suffixes --hex-suffixes", x="--filter"),
    "csplit": T(f="-ksz " + _HV + " --keep-files --suppress-matched --quiet --silent "
                  "--elide-empty-files", v="-bn --suffix-format --digits", w="-f --prefix"),
    "install": T(f="-bcCdDpsTvMU " + _HV + " --compare --directory --preserve-timestamps "
                   "--strip --no-target-directory --verbose --preserve-context --debug",
                 v="-BfgmoStNlh --group --mode --owner --suffix --target-directory",
                 o="--backup --context", x="--strip-program"),
    "mkfifo": T(f=_HV, v="-m --mode", o="-Z --context"),
    "shred": T(f="-fuvxz " + _HV + " --force --verbose --exact --zero",
               v="-ns --iterations --size --random-source", o="--remove"),
    "link": T(f=_HV), "unlink": T(f=_HV),
    "ditto": T(f="-cxkVvXzj --keepParent --sequesterRsrc --rsrc --norsrc --extattr "
                 "--noextattr --acl --noacl --qtn --noqtn --hfsCompression --nohfsCompression "
                 "--preserveHFSCompression --nopreserveHFSCompression --clone --noclone "
                 "--nocache --password --help",
               v="--arch --bom --zlibCompressionLevel"),
    "patch": T(f="-bcElnNRsStuvZfC " + _HV + " --backup --binary --context --remove-empty-files "
                 "--force --ignore-whitespace --normal --forward --reverse --silent --quiet "
                 "--batch --set-time --set-utc --unified --verbose --posix --dry-run --check "
                 "--no-backup-if-mismatch --backup-if-mismatch --follow-symlinks",
               v="-BdDFioprVxYz --prefix --basename-prefix --directory --ifdef --fuzz --input "
                 "--output --strip --version-control --debug --suffix --read-only "
                 "--reject-format --quoting-style",
               o="--merge", w="-r --reject-file", d="-eg --ed --get"),
    "curl": T(
        f="-afGgIikjlLMnNZpJORSsvqh0123456V#: --anyauth --append --basic --ca-native "
          "--cert-status --compressed --compressed-ssh --create-dirs --crlf --digest --disable "
          "--disable-eprt --disable-epsv --disallow-username-in-url --doh-cert-status "
          "--doh-insecure --fail --fail-early --fail-with-body --false-start --form-escape "
          "--ftp-create-dirs --ftp-pasv --ftp-pret --ftp-skip-pasv-ip --ftp-ssl-ccc "
          "--ftp-ssl-control --get --globoff --haproxy-protocol --head --http0.9 --http1.0 "
          "--http1.1 --http2 --http2-prior-knowledge --http3 --http3-only "
          "--ignore-content-length --include --insecure --ipv4 --ipv6 --junk-session-cookies "
          "--list-only --location --location-trusted --mail-rcpt-allowfails --manual "
          "--metalink --negotiate --netrc --netrc-optional --next --alpn --npn --buffer "
          "--clobber --keepalive --progress-meter --sessionid --ntlm --ntlm-wb --parallel "
          "--parallel-immediate --path-as-is --post301 --post302 --post303 --progress-bar "
          "--proxy-anyauth --proxy-basic --proxy-ca-native --proxy-digest --proxy-http2 "
          "--proxy-insecure --proxy-negotiate --proxy-ntlm --proxy-ssl-allow-beast "
          "--proxy-ssl-auto-client-cert --proxy-tlsv1 --proxytunnel --raw "
          "--remote-header-name --remote-name --remote-name-all --remote-time "
          "--remove-on-error --retry-all-errors --retry-connrefused --sasl-ir --show-error "
          "--silent --socks5-basic --socks5-gssapi --socks5-gssapi-nec --ssl --ssl-allow-beast "
          "--ssl-auto-client-cert --ssl-no-revoke --ssl-reqd --ssl-revoke-best-effort --sslv2 "
          "--sslv3 --styled-output --suppress-connect-headers --tcp-fastopen --tcp-nodelay "
          "--tftp-no-options --tlsv1 --tlsv1.0 --tlsv1.1 --tlsv1.2 --tlsv1.3 --tr-encoding "
          "--trace-ids --trace-time --use-ascii --verbose --xattr --mptcp --out-null "
          "--skip-existing --follow --help --version",
        v="-EbcCdDFPHmoxUQreXYytzTuAw --abstract-unix-socket --aws-sigv4 --cacert --capath "
          "--cert --cert-type --ciphers --connect-timeout --connect-to --continue-at --cookie "
          "--cookie-jar --create-file-mode --crlfile --curves --data --data-ascii "
          "--data-binary --data-raw --data-urlencode --delegation --dns-interface "
          "--dns-ipv4-addr --dns-ipv6-addr --dns-servers --doh-url --dump-header --egd-file "
          "--engine --etag-compare --etag-save --expect100-timeout --form --form-string "
          "--ftp-account --ftp-alternative-to-user --ftp-method --ftp-port --ftp-ssl-ccc-mode "
          "--happy-eyeballs-timeout-ms --haproxy-clientip --header --hostpubmd5 "
          "--hostpubsha256 --interface --ipfs-gateway --json --keepalive-time --key "
          "--key-type --krb --libcurl --limit-rate --local-port --login-options --mail-auth "
          "--mail-from --mail-rcpt --max-filesize --max-redirs --max-time --netrc-file "
          "--noproxy --oauth2-bearer --output --output-dir --parallel-max --parallel-max-host "
          "--pass --pinnedpubkey --preproxy --proxy --proxy-cacert --proxy-capath --proxy-cert "
          "--proxy-cert-type --proxy-ciphers --proxy-crlfile --proxy-header --proxy-key "
          "--proxy-key-type --proxy-pass --proxy-pinnedpubkey --proxy-service-name "
          "--proxy-tls13-ciphers --proxy-tlsauthtype --proxy-tlspassword --proxy-tlsuser "
          "--proxy-user --proxy1.0 --proto --proto-default --proto-redir --pubkey --quote "
          "--random-file --range --rate --referer --request --request-target --resolve "
          "--retry --retry-delay --retry-max-time --sasl-authzid --service-name --socks4 "
          "--socks4a --socks5 --socks5-gssapi-service --socks5-hostname --speed-limit "
          "--speed-time --stderr --telnet-option --tftp-blksize --time-cond --tls-max "
          "--tls13-ciphers --tlsauthtype --tlspassword --tlsuser --trace --trace-ascii "
          "--trace-config --upload-file --url --url-query --user --user-agent --variable "
          "--write-out --ech --ip-tos --vlan-priority --sigalgs --upload-flags --knownhosts "
          "--unix-socket",
        w="--hsts --alt-svc --ssl-sessions", d="-K --config", negate=True, expand=True),
    "wget": T(
        f="-VhbqvFcNSEHLkKmprx46 ~nv ~nc ~nd ~nH ~np " + _HV + " --background --quiet "
          "--verbose --no-verbose --force-html --no-clobber --continue --show-progress "
          "--timestamping --no-if-modified-since --no-use-server-timestamps --server-response "
          "--spider --random-wait --no-proxy --no-dns-cache --inet4-only --inet6-only "
          "--ask-password --no-iri --unlink --no-directories --force-directories "
          "--no-host-directories --protocol-directories --adjust-extension --no-cache "
          "--no-cookies --keep-session-cookies --ignore-length --save-headers "
          "--content-disposition --content-on-error --auth-no-challenge --https-only "
          "--no-check-certificate --no-hsts --no-remove-listing --no-glob --no-passive-ftp "
          "--preserve-permissions --retr-symlinks --recursive --delete-after --convert-links "
          "--convert-file-only --backup-converted --mirror --page-requisites "
          "--strict-comments --follow-ftp --span-hosts --relative --no-parent "
          "--retry-connrefused --trust-server-names --no-warc-compression --no-warc-digests "
          "--no-warc-keep-log --warc-cdx --debug -d",
        v="-oaOPTwQUtlARDIXiB --output-file --append-output --output-document "
          "--directory-prefix --start-pos --progress --timeout --dns-timeout --connect-timeout "
          "--read-timeout --wait --waitretry --quota --bind-address --limit-rate "
          "--restrict-file-names --prefer-family --user --password --local-encoding "
          "--remote-encoding --cut-dirs --default-page --http-user --http-password "
          "--load-cookies --header --compression --max-redirect --proxy-user "
          "--proxy-password --referer --user-agent --post-data --post-file --method "
          "--body-data --body-file --secure-protocol --certificate --certificate-type "
          "--private-key --private-key-type --ca-certificate --ca-directory --crl-file "
          "--pinnedpubkey --random-file --egd-file --ciphers --ftp-user --ftp-password "
          "--level --accept --reject --accept-regex --reject-regex --regex-type --domains "
          "--exclude-domains --follow-tags --ignore-tags --include-directories "
          "--exclude-directories --tries --retry-on-http-error --backups --input-file --base "
          "--warc-header --warc-max-size --warc-dedup --report-speed",
        w="--save-cookies --hsts-file --rejected-log --warc-file", t="--warc-tempdir",
        x="--use-askpass", d="-e --execute --config"),
}


# --------------------------------------------------------- linters, formatters, build tools

def _has(texts, *names):
    return any(t == n or t.startswith(n + "=") for t in texts for n in names)


def _values(texts, *names):
    out = []
    for k, t in enumerate(texts):
        for n in names:
            if t == n and k + 1 < len(texts):
                out.append(texts[k + 1])
            elif t.startswith(n + "="):
                out.append(t[len(n) + 1:])
    return out


def _sub(texts, values=()):
    """The first word that is not an option (or an option's value): the subcommand."""
    skip = False
    for t in texts:
        if skip:
            skip = False
        elif t in values:
            skip = True
        elif not t.startswith(("-", "+")):
            return t
    return None


def _ruff(texts):
    sub = _sub(texts, ("--config", "--cache-dir"))
    if _has(texts, "--config"):
        return "--config", "`ruff check` without --fix and without --config"
    if sub == "format" and not _has(texts, "--check", "--diff"):
        return "format", "`ruff format --check` or `ruff format --diff`"
    if sub == "clean":
        return "clean", "`ruff check`"
    for t in texts:
        if t.startswith(("--fix", "--add-noqa")):
            return t.split("=")[0], "`ruff check` without --fix"
    return None, None


def _black_like(texts, checks):
    plain = [t for t in texts if not t.startswith("-")]
    if _has(texts, *checks) or (not plain and "-" in texts):
        return None
    return "(without " + " or ".join(checks[:2]) + ")"


def _tsc(texts):
    low = [t.lower() for t in texts]
    for name in ("--build", "-b", "--init"):
        if name in low:
            return name
    if any(t in low for t in _TSC_INFO):
        return None
    # A boolean option may be followed by `true` or `false`; the last one given wins.
    flags = {"--noemit": False, "--incremental": False}
    k = 0
    while k < len(low):
        name, eq, value = low[k].partition("=")
        if name in flags:
            if eq:
                flags[name] = value != "false"
            elif k + 1 < len(low) and low[k + 1] in ("true", "false"):
                flags[name] = low[k + 1] == "true"
                k += 1
            else:
                flags[name] = True
        k += 1
    if flags["--incremental"]:
        return "--incremental"
    return None if flags["--noemit"] else "(without --noEmit)"


def _flake8_outputs(texts):
    out = []
    for k, t in enumerate(texts):
        name, eq, value = t.partition("=")
        if len(name) >= 8 and "--output-file".startswith(name):
            out += [value] if eq else texts[k + 1:k + 2]
    return out


def _pylint_outputs(texts):
    out = _values(texts, "--output")
    for value in _values(texts, "--output-format", "-f"):
        out += [part.split(":", 1)[1] for part in value.split(",") if ":" in part]
    return out


def _golangci(texts):
    sub = _sub(texts)
    if _has(texts, "--fix"):
        return "--fix"
    if sub == "fmt" and not _has(texts, "--diff", "-d"):
        return "fmt"
    if sub == "cache" and "clean" in texts:
        return "cache clean"
    return None


def _golangci_outputs(texts):
    out = []
    for k, t in enumerate(texts):
        name, eq, value = t.partition("=")
        if re.fullmatch(r"--output\.[a-z-]+\.path", name):
            out += [value] if eq else texts[k + 1:k + 2]
    return [p for p in out if p not in ("stdout", "stderr")]


def _cargo(texts):
    sub = _sub(texts, ("-C", "--config", "-Z", "--color", "--manifest-path"))
    if sub == "fmt" and not _has(texts, "--check"):
        return "fmt"
    if sub == "fix":
        return "fix"
    if sub == "clippy" and _has(texts, "--fix"):
        return "clippy --fix"
    return None


def _go(texts):
    sub = _sub(texts)
    if sub == "fmt" and "-n" not in texts:
        return "fmt"
    if sub == "fix":
        return "fix"
    return None


def _go_outputs(texts):
    return _values(texts, "-o", "--o") if _sub(texts) in ("build", "test") else []


def _deno(texts):
    sub = _sub(texts)
    if sub == "fmt" and not _has(texts, "--check"):
        return "fmt"
    if sub == "lint" and _has(texts, "--fix"):
        return "lint --fix"
    return None


def _cov_outputs(texts):
    return [v.split(":", 1)[1] for v in _values(texts, "--cov-report") if ":" in v]


def _vitest_outputs(texts):
    out = _values(texts, "--outputFile", "--coverageDirectory", "--coverage.reportsDirectory")
    out += [t.split("=", 1)[1] for t in texts if t.startswith("--outputFile.") and "=" in t]
    return out


_OUT = ("-o", "--output-file")
# base -> (write form of texts or None, output files of texts, the check form to suggest).
LINTERS = {
    "ruff": (lambda ts: _ruff(ts)[0], lambda ts: _values(ts, *_OUT),
             "`ruff check` without --fix, or `ruff format --check`/`--diff`"),
    "eslint": (lambda ts: next((n for n in ("--fix", "--init") if _has(ts, n)), None),
               lambda ts: _values(ts, *_OUT, "--cache-location")
               + ([".eslintcache"] if "--cache" in ts and not _has(ts, "--cache-location") else []),
               "`eslint` without --fix"),
    "prettier": (lambda ts: "--write" if _has(ts, "--write", "-w") else None,
                 lambda ts: _values(ts, "--cache-location"),
                 "`prettier --check`, `-c` or `--list-different`"),
    "black": (lambda ts: _black_like(ts, ("--check", "--diff", "-c", "--code", "--version",
                                          "-h", "--help")),
              lambda ts: [], "`black --check` or `black --diff`"),
    "isort": (lambda ts: _black_like(ts, ("--check-only", "--diff", "--check", "-c", "-d",
                                          "--stdout", "--show-config", "--show-files",
                                          "--version", "-V", "-h", "--help")),
              lambda ts: [], "`isort --check-only` or `isort --diff`"),
    "rustfmt": (lambda ts: None if (_has(ts, "--check", "--print-config", "--version", "-V",
                                         "--help", "-h") or "stdout" in _values(ts, "--emit")
                                    or not _sub(ts, ("--edition", "--emit", "--config-path",
                                                     "--config", "--color",
                                                     "--style-edition")))
                else "(without --check)",
                lambda ts: [], "`rustfmt --check`"),
    "gofmt": (lambda ts: next((t for t in ts if re.fullmatch(r"--?w(=(true|t|1|TRUE|True|T))?", t)),
                              None),
              lambda ts: [], "`gofmt -l` or `gofmt -d`"),
    "shfmt": (lambda ts: next((t for t in ts if t == "--write" or t.startswith("--write=")
                               or re.fullmatch(r"-[a-z]*w[a-z]*", t)), None),
              lambda ts: [], "`shfmt -d` or `shfmt -l`"),
    "biome": (lambda ts: next((n for n in ("--write", "--fix", "--apply", "--apply-unsafe")
                               if _has(ts, n)), None) or
              (_sub(ts) if _sub(ts) in ("init", "clean") else None),
              lambda ts: [], "`biome check`, `biome lint` or `biome ci` without --write/--fix"),
    "stylelint": (lambda ts: "--fix" if _has(ts, "--fix") else None,
                  lambda ts: _values(ts, *_OUT, "--cache-location"), "`stylelint` without --fix"),
    "markdownlint": (lambda ts: "--fix" if _has(ts, "--fix", "-f") else None,
                     lambda ts: _values(ts, "-o", "--output"), "`markdownlint` without --fix"),
    "markdownlint-cli2": (lambda ts: "--fix" if _has(ts, "--fix") else None,
                          lambda ts: [], "`markdownlint-cli2` without --fix"),
    "tsc": (_tsc, lambda ts: _values([t.lower() if t.startswith("-") else t for t in ts],
                                     "--outdir", "--outfile", "--declarationdir",
                                     "--tsbuildinfofile", "--generatetrace"),
            "`tsc --noEmit`"),
    "mypy": (lambda ts: "--install-types" if _has(ts, "--install-types") else None,
             lambda ts: _values(ts, "--html-report", "--txt-report", "--xml-report",
                                "--cobertura-xml-report", "--linecount-report",
                                "--linecoverage-report", "--lineprecision-report",
                                "--any-exprs-report", "--xslt-html-report",
                                "--xslt-txt-report", "--junit-xml"),
             "`mypy` without --install-types"),
    "pyright": (lambda ts: next((n for n in ("--createstub", "--writebaseline") if _has(ts, n)),
                                None),
                lambda ts: [], "`pyright` without --createstub/--writebaseline"),
    "flake8": (lambda ts: None, _flake8_outputs, ""),
    "pylint": (lambda ts: None, _pylint_outputs, ""),
    "golangci-lint": (_golangci, _golangci_outputs, "`golangci-lint run` without --fix"),
    "cargo": (_cargo, lambda ts: [], "`cargo fmt --check` or `cargo clippy` without --fix"),
    "go": (_go, _go_outputs, "`gofmt -l` or `go vet`"),
    "deno": (_deno, lambda ts: [], "`deno fmt --check` or `deno lint` without --fix"),
    "dotnet": (lambda ts: "format" if _sub(ts) == "format" and not _has(
        ts, "--verify-no-changes") else None, lambda ts: [],
        "`dotnet format --verify-no-changes`"),
    "mix": (lambda ts: "format" if _sub(ts) == "format" and not _has(
        ts, "--check-formatted", "--dry-run") else None, lambda ts: [],
        "`mix format --check-formatted`"),
    "swift": (lambda ts: "format --in-place" if _sub(ts) == "format" and _has(
        ts, "-i", "--in-place") else None, lambda ts: [], "`swift format` without --in-place"),
    "pytest": (lambda ts: None,
               lambda ts: _values(ts, "--junitxml", "--junit-xml", "--basetemp", "--report-log",
                                  "--html") + _cov_outputs(ts), ""),
    "jest": (lambda ts: None, _vitest_outputs, ""),
    "vitest": (lambda ts: None, _vitest_outputs, ""),
}
LINTERS["vue-tsc"] = LINTERS["tsc"]
# Tools whose write form is a flag: a word the guard cannot read could be that flag.
FLAG_WRITERS = {"ruff", "eslint", "prettier", "black", "isort", "rustfmt", "gofmt", "shfmt",
                "biome", "stylelint", "markdownlint", "markdownlint-cli2", "tsc", "vue-tsc",
                "mypy", "pyright", "golangci-lint"}


def lint_check(base, texts):
    """(write form or None, output files, check form hint) for a linter, formatter or
    build tool on LINTERS; texts are its readable arguments."""
    write, outputs, hint = LINTERS[base]
    return write(texts), outputs(texts), hint


# Folders a tool writes into (its cache), checked as tree targets in every mode.
TREE_OUTPUTS = {"ruff": ("--cache-dir",)}
# Write forms that change no file themselves but can turn on settings that do.
FORM_NOTES = {("ruff", "--config"): "can set options (such as `fix = true`) the guard cannot see"}


def tree_outputs(base, texts):
    return _values(texts, *TREE_OUTPUTS.get(base, ()))


def lint_reason(base, form, hint):
    """Why a write form of a linter is denied outside dev, naming its check form."""
    note = FORM_NOTES.get((base, form), "changes files")
    return f"`{base} {form}` {note}; in this role run only its check form ({hint})."


# ------------------------------------------------------------------------------ claude

# `claude` is on no built-in list. When guard.json adds it, only these forms run, since any
# other form (a prompt, a session flag, another subcommand) starts or changes a Claude Code
# session the guard does not cover. Each `claude plugin` subcommand maps to its (flags,
# options with a value); unknown options are denied.
CLAUDE_INFO = (["--version"], ["--help"])
CLAUDE_PLUGIN = {
    "validate": ("-h --help --json --strict", "--profile"),
    "test": ("-h --help", ""),
    "list": ("-h --help --json --available --data-size", ""),
}
CLAUDE_RULE = ("`claude` may run only as `claude plugin validate|test|list`, `claude --version` or "
               "`claude --help` (guard rule for an allowed `claude`); other forms start or change a "
               "Claude Code session the guard does not cover, so only the user runs them.")


def claude_allowed(texts):
    """Whether `claude` with these argument texts (None for unreadable) is a permitted form."""
    if None in texts:
        return False
    if texts in CLAUDE_INFO:
        return True
    if len(texts) < 2 or texts[0] != "plugin" or texts[1] not in CLAUDE_PLUGIN:
        return False
    flags, valued = (set(s.split()) for s in CLAUDE_PLUGIN[texts[1]])
    rest = iter(texts[2:])
    for text in rest:
        if text == "--":
            break
        if not text.startswith("-"):
            continue
        name, eq, _ = text.partition("=")
        if name in valued:
            if not eq and next(rest, None) is None:
                return False
        elif text not in flags:
            return False
    return True

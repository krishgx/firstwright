"""A small reader for POSIX shell command lines, for the guard.

It reads a command line the way the shell does, without running anything:
quotes and backslashes are removed, `$(...)`, backticks, `<(...)`, subshells,
groups, control keywords and heredocs are followed, and every simple command
(including those nested in substitutions) is listed in execution order.
What it cannot read raises ParseError, so the guard can fail closed.

A word is a list of segments: ("lit", text), ("var", name), ("sub", [Command])
for a command substitution, or ("dyn", None) for any other expansion.
"""

import os
import re


class ParseError(Exception):
    """The command line cannot be read reliably."""


_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_BRACE = re.compile(r"\{[^{}\s]*(,|\.\.)[^{}\s]*\}")
_GLOB = re.compile(r"[*?]|\[[^\]]+\]")
_STOP = set(" \t\n;&|()<>")
_REDIRECTS = ("&>>", "&>", ">>", ">|", ">&", "<<<", "<<-", "<<", "<&", "<>", ">", "<")


def expand_tilde(path):
    """`path` with a leading `~` replaced by HOME when set, as bash (and Git Bash) does.

    Without HOME, and for `~user`, the platform default applies (USERPROFILE on Windows).
    """
    home = os.environ.get("HOME")
    if home and path[:1] == "~" and (len(path) == 1 or path[1] in "/" + os.sep):
        return (home.rstrip("/" + os.sep) + path[1:]) or home
    return os.path.expanduser(path)

OPENERS = {"if", "while", "until", "{"}
CLOSERS = {"fi", "done", "}"}
PASSING = {"then", "else", "elif", "do", "!"}
LOOPS = {"for", "select"}


class Word:
    __slots__ = ("brace", "glob", "raw", "segs")

    def __init__(self, raw=""):
        self.segs = []
        self.raw = raw
        self.glob = False
        self.brace = False

    @classmethod
    def literal_word(cls, text):
        word = cls(text)
        word.segs.append(("lit", text))
        return word

    def add(self, text):
        if self.segs and self.segs[-1][0] == "lit":
            self.segs[-1] = ("lit", self.segs[-1][1] + text)
        else:
            self.segs.append(("lit", text))

    @property
    def keyword(self):
        """The raw text when the word is plain unquoted text (a candidate reserved word)."""
        return self.raw if re.fullmatch(r"[A-Za-z!{}\[\]]+", self.raw) else None


class Command:
    """One simple command: its words, redirections and heredoc or herestring input."""

    def __init__(self, depth, lead, pipe_in):
        self.words = []
        self.redirs = []  # (op, Word); op is one of < > >> >| &> &>> <> >&
        self.stdin_docs = []  # heredoc/herestring text, or None when it has expansions
        self.depth = depth  # > 0 inside a subshell, group, loop, condition or substitution
        self.lead = lead  # first command of an and-or list
        self.pipe_in = pipe_in
        self.end = ""  # the separator after it


class Shell:
    """The parse result: every command in order, names bound by expansions, and the
    names of functions the text defines (None for a name it cannot read)."""

    def __init__(self):
        self.cmds = []
        self.bound = set()
        self.functions = set()


def parse(text):
    shell = Shell()
    _Parser(text, shell).parse_list(None, 0)
    return shell


class _Parser:
    def __init__(self, text, shell):
        self.s = text
        self.i = 0
        self.shell = shell
        self.pending = []  # (Command, delimiter, strip_tabs, quoted)

    # ---------------------------------------------------------------- lists

    def parse_list(self, stop, depth):
        s = self.s
        # "fn": a function definition's name was just read, so the next command is its
        # body (zsh also takes a simple command there), which never runs at top level.
        state = {"cmd": None, "ctl": 0, "lead": True, "pipe": False, "fn": False}

        def current():
            if state["cmd"] is None:
                nested = state["ctl"] or state["fn"]
                state["cmd"] = Command(depth + (1 if nested else 0), state["lead"], state["pipe"])
                state["fn"] = False
            return state["cmd"]

        def finish(sep):
            cmd = state["cmd"]
            if cmd is not None:
                cmd.end = sep
                self.shell.cmds.append(cmd)
            state["cmd"] = None
            state["lead"] = sep in ("", ";", "\n", "&")
            state["pipe"] = sep in ("|", "|&")

        while True:
            if self.i >= len(s):
                if stop:
                    raise ParseError(f"missing '{stop}'")
                finish("")
                self.read_heredocs()
                return
            c = s[self.i]
            nxt = s[self.i + 1:self.i + 2]
            if c in " \t":
                self.i += 1
            elif c == "\\" and nxt == "\n":
                self.i += 2
            elif c == "#":
                end = s.find("\n", self.i)
                self.i = len(s) if end < 0 else end
            elif c == ")":
                if stop != ")":
                    raise ParseError("unexpected ')'")
                finish(")")
                self.i += 1
                return
            elif c == "\n":
                finish("\n")
                self.i += 1
                self.read_heredocs()
            elif c == ";":
                if nxt in (";", "&"):
                    raise ParseError("`case` clauses are not supported")
                finish(";")
                self.i += 1
            elif c == "&" and nxt == "&":
                finish("&&")
                self.i += 2
            elif c == "&" and nxt != ">":
                finish("&")
                self.i += 1
            elif c == "|":
                sep = "||" if nxt == "|" else "|&" if nxt == "&" else "|"
                finish(sep)
                self.i += len(sep)
            elif c in "<>" and nxt == "(":
                self.i += 2
                current().words.append(self.substitution(")", depth + 1))
            elif c in "<>&":
                self.redirect(current(), None, depth)
            elif c == "(":
                cmd = state["cmd"]
                if cmd is not None and cmd.words:
                    # `name()` starts a function definition. The name is dropped and the
                    # body is read as nested (depth + 1): it runs later, if ever, so
                    # nothing in it is certain at top level.
                    rest = s[self.i + 1:].lstrip(" \t")
                    if not rest.startswith(")"):
                        raise ParseError("unexpected '('")
                    self.shell.functions.add(_literal(cmd.words[-1]))
                    self.i = len(s) - len(rest) + 1
                    state["cmd"] = None
                    state["fn"] = True
                elif s.startswith("((", self.i) and self.arith_end(self.i + 2) is not None:
                    end = self.arith_end(self.i + 2)
                    self.arith(self.s[self.i + 2:end - 1], depth + 1)
                    self.i = end + 1
                    current().words.append(Word.literal_word("(("))
                else:
                    self.i += 1
                    current()
                    self.parse_list(")", depth + 1)
            else:
                word, fd = self.read_word(depth)
                if fd:
                    self.redirect(current(), word, depth)
                    continue
                cmd = state["cmd"]
                if cmd is None or not cmd.words:
                    kw = word.keyword
                    if kw in OPENERS:
                        state["ctl"] += 1
                        continue
                    if kw in CLOSERS:
                        state["ctl"] = max(0, state["ctl"] - 1)
                        continue
                    if kw in PASSING:
                        continue
                    if kw == "case":
                        raise ParseError("`case` is not supported")
                    if kw == "function":
                        self.skip_blanks()
                        self.shell.functions.add(_literal(self.read_word(depth)[0]))
                        m = re.match(r"[ \t]*\([ \t]*\)", s[self.i:])
                        if m:
                            self.i += m.end()
                        state["fn"] = True
                        continue
                    if kw == "[[":
                        current().words.append(word)
                        self.double_bracket(depth)
                        continue
                    if kw in LOOPS:
                        current().words.append(word)
                        state["ctl"] += 1
                        self.skip_blanks()
                        if self.s.startswith("((", self.i):
                            end = self.arith_end(self.i + 2)
                            if end is None:
                                raise ParseError("unclosed '(('")
                            self.arith(self.s[self.i + 2:end - 1], depth + 1)
                            self.i = end + 1
                        continue
                current().words.append(word)

    def skip_blanks(self):
        while self.i < len(self.s) and self.s[self.i] in " \t":
            self.i += 1

    def double_bracket(self, depth):
        """Skip a `[[ ... ]]` test, whose < > ( ) && || are operators, keeping substitutions."""
        s = self.s
        while True:
            self.skip_blanks()
            if self.i >= len(s):
                raise ParseError("missing ']]'")
            if s.startswith("]]", self.i) and (self.i + 2 >= len(s) or s[self.i + 2] in _STOP):
                self.i += 2
                return
            if s[self.i] in "<>()&|\n":
                self.i += 1
            else:
                self.read_word(depth + 1)

    # ---------------------------------------------------------------- redirections

    def redirect(self, cmd, fd_word, depth):
        s = self.s
        op = next(o for o in _REDIRECTS if s.startswith(o, self.i))
        self.i += len(op)
        self.skip_blanks()
        if self.i >= len(s) or s[self.i] in "\n;&|()<>":
            raise ParseError(f"'{op}' has no target")
        target, _ = self.read_word(depth, allow_fd=False)
        if op in ("<<", "<<-"):
            quoted = any(q in target.raw for q in "'\"\\")
            delim = "".join(v for k, v in target.segs if k == "lit") if quoted else target.raw
            self.pending.append((cmd, delim, op == "<<-", quoted))
        elif op == "<<<":
            cmd.stdin_docs.append(_literal(target))
        elif op in (">&", "<&"):
            text = _literal(target)
            if op == ">&" and not (text is not None and re.fullmatch(r"[0-9]*-?", text)):
                cmd.redirs.append((">&", target))
        else:
            cmd.redirs.append((op, target))

    def read_heredocs(self):
        s = self.s
        for cmd, delim, strip, quoted in self.pending:
            lines = []
            while self.i < len(s):
                end = s.find("\n", self.i)
                line = s[self.i:] if end < 0 else s[self.i:end]
                self.i = len(s) if end < 0 else end + 1
                if (line.lstrip("\t") if strip else line) == delim:
                    break
                lines.append(line)
            body = "\n".join(lines)
            if quoted:
                cmd.stdin_docs.append(body)
            else:
                sub = _Parser(body, self.shell)
                word = Word(body)
                sub.read_dq(word, cmd.depth + 1, closing=None)
                cmd.stdin_docs.append(_literal(word))
        self.pending = []

    # ---------------------------------------------------------------- words

    def read_word(self, depth, allow_fd=True):
        """The next word; the flag says it is an fd number before a redirection (`2>`)."""
        s = self.s
        start = self.i
        word = Word()
        unquoted = []
        while self.i < len(s):
            c = s[self.i]
            if c in _STOP:
                break
            if c == "\\":
                nxt = s[self.i + 1:self.i + 2]
                if nxt != "\n":
                    word.add(nxt)
                    unquoted.append("\0")
                self.i += 2
            elif c == "'":
                end = s.find("'", self.i + 1)
                if end < 0:
                    raise ParseError("unclosed single quote")
                word.add(s[self.i + 1:end])
                unquoted.append("\0")
                self.i = end + 1
            elif c == '"':
                self.i += 1
                self.read_dq(word, depth, closing='"')
                unquoted.append("\0")
            elif c == "$":
                self.read_dollar(word, depth)
                unquoted.append("\0")
            elif c == "`":
                self.read_backtick(word, depth)
                unquoted.append("\0")
            elif c == "~" and self.i == start:
                # The tilde prefix runs to the first `/`. `~+`, `~-` and `~N` name the
                # shell's current, previous and stacked folders, which only the running
                # shell knows; a quoted or expanded prefix is not expanded at all.
                m = re.match(r"~([^/" + re.escape("".join(_STOP)) + r"]*)", s[self.i:])
                prefix = m.group(1)
                if re.fullmatch(r"[+-]?[0-9]*", prefix) and prefix:
                    word.segs.append(("dyn", None))
                    self.i += len(m.group(0))
                elif re.fullmatch(r"[A-Za-z0-9_.-]*", prefix):
                    word.add(expand_tilde(m.group(0)))
                    self.i += len(m.group(0))
                else:
                    word.add("~")
                    unquoted.append("~")
                    self.i += 1
            else:
                word.add(c)
                unquoted.append(c)
                self.i += 1
        word.raw = s[start:self.i]
        plain = "".join(unquoted)
        word.glob = bool(_GLOB.search(plain))
        word.brace = bool(_BRACE.search(plain))
        is_fd = (
            allow_fd
            and self.i < len(s)
            and s[self.i] in "<>"
            and re.fullmatch(r"[0-9]+|\{[A-Za-z_]\w*\}", word.raw) is not None
        )
        return word, is_fd

    def read_dq(self, word, depth, closing):
        """Double-quoted text up to `closing` (None: to the end, as in a heredoc body)."""
        s = self.s
        while self.i < len(s):
            c = s[self.i]
            if closing and c == closing:
                self.i += 1
                return
            if c == "\\":
                nxt = s[self.i + 1:self.i + 2]
                if nxt in ("$", "`", '"', "\\"):
                    word.add(nxt)
                    self.i += 2
                elif nxt == "\n":
                    self.i += 2
                else:
                    word.add("\\")
                    self.i += 1
            elif c == "$":
                self.read_dollar(word, depth)
            elif c == "`":
                self.read_backtick(word, depth)
            else:
                word.add(c)
                self.i += 1
        if closing:
            raise ParseError("unclosed double quote")

    def read_dollar(self, word, depth):
        s = self.s
        i = self.i
        nxt = s[i + 1:i + 2]
        if nxt == "(":
            if s.startswith("((", i + 1):
                end = self.arith_end(i + 3)
                if end is not None:
                    self.arith(s[i + 3:end - 1], depth + 1)
                    self.i = end + 1
                    word.segs.append(("dyn", None))
                    return
            self.i = i + 2
            word.segs.extend(self.substitution(")", depth + 1).segs)
        elif nxt == "{":
            end = _matching_brace(s, i + 2)
            if end is None:
                raise ParseError("unclosed '${'")
            body = s[i + 2:end]
            self.i = end + 1
            if _NAME.fullmatch(body):
                word.segs.append(("var", body))
                return
            m = re.match(r"[#!]?([A-Za-z_]\w*)", body)
            if m and re.match(r"\s*:?[=]", body[m.end():]):
                self.shell.bound.add(m.group(1))
            inner = _Parser(body, self.shell)
            inner.read_dq(Word(), depth + 1, closing=None)
            word.segs.append(("dyn", None))
        elif nxt == "'":
            j = i + 2
            while j < len(s) and s[j] != "'":
                j += 2 if s[j] == "\\" else 1
            if j >= len(s):
                raise ParseError("unclosed $'...'")
            body = s[i + 2:j]
            self.i = j + 1
            if "\\" in body:
                word.segs.append(("dyn", None))
            else:
                word.add(body)
        elif nxt == '"':
            self.i = i + 2
            self.read_dq(word, depth, closing='"')
        elif nxt and (nxt.isalpha() or nxt == "_"):
            m = _NAME.match(s, i + 1)
            word.segs.append(("var", m.group(0)))
            self.i = m.end()
        elif nxt and nxt in "0123456789@*#?$!-":
            word.segs.append(("dyn", None))
            self.i = i + 2
        else:
            word.add("$")
            self.i = i + 1

    def read_backtick(self, word, depth):
        s = self.s
        j = self.i + 1
        buf = []
        while j < len(s) and s[j] != "`":
            if s[j] == "\\" and s[j + 1:j + 2] in ("`", "\\", "$"):
                buf.append(s[j + 1])
                j += 2
            else:
                buf.append(s[j])
                j += 1
        if j >= len(s):
            raise ParseError("unclosed backtick")
        self.i = j + 1
        before = len(self.shell.cmds)
        _Parser("".join(buf), self.shell).parse_list(None, depth + 1)
        word.segs.append(("sub", self.shell.cmds[before:]))

    def substitution(self, stop, depth):
        """A `$(...)`, `<(...)` or `>(...)` body read in place, as a word of one segment."""
        before = len(self.shell.cmds)
        self.parse_list(stop, depth)
        word = Word("$(...)")
        word.segs.append(("sub", self.shell.cmds[before:]))
        return word

    def arith_end(self, start):
        """Index of the final ')' of `((...))` opened before `start`, or None when not arithmetic."""
        level = 0
        s = self.s
        j = start
        while j < len(s):
            c = s[j]
            if c == "(":
                level += 1
            elif c == ")":
                if level == 0:
                    return j + 1 if s[j + 1:j + 2] == ")" else None
                level -= 1
            elif c in "'\"`;\n|&<>":
                if c in "<>" and s[j + 1:j + 2] != "(":
                    j += 1
                    continue
                return None
            j += 1
        return None

    def arith(self, body, depth):
        """Arithmetic text: names in it may be assigned; substitutions in it still run."""
        self.shell.bound.update(_IDENT.findall(body))
        _Parser(body, self.shell).read_dq(Word(), depth, closing=None)


def _matching_brace(s, start):
    level = 1
    j = start
    while j < len(s):
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == "'":
            end = s.find("'", j + 1)
            if end < 0:
                return None
            j = end + 1
            continue
        if c == "{":
            level += 1
        elif c == "}":
            level -= 1
            if level == 0:
                return j
        j += 1
    return None


def _literal(word):
    if word.brace or any(kind != "lit" for kind, _ in word.segs):
        return None
    return "".join(v for _, v in word.segs)

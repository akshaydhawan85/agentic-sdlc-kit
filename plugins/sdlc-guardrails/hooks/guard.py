#!/usr/bin/env python3
"""PreToolUse guard hook for Claude Code.

Reads one hook event as JSON on stdin. When a rule in rules.json matches the
tool call, prints a "deny" or "ask" decision and exits 0. Otherwise prints
nothing, which hands the call back to Claude Code's normal permission flow.

The guard never returns an allow decision. It can only make the permission flow stricter.

Shell commands are tokenised with a small bash-aware lexer (quotes, escapes,
$(...), backticks, process substitution, heredocs, ANSI-C strings), split on
&&, ||, ;, |, & and newlines, then unwrapped: sudo/env/nohup/time/xargs/...,
leading VAR=value assignments, full paths, `bash -c`, `eval`, `ssh host cmd`
and `find -exec`. Rules match the resulting simple commands.

Standard library only. Python 3.11+.
"""

from __future__ import annotations

import contextlib
import fnmatch
import functools
import glob as globlib
import itertools
import json
import os
import posixpath
import re
import shlex
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

RULES_PATH = Path(__file__).with_name("rules.json")
LOG_ENV = "SDLC_GUARD_LOG"
MAX_INPUT_BYTES = 64 * 1024 * 1024
MAX_COMMAND_CHARS = 100_000
MAX_DEPTH = 8
MAX_GLOB_MATCHES = 200

# Built-in fail-closed reasons. They describe the guard itself, so they are not in rules.json.
E_INPUT = "GUARD-E01"
E_PARSE = "GUARD-E02"
E_RULES = "GUARD-E03"
E_INTERNAL = "GUARD-E04"

FILE_TOOLS = {
    "Read": ("file_path",),
    "Edit": ("file_path",),
    "MultiEdit": ("file_path",),
    "Write": ("file_path",),
    "NotebookEdit": ("notebook_path",),
    "Grep": (),
}
KNOWN_TOOLS = frozenset({"Bash", *FILE_TOOLS})


# --------------------------------------------------------------------------- shell lexer


class ShellSyntaxError(ValueError):
    """The command could not be tokenised with confidence."""


@dataclass
class RawCommand:
    words: list[str] = field(default_factory=list)
    redirects: list[tuple[str, str]] = field(default_factory=list)
    heredoc: str = ""
    substitutions: list[list[list[RawCommand]]] = field(default_factory=list)


Pipelines = list[list[RawCommand]]

_REDIRECT_OPS = ("&>>", "&>", "<<<", "<<-", "<<", "<>", "<&", ">>", ">&", ">|", "<", ">")
_CONTROL_OPS = ("&&", "||", ";;", "|&", ";", "|", "&", "(", ")")
_ANSI_SIMPLE = {
    "n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v",
    "e": "\x1b", "E": "\x1b", "\\": "\\", "'": "'", '"': '"', "?": "?",
}  # fmt: skip
_ANSI_NUMERIC = re.compile(r"x([0-9a-fA-F]{1,2})|u([0-9a-fA-F]{1,4})|U([0-9a-fA-F]{1,8})|([0-7]{1,3})")


class _State:
    """Mutable lexer state for one parse level."""

    def __init__(self) -> None:
        self.pipelines: Pipelines = []
        self.pipeline: list[RawCommand] = []
        self.cmd = RawCommand()
        self.buf: list[str] = []
        self.in_word = False
        self.quoted = False
        self.pending_redirect: str | None = None
        self.heredocs: list[tuple[str, bool, bool, RawCommand]] = []
        self.after_pipe = False

    def add(self, text: str, *, quoted: bool = False) -> None:
        self.buf.append(text)
        self.in_word = True
        self.quoted = self.quoted or quoted
        self.after_pipe = False

    def word_is_fd(self) -> bool:
        return self.in_word and not self.quoted and "".join(self.buf).isdigit()

    def drop_word(self) -> None:
        self.buf, self.in_word, self.quoted = [], False, False

    def end_word(self) -> None:
        if not self.in_word:
            return
        text, quoted = "".join(self.buf), self.quoted
        self.drop_word()
        op, self.pending_redirect = self.pending_redirect, None
        if op is None:
            self.cmd.words.append(text)
        elif op in ("<<", "<<-"):
            self.heredocs.append((text, op == "<<-", not quoted, self.cmd))
            self.cmd.redirects.append((op, text))
        elif op == "<<<":
            self.cmd.heredoc += text + "\n"
        else:
            self.cmd.redirects.append((op, text))

    def end_command(self, *, pipe: bool) -> None:
        self.end_word()
        if self.pending_redirect is not None:
            raise ShellSyntaxError("redirection without a target")
        cmd = self.cmd
        if cmd.words or cmd.redirects or cmd.heredoc or cmd.substitutions:
            self.pipeline.append(cmd)
        self.cmd = RawCommand()
        if pipe:
            self.after_pipe = True
        elif self.pipeline:
            self.pipelines.append(self.pipeline)
            self.pipeline = []


class _Parser:
    def __init__(self, src: str, depth: int) -> None:
        if depth > MAX_DEPTH:
            raise ShellSyntaxError("command nesting is too deep to analyse")
        self.src = src
        self.n = len(src)
        self.depth = depth

    def _child(self, src: str | None = None) -> _Parser:
        return _Parser(self.src if src is None else src, self.depth + 1)

    def parse(self, start: int = 0, closer: str | None = None) -> tuple[Pipelines, int]:
        """Parse from `start`. With closer=")" stop at the unmatched ")" and return its index."""
        src, n = self.src, self.n
        st = _State()
        paren = 0
        i = start
        while i < n:
            c = src[i]
            nxt = src[i + 1] if i + 1 < n else ""
            if c == "\\":
                if nxt == "\n":
                    i += 2
                    continue
                st.add(nxt if nxt else "\\", quoted=True)
                i += 2
                continue
            if c == "'":
                j = src.find("'", i + 1)
                if j < 0:
                    raise ShellSyntaxError("unterminated single quote")
                st.add(src[i + 1 : j], quoted=True)
                i = j + 1
                continue
            if c == '"':
                i = self._double_quoted(i + 1, st)
                continue
            if c == "$":
                k = self._dollar(i, st, in_dq=False)
                if k is None:
                    st.add("$")
                    i += 1
                else:
                    i = k
                continue
            if c == "`":
                i = self._backtick(i, st)
                continue
            if c in "<>" and nxt == "(" and not st.in_word:
                inner, end = self._child().parse(i + 2, ")")
                st.cmd.substitutions.append(inner)
                st.add(src[i : end + 1])
                i = end + 1
                continue
            if c == "#" and not st.in_word:
                j = src.find("\n", i)
                i = n if j < 0 else j
                continue
            if c in " \t\r":
                st.end_word()
                i += 1
                continue
            if c == "\n":
                if st.after_pipe and not st.cmd.words and not st.in_word:
                    i += 1
                    continue
                st.end_command(pipe=False)
                i = self._read_heredocs(i + 1, st)
                continue
            op = next((o for o in _REDIRECT_OPS if src.startswith(o, i)), None)
            if op is not None:
                if st.word_is_fd():
                    st.drop_word()
                else:
                    st.end_word()
                if st.pending_redirect is not None:
                    raise ShellSyntaxError("redirection without a target")
                st.pending_redirect = op
                i += len(op)
                if op in (">&", "<&"):
                    m = re.match(r"[ \t]*(\d+-?|-)(?![^\s;&|<>()])", src[i:])
                    if m:
                        st.pending_redirect = None
                        i += m.end()
                continue
            ctl = next((o for o in _CONTROL_OPS if src.startswith(o, i)), None)
            if ctl is not None:
                if ctl == ")":
                    if paren == 0 and closer == ")":
                        st.end_command(pipe=False)
                        if st.pipeline:
                            st.pipelines.append(st.pipeline)
                        return st.pipelines, i
                    paren = max(paren - 1, 0)
                elif ctl == "(":
                    paren += 1
                st.end_command(pipe=ctl in ("|", "|&"))
                i += len(ctl)
                continue
            st.add(c)
            i += 1
        if closer is not None:
            raise ShellSyntaxError(f"missing closing {closer!r}")
        st.end_command(pipe=False)
        if st.pipeline:
            st.pipelines.append(st.pipeline)
        return st.pipelines, i

    def _read_heredocs(self, i: int, st: _State) -> int:
        src, n = self.src, self.n
        for delim, strip_tabs, expand, cmd in st.heredocs:
            lines: list[str] = []
            while i < n:
                j = src.find("\n", i)
                line = src[i:] if j < 0 else src[i:j]
                i = n if j < 0 else j + 1
                check = line.lstrip("\t") if strip_tabs else line
                if check == delim:
                    break
                lines.append(check)
            body = "\n".join(lines)
            cmd.heredoc += body + "\n"
            if expand:
                cmd.substitutions.extend(self._child(body).substitutions_in())
        st.heredocs.clear()
        return i

    def substitutions_in(self) -> list[Pipelines]:
        """Find $(...) and backtick substitutions in text that is otherwise literal (heredoc bodies)."""
        src, n = self.src, self.n
        found: list[Pipelines] = []
        i = 0
        while i < n:
            if src[i] == "\\":
                i += 2
                continue
            if src.startswith("$(", i) and not src.startswith("$((", i):
                inner, end = self._child().parse(i + 2, ")")
                found.append(inner)
                i = end + 1
                continue
            if src[i] == "`":
                tmp = _State()
                i = self._backtick(i, tmp)
                found.extend(tmp.cmd.substitutions)
                continue
            i += 1
        return found

    def _double_quoted(self, i: int, st: _State) -> int:
        src, n = self.src, self.n
        buf: list[str] = []

        def flush() -> None:
            st.add("".join(buf), quoted=True)
            buf.clear()

        while i < n:
            c = src[i]
            if c == '"':
                flush()
                return i + 1
            if c == "\\" and i + 1 < n:
                nx = src[i + 1]
                if nx in '$`"\\':
                    buf.append(nx)
                    i += 2
                elif nx == "\n":
                    i += 2
                else:
                    buf.append("\\")
                    i += 1
                continue
            if c == "$":
                flush()
                k = self._dollar(i, st, in_dq=True)
                if k is None:
                    buf.append("$")
                    i += 1
                else:
                    i = k
                continue
            if c == "`":
                flush()
                i = self._backtick(i, st)
                continue
            buf.append(c)
            i += 1
        raise ShellSyntaxError("unterminated double quote")

    def _dollar(self, i: int, st: _State, *, in_dq: bool) -> int | None:
        src, n = self.src, self.n
        if src.startswith("$((", i):
            j, depth = i + 3, 0
            while j < n:
                ch = src[j]
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    if depth == 0 and src.startswith("))", j):
                        st.add(src[i : j + 2])
                        return j + 2
                    depth -= 1
                j += 1
            raise ShellSyntaxError("unterminated arithmetic expansion")
        if src.startswith("$(", i):
            inner, end = self._child().parse(i + 2, ")")
            st.cmd.substitutions.append(inner)
            st.add(src[i : end + 1])
            return end + 1
        if src.startswith("${", i):
            return self._param(i, st)
        if not in_dq and src.startswith("$'", i):
            return self._ansi_c(i, st)
        if not in_dq and src.startswith('$"', i):
            return self._double_quoted(i + 2, st)
        return None

    def _param(self, i: int, st: _State) -> int:
        src, n = self.src, self.n
        j, depth = i + 2, 1
        while j < n:
            ch = src[j]
            if ch == "\\":
                j += 2
                continue
            if src.startswith("$(", j) and not src.startswith("$((", j):
                inner, end = self._child().parse(j + 2, ")")
                st.cmd.substitutions.append(inner)
                j = end + 1
                continue
            if ch == "`":
                tmp = _State()
                j = self._backtick(j, tmp)
                st.cmd.substitutions.extend(tmp.cmd.substitutions)
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    st.add(src[i : j + 1])
                    return j + 1
            j += 1
        raise ShellSyntaxError("unterminated ${...} expansion")

    def _backtick(self, i: int, st: _State) -> int:
        src, n = self.src, self.n
        j = i + 1
        buf: list[str] = []
        while j < n:
            ch = src[j]
            if ch == "\\" and j + 1 < n and src[j + 1] in "`\\$":
                buf.append(src[j + 1])
                j += 2
                continue
            if ch == "`":
                inner, _ = self._child("".join(buf)).parse()
                st.cmd.substitutions.append(inner)
                st.add(src[i : j + 1])
                return j + 1
            buf.append(ch)
            j += 1
        raise ShellSyntaxError("unterminated backtick substitution")

    def _ansi_c(self, i: int, st: _State) -> int:
        src, n = self.src, self.n
        j = i + 2
        out: list[str] = []
        while j < n:
            ch = src[j]
            if ch == "'":
                st.add("".join(out), quoted=True)
                return j + 1
            if ch == "\\" and j + 1 < n:
                esc = src[j + 1]
                if esc in _ANSI_SIMPLE:
                    out.append(_ANSI_SIMPLE[esc])
                    j += 2
                    continue
                m = _ANSI_NUMERIC.match(src, j + 1)
                if m:
                    hex_digits = m.group(1) or m.group(2) or m.group(3)
                    try:
                        out.append(chr(int(hex_digits, 16)) if hex_digits else chr(int(m.group(4), 8)))
                    except (ValueError, OverflowError) as exc:
                        raise ShellSyntaxError("invalid escape in $'...' string") from exc
                    j = m.end()
                    continue
                out.append("\\" + esc)
                j += 2
                continue
            out.append(ch)
            j += 1
        raise ShellSyntaxError("unterminated $'...' string")


def parse_shell(src: str, depth: int = 0) -> Pipelines:
    """Split a shell script into pipelines of raw commands."""
    return _Parser(src, depth).parse()[0]


# --------------------------------------------------------------------------- normalisation


@dataclass
class Command:
    """One simple command after unwrapping, ready for rule matching."""

    name: str
    args: list[str]
    env: list[str] = field(default_factory=list)
    redirects: list[tuple[str, str]] = field(default_factory=list)
    stdin: str = ""
    upstream: list[str] = field(default_factory=list)
    subst_names: set[str] = field(default_factory=set)
    cwd: str | None = None


@dataclass
class Context:
    cwd: str | None = None


KEYWORDS = frozenset({"!", "{", "}", "if", "then", "else", "elif", "fi", "do", "done", "while", "until", "esac"})
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\[[^\]]*\])?\+?=")
SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh", "ash", "mksh", "fish"})
SCRIPT_INTERPRETERS = ("python*", "perl", "ruby", "node", "nodejs", "php", "pwsh", "powershell")
STDIN_PATHS = frozenset({"-", "/dev/stdin", "/dev/fd/0", "/proc/self/fd/0"})


def command_name(word: str) -> str:
    if word.startswith(("$(", "`", "<(")):
        return "<dynamic>"
    return word.rstrip("/").rsplit("/", 1)[-1].lower()


def _skip_options(args: list[str], value_opts: frozenset[str] | set[str]) -> list[str]:
    """Drop leading options (and the values of options that take one). Returns the rest."""
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            return args[i + 1 :]
        if not a.startswith("-") or a == "-":
            return args[i:]
        i += 2 if a in value_opts else 1
    return []


def _unwrap_sudo(args: list[str]) -> list[str] | None:
    value_opts = {"-u", "-g", "-h", "-C", "-D", "-p", "-r", "-t", "-U", "-T", "--user", "--group"}
    return _skip_options(args, value_opts) or None


def _unwrap_doas(args: list[str]) -> list[str] | None:
    return _skip_options(args, {"-u", "-C"}) or None


def _unwrap_env(args: list[str]) -> list[str] | None:
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-S", "--split-string") and i + 1 < len(args):
            try:
                return shlex.split(args[i + 1]) + args[i + 2 :]
            except ValueError as exc:
                raise ShellSyntaxError("could not split env -S string") from exc
        if a.startswith("--split-string="):
            return shlex.split(a.split("=", 1)[1]) + args[i + 1 :]
        if a == "--":
            i += 1
            break
        if a in ("-u", "--unset", "-C", "--chdir"):
            i += 2
            continue
        if a.startswith("-") and a != "-":
            i += 1
            continue
        if ASSIGNMENT.match(a):
            i += 1
            continue
        break
    while i < len(args) and ASSIGNMENT.match(args[i]):
        i += 1
    return args[i:] or None


def _unwrap_timeout(args: list[str]) -> list[str] | None:
    rest = _skip_options(args, {"-s", "--signal", "-k", "--kill-after"})
    return rest[1:] or None


def _unwrap_command(args: list[str]) -> list[str] | None:
    if any(a in ("-v", "-V") for a in args[:2]):
        return None
    return _skip_options(args, set()) or None


def _unwrap_xargs(args: list[str]) -> list[str] | None:
    value_opts = {"-I", "-n", "-P", "-L", "-s", "-d", "-a", "-E", "-e", "--max-args", "--max-procs",
                  "--delimiter", "--arg-file", "--max-lines", "--max-chars"}  # fmt: skip
    return _skip_options(args, value_opts) or ["echo"]


WRAPPERS = {
    "sudo": _unwrap_sudo,
    "doas": _unwrap_doas,
    "env": _unwrap_env,
    "nohup": lambda a: _skip_options(a, set()) or None,
    "time": lambda a: _skip_options(a, {"-f", "--format", "-o", "--output"}) or None,
    "nice": lambda a: _skip_options(a, {"-n", "--adjustment"}) or None,
    "ionice": lambda a: _skip_options(a, {"-c", "--class", "-n", "--classdata", "-p", "--pid"}) or None,
    "timeout": _unwrap_timeout,
    "stdbuf": lambda a: _skip_options(a, {"-i", "-o", "-e"}) or None,
    "command": _unwrap_command,
    "builtin": lambda a: a or None,
    "exec": lambda a: _skip_options(a, {"-a"}) or None,
    "xargs": _unwrap_xargs,
    "busybox": lambda a: a or None,
    "unbuffer": lambda a: a or None,
}

# Options that appear before the subcommand and take a separate value. They are removed so
# that rules can match `kubectl delete` in `kubectl -n prod delete`.
GLOBAL_OPTIONS = {
    "git": {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env",
            "--super-prefix", "--attr-source", "--list-cmds"},
    "kubectl": {"-n", "--namespace", "--context", "--kubeconfig", "--cluster", "--user", "-s", "--server",
                "--token", "--as", "--as-group", "--as-uid", "--request-timeout", "--certificate-authority",
                "--client-certificate", "--client-key", "--tls-server-name", "--cache-dir", "-v", "--v",
                "--log-file", "--profile", "--profile-output", "-l", "--selector"},
    "helm": {"-n", "--namespace", "--kube-context", "--kubeconfig", "--kube-apiserver", "--kube-token",
             "--kube-as-user", "--kube-as-group", "--kube-ca-file", "--registry-config", "--repository-cache",
             "--repository-config", "--burst-limit", "--qps"},
    "terraform": set(),
    "docker": {"-H", "--host", "--context", "-c", "--config", "-l", "--log-level", "--tlscacert", "--tlscert",
               "--tlskey"},
    "podman": {"--connection", "-c", "--url", "--identity", "--root", "--runroot", "--log-level",
               "--storage-driver", "--cgroup-manager"},
    "aws": {"--profile", "--region", "--output", "--endpoint-url", "--query", "--color", "--cli-read-timeout",
            "--cli-connect-timeout", "--ca-bundle", "--cli-binary-format"},
    "gcloud": {"--project", "--account", "--configuration", "--verbosity", "--format", "--impersonate-service-account"},
    "az": {"--subscription", "--output", "-o", "--query"},
}  # fmt: skip
GLOBAL_OPTIONS["oc"] = GLOBAL_OPTIONS["kubectl"]
GLOBAL_OPTIONS["tofu"] = GLOBAL_OPTIONS["terraform"]
GLOBAL_OPTIONS["terragrunt"] = GLOBAL_OPTIONS["terraform"]
GLOBAL_OPTIONS["nerdctl"] = GLOBAL_OPTIONS["docker"]

SSH_VALUE_OPTS = frozenset({"-b", "-B", "-c", "-D", "-E", "-e", "-F", "-I", "-i", "-J", "-L", "-l", "-m", "-O",
                            "-o", "-p", "-Q", "-R", "-S", "-W", "-w"})  # fmt: skip


def _join(base: str | None, path: str) -> str | None:
    if path.startswith("~"):
        path = os.path.expanduser(path)
    if path.startswith("/"):
        return posixpath.normpath(path)
    if base is None:
        return None
    return posixpath.normpath(posixpath.join(base, path))


def _strip_global_options(cmd: Command, extra: list[Command]) -> None:
    spec = GLOBAL_OPTIONS.get(cmd.name)
    if spec is None:
        return
    args = cmd.args
    i = 0
    while i < len(args):
        a = args[i]
        if not a.startswith("-") or a in ("-", "--"):
            break
        key, eq, value = a.partition("=")
        if key in spec and not eq:
            value = args[i + 1] if i + 1 < len(args) else ""
            i += 2
        else:
            i += 1
        if cmd.name == "git":
            if key == "-c":
                k, _, v = value.partition("=")
                extra.append(Command("git", ["config", k, v or "true"], cwd=cmd.cwd))
            elif key == "--config-env":
                k, _, var = value.partition("=")
                extra.append(Command("git", ["config", k, "$" + var], cwd=cmd.cwd))
            elif key == "-C":
                cmd.cwd = _join(cmd.cwd, value)
    cmd.args = args[i:]


def _shell_c_script(args: list[str]) -> str | None:
    i, has_c = 0, False
    while i < len(args):
        a = args[i]
        if a == "--":
            i += 1
            break
        if a in ("-o", "+o", "-O", "+O", "--rcfile", "--init-file"):
            i += 2
            continue
        if a == "--command":
            has_c = True
            i += 1
            continue
        if a.startswith("--"):
            i += 1
            continue
        if len(a) > 1 and a[0] in "-+":
            has_c = has_c or "c" in a[1:]
            i += 1
            continue
        break
    if has_c and i < len(args):
        return args[i]
    return None


def executes_stdin(cmd: Command) -> bool:
    """True when an interpreter would run its standard input as a program."""
    args = cmd.args
    if cmd.name in SHELLS:
        if _shell_c_script(args) is not None:
            return False
        flags = [a for a in args if a.startswith("-") and a != "-"]
        if any("s" in f[1:] for f in flags if not f.startswith("--")):
            return True
        rest = _skip_options(args, {"-o", "+o", "-O", "+O", "--rcfile", "--init-file"})
        return not rest or rest[0] in STDIN_PATHS
    if cmd.name in ("source", "."):
        return bool(args) and args[0] in STDIN_PATHS
    script_flags = {"-c", "-m", "-e", "-E", "-r", "-p", "--eval", "--print", "-Command", "-File"}
    if any(a in script_flags for a in args):
        return False
    rest = _skip_options(args, {"-W", "-X", "-I", "-M", "--require", "-r"})
    return not rest or rest[0] in STDIN_PATHS


def _find_exec_commands(args: list[str]) -> list[list[str]]:
    groups: list[list[str]] = []
    i = 0
    while i < len(args):
        if args[i] in ("-exec", "-execdir", "-ok", "-okdir"):
            j = i + 1
            while j < len(args) and args[j] not in (";", "+"):
                j += 1
            if j > i + 1:
                groups.append(args[i + 1 : j])
            i = j
        i += 1
    return groups


def _value_after(args: list[str], options: tuple[str, ...]) -> str | None:
    for i, a in enumerate(args):
        if a in options and i + 1 < len(args):
            return args[i + 1]
        for opt in options:
            if opt.startswith("--") and a.startswith(opt + "="):
                return a.split("=", 1)[1]
    return None


def _normalize(raw: RawCommand, ctx: Context, depth: int) -> list[Command]:
    words = list(raw.words)
    env: list[str] = []
    out: list[Command] = []
    name = ""
    while True:
        while words and words[0] in KEYWORDS:
            words.pop(0)
        while words and ASSIGNMENT.match(words[0]):
            env.append(words.pop(0))
        if not words:
            return out
        name = command_name(words[0])
        unwrap = WRAPPERS.get(name)
        if unwrap is None:
            break
        out.append(Command(name, words[1:], env=list(env), cwd=ctx.cwd))
        rest = unwrap(words[1:])
        if rest is None:
            return out
        words = rest

    cmd = Command(name, words[1:], env=env, cwd=ctx.cwd)
    extra: list[Command] = []
    _strip_global_options(cmd, extra)
    out.append(cmd)
    out.extend(extra)

    scripts: list[str] = []
    args = cmd.args
    if name in SHELLS:
        script = _shell_c_script(args)
        if script is not None:
            scripts.append(script)
        elif raw.heredoc and executes_stdin(cmd):
            scripts.append(raw.heredoc)
    elif name == "eval":
        scripts.append(" ".join(args))
    elif name == "su":
        script = _value_after(args, ("-c", "--command"))
        if script is not None:
            scripts.append(script)
    elif name == "watch":
        rest = _skip_options(args, {"-n", "--interval", "-d", "--differences", "-q", "--equexit"})
        if rest:
            scripts.append(" ".join(rest))
    elif name == "ssh":
        rest = _skip_options(args, SSH_VALUE_OPTS)
        if len(rest) > 1:
            scripts.append(" ".join(rest[1:]))
    elif name == "find":
        for argv in _find_exec_commands(args):
            out.extend(_normalize(RawCommand(words=argv), ctx, depth + 1))

    for script in scripts:
        out.extend(expand(parse_shell(script, depth + 1), ctx, depth + 1))
    return out


def expand(pipelines: Pipelines, ctx: Context, depth: int = 0) -> list[Command]:
    """Turn parsed pipelines into the flat list of commands that would run."""
    if depth > MAX_DEPTH:
        raise ShellSyntaxError("command nesting is too deep to analyse")
    result: list[Command] = []
    for pipeline in pipelines:
        up_names: list[str] = []
        up_text: list[str] = []
        for raw in pipeline:
            inner: list[Command] = []
            for sub in raw.substitutions:
                inner.extend(expand(sub, ctx, depth + 1))
            subst_names = {c.name for c in inner}
            cmds = _normalize(raw, ctx, depth)
            stdin = raw.heredoc + " ".join(up_text)
            for c in cmds:
                c.redirects = list(raw.redirects)
                c.stdin = stdin
                c.upstream = list(up_names)
                c.subst_names = set(subst_names)
            result.extend(inner)
            result.extend(cmds)
            up_names.extend(c.name for c in cmds)
            up_names.extend(sorted(subst_names))
            up_text.extend(a for c in cmds for a in c.args)
            if cmds and cmds[-1].name in ("cd", "pushd"):
                target = next((a for a in cmds[-1].args if not a.startswith("-")), None)
                if target and not target.startswith("$"):
                    ctx.cwd = _join(ctx.cwd, target)
    return result


def analyse_command(command: str, cwd: str | None = None) -> list[Command]:
    ctx = Context(cwd=cwd)
    return expand(parse_shell(command), ctx)


# --------------------------------------------------------------------------- rules


class RuleError(ValueError):
    """rules.json is missing or malformed."""


_MATCHER_KEYS = {
    "tools", "command", "command_exclude", "subcommand", "value_options", "any_arg", "any_flag",
    "any_positional", "none_arg", "min_positionals", "option_value", "env", "stdin", "piped_from",
    "subst_from", "executes_stdin", "path", "path_exclude", "path_regex", "path_sources",
    "exclude_last_positional", "push_targets",
}  # fmt: skip
_PATH_SOURCES = frozenset({"args", "redirect_in", "redirect_out"})
RULE_ID = re.compile(r"^GUARD-[DA]\d{2}$")


@dataclass(frozen=True)
class Matcher:
    tools: frozenset[str]
    command: tuple[str, ...]
    command_exclude: tuple[str, ...]
    subcommand: tuple[tuple[re.Pattern[str], ...], ...]
    value_options: frozenset[str]
    any_arg: tuple[re.Pattern[str], ...]
    any_flag: tuple[re.Pattern[str], ...]
    any_positional: tuple[re.Pattern[str], ...]
    none_arg: tuple[re.Pattern[str], ...]
    min_positionals: int
    option_value: tuple[frozenset[str], tuple[re.Pattern[str], ...]] | None
    env: tuple[re.Pattern[str], ...]
    stdin: tuple[re.Pattern[str], ...]
    piped_from: tuple[str, ...]
    subst_from: tuple[str, ...]
    executes_stdin: bool
    path: tuple[str, ...]
    path_exclude: tuple[str, ...]
    path_regex: tuple[re.Pattern[str], ...]
    path_sources: frozenset[str]
    exclude_last_positional: bool
    push_targets: tuple[str, ...]


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    decision: str
    description: str
    patterns: tuple[Matcher, ...]


def _regexes(where: str, value: object) -> tuple[re.Pattern[str], ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise RuleError(f"{where}: expected a list of regex strings")
    try:
        return tuple(re.compile(v) for v in value)
    except re.error as exc:
        raise RuleError(f"{where}: bad regex: {exc}") from exc


def _strings(where: str, value: object, *, lower: bool = False) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise RuleError(f"{where}: expected a list of non-empty strings")
    return tuple(v.lower() if lower else v for v in value)


def _compile_matcher(where: str, raw: object) -> Matcher:
    if not isinstance(raw, dict) or not raw:
        raise RuleError(f"{where}: pattern must be a non-empty object")
    unknown = set(raw) - _MATCHER_KEYS
    if unknown:
        raise RuleError(f"{where}: unknown keys {sorted(unknown)}")
    tools = frozenset(_strings(f"{where}.tools", raw.get("tools", ["Bash"])))
    if not tools or not tools <= KNOWN_TOOLS:
        raise RuleError(f"{where}.tools: must be a subset of {sorted(KNOWN_TOOLS)}")
    subcommand = tuple(
        tuple(re.compile(word) for word in entry.split())
        for entry in _strings(f"{where}.subcommand", raw.get("subcommand"))
    )
    option_value = None
    if "option_value" in raw:
        ov = raw["option_value"]
        if not isinstance(ov, dict) or set(ov) != {"options", "matches"}:
            raise RuleError(f"{where}.option_value: needs exactly 'options' and 'matches'")
        option_value = (
            frozenset(_strings(f"{where}.option_value.options", ov["options"])),
            _regexes(f"{where}.option_value.matches", ov["matches"]),
        )
    sources = frozenset(_strings(f"{where}.path_sources", raw.get("path_sources", ["args"])))
    if not sources <= _PATH_SOURCES:
        raise RuleError(f"{where}.path_sources: must be a subset of {sorted(_PATH_SOURCES)}")
    min_pos = raw.get("min_positionals", 0)
    if not isinstance(min_pos, int) or isinstance(min_pos, bool) or min_pos < 0:
        raise RuleError(f"{where}.min_positionals: must be a non-negative integer")
    for flag in ("executes_stdin", "exclude_last_positional"):
        if not isinstance(raw.get(flag, False), bool):
            raise RuleError(f"{where}.{flag}: must be true or false")
    try:
        return Matcher(
            tools=tools,
            command=_strings(f"{where}.command", raw.get("command"), lower=True),
            command_exclude=_strings(f"{where}.command_exclude", raw.get("command_exclude"), lower=True),
            subcommand=subcommand,
            value_options=frozenset(_strings(f"{where}.value_options", raw.get("value_options"))),
            any_arg=_regexes(f"{where}.any_arg", raw.get("any_arg")),
            any_flag=_regexes(f"{where}.any_flag", raw.get("any_flag")),
            any_positional=_regexes(f"{where}.any_positional", raw.get("any_positional")),
            none_arg=_regexes(f"{where}.none_arg", raw.get("none_arg")),
            min_positionals=min_pos,
            option_value=option_value,
            env=_regexes(f"{where}.env", raw.get("env")),
            stdin=_regexes(f"{where}.stdin", raw.get("stdin")),
            piped_from=_strings(f"{where}.piped_from", raw.get("piped_from"), lower=True),
            subst_from=_strings(f"{where}.subst_from", raw.get("subst_from"), lower=True),
            executes_stdin=raw.get("executes_stdin", False),
            path=_strings(f"{where}.path", raw.get("path"), lower=True),
            path_exclude=_strings(f"{where}.path_exclude", raw.get("path_exclude"), lower=True),
            path_regex=_regexes(f"{where}.path_regex", raw.get("path_regex")),
            path_sources=sources,
            exclude_last_positional=raw.get("exclude_last_positional", False),
            push_targets=_strings(f"{where}.push_targets", raw.get("push_targets")),
        )
    except re.error as exc:
        raise RuleError(f"{where}.subcommand: bad regex: {exc}") from exc


def compile_rules(data: object) -> list[Rule]:
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        raise RuleError("rules.json must be an object with a 'rules' list")
    rules: list[Rule] = []
    seen: set[str] = set()
    for idx, raw in enumerate(data["rules"]):
        where = f"rules[{idx}]"
        if not isinstance(raw, dict):
            raise RuleError(f"{where}: must be an object")
        rid = raw.get("id")
        if not isinstance(rid, str) or not RULE_ID.match(rid):
            raise RuleError(f"{where}.id: must look like GUARD-D01 or GUARD-A01")
        if rid in seen:
            raise RuleError(f"{where}.id: duplicate id {rid}")
        seen.add(rid)
        decision = raw.get("decision")
        if decision not in ("deny", "ask"):
            raise RuleError(f"{rid}: decision must be 'deny' or 'ask'")
        if (decision == "deny") != (rid[6] == "D"):
            raise RuleError(f"{rid}: ids starting GUARD-D are deny rules, GUARD-A are ask rules")
        for key in ("title", "description"):
            if not isinstance(raw.get(key), str) or not raw[key].strip():
                raise RuleError(f"{rid}.{key}: must be a non-empty string")
        patterns = raw.get("patterns")
        if not isinstance(patterns, list) or not patterns:
            raise RuleError(f"{rid}.patterns: must be a non-empty list")
        rules.append(
            Rule(
                id=rid,
                title=raw["title"],
                decision=decision,
                description=raw["description"],
                patterns=tuple(_compile_matcher(f"{rid}.patterns[{k}]", p) for k, p in enumerate(patterns)),
            )
        )
    return rules


@functools.lru_cache(maxsize=4)
def _load_rules_cached(path: str, mtime_ns: int) -> list[Rule]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuleError(f"cannot read {Path(path).name}: {exc}") from exc
    return compile_rules(data)


def load_rules(path: Path | None = None) -> list[Rule]:
    p = path or RULES_PATH
    try:
        mtime = p.stat().st_mtime_ns
    except OSError as exc:
        raise RuleError(f"cannot read {p.name}: {exc}") from exc
    return _load_rules_cached(str(p), mtime)


# --------------------------------------------------------------------------- matching


_HOME = "/__guard_home__"


def normalize_path(path: str) -> str:
    """Collapse `.`/`..`, duplicate slashes and `~`/`$HOME` prefixes without touching the filesystem."""
    p = path.strip()
    if not p:
        return ""
    for prefix in ("~", "$HOME", "${HOME}"):
        if p == prefix or p.startswith(prefix + "/"):
            p = _HOME + p[len(prefix) :]
            break
    q = posixpath.normpath(p)
    if q.startswith("//"):
        q = "/" + q.lstrip("/")
    if q == _HOME or q.startswith(_HOME + "/"):
        q = "~" + q[len(_HOME) :]
    return q


def _glob_hit(path: str, pattern: str) -> bool:
    """Patterns without '/' match the basename; others match the path or any trailing part of it."""
    if "/" not in pattern:
        return fnmatch.fnmatchcase(path.rsplit("/", 1)[-1], pattern)
    if fnmatch.fnmatchcase(path, pattern):
        return True
    parts = path.split("/")
    return any(fnmatch.fnmatchcase("/".join(parts[k:]), pattern) for k in range(1, len(parts)))


def _path_hit(m: Matcher, path: str) -> bool:
    p = normalize_path(path)
    if not p:
        return False
    low = p.lower()
    if m.path_exclude and any(_glob_hit(low, g) for g in m.path_exclude):
        return False
    return any(_glob_hit(low, g) for g in m.path) or any(r.search(p) for r in m.path_regex)


def _expand_glob(arg: str, cwd: str | None) -> list[str]:
    """Expand a shell glob the way bash would (no dotfiles for '*'), when we know the directory."""
    if cwd is None or not any(ch in arg for ch in "*?["):
        return []
    pattern = os.path.expanduser(arg)
    if not os.path.isabs(pattern):
        pattern = os.path.join(cwd, pattern)
    try:
        return list(itertools.islice(globlib.iglob(pattern), MAX_GLOB_MATCHES))
    except (OSError, ValueError):
        return []


def classify(args: list[str], value_options: frozenset[str]) -> tuple[list[str], list[str], list[str]]:
    """Split args into (flags, positionals, option values)."""
    flags: list[str] = []
    positionals: list[str] = []
    values: list[str] = []
    i, after_dd = 0, False
    while i < len(args):
        a = args[i]
        if after_dd or not a.startswith("-") or a == "-":
            positionals.append(a)
        elif a == "--":
            after_dd = True
        else:
            flags.append(a)
            if "=" in a:
                values.append(a.split("=", 1)[1])
            elif a in value_options and i + 1 < len(args):
                values.append(args[i + 1])
                i += 1
        i += 1
    return flags, positionals, values


def _name_in(name: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatchcase(name, p) for p in patterns)


def _any(patterns: tuple[re.Pattern[str], ...], values: list[str]) -> bool:
    return any(p.search(v) for p in patterns for v in values)


def current_branch(start: str | None) -> str | None:
    """Read the checked-out branch from .git/HEAD (no subprocess). None if unknown or detached."""
    if not start:
        return None
    try:
        here = Path(start).resolve()
        for d in itertools.islice((here, *here.parents), 64):
            dotgit = d / ".git"
            if dotgit.is_dir():
                head = dotgit / "HEAD"
            elif dotgit.is_file():
                text = dotgit.read_text(encoding="utf-8").strip()
                if not text.startswith("gitdir:"):
                    return None
                gitdir = Path(text.split(":", 1)[1].strip())
                head = (gitdir if gitdir.is_absolute() else d / gitdir) / "HEAD"
            else:
                continue
            ref = head.read_text(encoding="utf-8").strip()
            return ref.removeprefix("ref: refs/heads/") if ref.startswith("ref: refs/heads/") else None
    except (OSError, ValueError):
        return None
    return None


PUSH_VALUE_OPTS = frozenset({"-o", "--push-option", "--repo", "--receive-pack", "--exec"})


def push_destinations(rest: list[str], cwd: str | None) -> list[str] | None:
    """Branches a `git push` would update. None means "every branch" (--all / --mirror)."""
    flags, positionals, _ = classify(rest, PUSH_VALUE_OPTS)
    if any(f in ("--all", "--mirror", "--branches") for f in flags):
        return None
    targets: list[str] = []
    refspecs = positionals[1:]
    if not refspecs:
        branch = current_branch(cwd)
        return [branch] if branch else []
    for spec in refspecs:
        src, sep, dst = spec.lstrip("+").partition(":")
        dst = dst if sep and dst else src
        if dst in ("HEAD", "@"):
            dst = current_branch(cwd) or ""
        targets.append(dst.removeprefix("refs/heads/"))
    return [t for t in targets if t]


def _bash_path_candidates(m: Matcher, cmd: Command, rest: list[str]) -> list[str]:
    out: list[str] = []
    if "args" in m.path_sources:
        _, positionals, values = classify(rest, m.value_options)
        if m.exclude_last_positional and len(positionals) > 1:
            positionals = positionals[:-1]
        for token in positionals + values:
            out.append(token)
            if "=" in token and not token.startswith(("/", ".", "~")):
                out.append(token.split("=", 1)[1])
    if "redirect_in" in m.path_sources:
        out.extend(t for op, t in cmd.redirects if op in ("<", "<>"))
    if "redirect_out" in m.path_sources:
        out.extend(t for op, t in cmd.redirects if op in (">", ">>", "&>", "&>>", ">|", "<>"))
    return [t[1:] if t.startswith("@") else t for t in out]


def _match_bash(m: Matcher, cmd: Command, ctx: Context) -> bool:
    if "Bash" not in m.tools:
        return False
    if m.command and not _name_in(cmd.name, m.command):
        return False
    if m.command_exclude and _name_in(cmd.name, m.command_exclude):
        return False
    rest = cmd.args
    if m.subcommand:
        for words in m.subcommand:
            if len(rest) >= len(words) and all(p.fullmatch(a) for p, a in zip(words, rest, strict=False)):
                rest = rest[len(words) :]
                break
        else:
            return False
    if m.none_arg and _any(m.none_arg, rest):
        return False
    flags, positionals, _ = classify(rest, m.value_options)
    checks = (
        (m.any_arg, rest),
        (m.any_flag, flags),
        (m.any_positional, positionals),
        (m.env, cmd.env),
        (m.stdin, [cmd.stdin]),
    )
    if any(patterns and not _any(patterns, values) for patterns, values in checks):
        return False
    if len(positionals) < m.min_positionals:
        return False
    if m.option_value is not None:
        options, matches = m.option_value
        vals = [rest[k + 1] for k, a in enumerate(rest[:-1]) if a in options]
        vals += [a.split("=", 1)[1] for a in rest if "=" in a and a.split("=", 1)[0] in options]
        if not _any(matches, vals):
            return False
    if m.piped_from and not any(_name_in(u, m.piped_from) for u in cmd.upstream):
        return False
    if m.subst_from and not any(_name_in(s, m.subst_from) for s in cmd.subst_names):
        return False
    if m.executes_stdin and not executes_stdin(cmd):
        return False
    if m.path or m.path_regex:
        cwd = cmd.cwd or ctx.cwd
        candidates = _bash_path_candidates(m, cmd, rest)
        expanded = [p for c in candidates for p in _expand_glob(c, cwd)]
        if not any(_path_hit(m, p) for p in candidates + expanded):
            return False
    if m.push_targets:
        targets = push_destinations(rest, cmd.cwd or ctx.cwd)
        if targets is not None and not any(_name_in(t, m.push_targets) for t in targets):
            return False
    return True


def _glob_hint_hit(m: Matcher, hint: str) -> bool:
    """Grep's `glob` filter: deny when it plainly targets secret files (e.g. '.env*', '*.pem')."""
    pattern = hint.lower().removeprefix("**/")
    if _path_hit(m, pattern):
        return True
    literal = re.sub(r"[*?\[\]{}]", "", pattern)
    if len(literal) < 2:
        return False
    probes = [g for g in m.path if not any(ch in g for ch in "*?[/")]
    return any(
        fnmatch.fnmatchcase(probe, pattern) and not any(_glob_hit(probe, e) for e in m.path_exclude) for probe in probes
    )


def _match_file_tool(m: Matcher, tool: str, tool_input: dict[str, object]) -> bool:
    if tool not in m.tools or not (m.path or m.path_regex):
        return False
    paths = [v for k in ("file_path", "notebook_path", "path") if isinstance(v := tool_input.get(k), str)]
    if any(_path_hit(m, p) for p in paths):
        return True
    hint = tool_input.get("glob")
    return tool == "Grep" and isinstance(hint, str) and _glob_hint_hit(m, hint)


# --------------------------------------------------------------------------- decisions


@dataclass(frozen=True)
class Decision:
    decision: str  # deny or ask, never allow
    rule_id: str
    reason: str


def _fail(rule_id: str, why: str) -> Decision:
    return Decision("deny", rule_id, f"{rule_id}: {why}")


def _pick(hits: list[Rule]) -> Decision | None:
    """Deny beats ask; within a decision the first rule in rules.json wins."""
    for wanted in ("deny", "ask"):
        for rule in hits:
            if rule.decision == wanted:
                return Decision(rule.decision, rule.id, f"{rule.id}: {rule.description}")
    return None


def evaluate(payload: object, rules: list[Rule] | None = None) -> Decision | None:
    """Return a deny/ask decision for one PreToolUse event, or None to stay silent."""
    if not isinstance(payload, dict):
        return _fail(E_INPUT, "hook input is not a JSON object; refusing to guess what the tool call does.")
    event = payload.get("hook_event_name")
    if event is not None and event != "PreToolUse":
        return None
    tool = payload.get("tool_name")
    tool_input = payload.get("tool_input")
    if not isinstance(tool, str) or not tool:
        return _fail(E_INPUT, "hook input has no tool_name; refusing to guess what the tool call does.")
    if not isinstance(tool_input, dict):
        return _fail(E_INPUT, f"tool_input for {tool} is missing or not an object.")
    if tool not in KNOWN_TOOLS:
        return None
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else None
    if rules is None:
        rules = load_rules()

    if tool == "Bash":
        command = tool_input.get("command")
        if not isinstance(command, str):
            return _fail(E_INPUT, "Bash tool_input.command is missing or not a string.")
        if len(command) > MAX_COMMAND_CHARS:
            return _fail(E_PARSE, f"command is longer than {MAX_COMMAND_CHARS} characters; split it up.")
        try:
            cmds = analyse_command(command, cwd)
        except ShellSyntaxError as exc:
            return _fail(E_PARSE, f"could not parse the shell command safely ({exc}). Simplify it or split it up.")
        ctx = Context(cwd=cwd)
        hits = [r for r in rules if any(_match_bash(m, c, ctx) for m in r.patterns for c in cmds)]
        return _pick(hits)

    for key in FILE_TOOLS[tool]:
        if not isinstance(tool_input.get(key), str):
            return _fail(E_INPUT, f"{tool} tool_input.{key} is missing or not a string.")
    hits = [r for r in rules if any(_match_file_tool(m, tool, tool_input) for m in r.patterns)]
    return _pick(hits)


def _audit(decision: Decision, tool: object) -> None:
    """Append rule id, decision, tool name and time. Never the command text or file content."""
    log_path = os.environ.get(LOG_ENV)
    if not log_path:
        return
    tool_name = tool if isinstance(tool, str) and re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", tool) else "unknown"
    entry = {
        "ts": datetime.now(UTC).isoformat(timespec="seconds"),
        "rule": decision.rule_id,
        "decision": decision.decision,
        "tool": tool_name,
    }
    with contextlib.suppress(OSError), open(log_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, sort_keys=True) + "\n")


def render(decision: Decision) -> str:
    return json.dumps(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": decision.decision,
                "permissionDecisionReason": decision.reason,
            }
        }
    )


def main() -> int:
    payload: object = None
    try:
        data = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
        if len(data) > MAX_INPUT_BYTES:
            decision = _fail(E_INPUT, "hook input is too large to analyse.")
        else:
            payload = json.loads(data.decode("utf-8"))
            decision = evaluate(payload)
    except (UnicodeDecodeError, json.JSONDecodeError):
        decision = _fail(E_INPUT, "hook input is not valid JSON; refusing to guess what the tool call does.")
    except RuleError as exc:
        decision = _fail(E_RULES, f"guard rules failed to load ({exc}). Fix rules.json; denying until then.")
    except Exception as exc:  # fail closed on any bug in the guard itself
        decision = _fail(E_INTERNAL, f"guard hit an internal error ({type(exc).__name__}); denying to stay safe.")
    if decision is not None:
        sys.stdout.write(render(decision) + "\n")
        tool = payload.get("tool_name") if isinstance(payload, dict) else None
        _audit(decision, tool)
    return 0


if __name__ == "__main__":
    sys.exit(main())

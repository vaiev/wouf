"""teamlib.usage: a run's token numbers. The adapter line the run script prints after the CLI (builtin:claude), the
out/usage.json a `[runner.X] usage =` command writes in the sandbox (schema wouf.usage.v1), which of them a run's
result takes, and the receipt that carries them. Kernel order: core <- engine <- usage <- run."""

from __future__ import annotations

import inspect
import ipaddress
import math
import shlex

from teamlib.core import *  # noqa: F401,F403
from teamlib.engine import runner_tools

# ---------------------------------------------------------------- the adapter line

# The usage adapter for Claude Code (builtin:claude): it runs inside the sandbox as its own program (its source is the
# run script's step), so it imports what it needs itself.
def claude_project(work: str) -> str:
    """The folder Claude Code keeps a working folder's sessions in, below ~/.claude/projects."""
    return re.sub(r"[^A-Za-z0-9]", "-", work)


def claude_usage(home, since, project):
    """Run inside the sandbox, as its own program: the token numbers of the Claude Code sessions of this task's
    folder written since the run began, as 'tokens=in/cache_read/cache_write/out skipped=N'. One message in several
    records counts once; a line that is not JSON or holds no plain numbers is skipped and counted. Only digits are
    returned: no text, name or path of a transcript. Only regular files are opened (a FIFO would block forever)."""
    import json, os, stat  # noqa: E401
    keys = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens")
    try:
        start = os.stat(since).st_mtime
    except OSError:
        return "tokens=unknown skipped=0"
    turns, skipped, found = {}, 0, False
    for root, _, files in os.walk(os.path.join(home, ".claude", "projects", project)):
        for name in sorted(files):
            path = os.path.join(root, name)
            try:
                if not name.endswith(".jsonl") or not stat.S_ISREG((info := os.lstat(path)).st_mode) or info.st_mtime < start:
                    continue
                handle = open(path, encoding="utf-8", errors="replace")
            except OSError:
                continue
            found = True
            with handle:
                for number, line in enumerate(handle):
                    try:
                        row = json.loads(line)
                        if row.get("type") != "assistant":
                            continue
                        message = row["message"]
                        values = [message["usage"].get(key, 0) for key in keys]
                    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
                        skipped += 1
                        continue
                    ident = message.get("id")
                    if all(type(v) is int and 0 <= v < 10 ** 12 for v in values):
                        turns[(path, ident if isinstance(ident, str) else number)] = values
                    else:
                        skipped += 1
    totals = "/".join(str(min(sum(turn[i] for turn in turns.values()), 10 ** 12 - 1)) for i in range(4))
    return f"tokens={totals if found else 'unknown'} skipped={skipped}"


# A run's token numbers: an adapter, chosen by the runner's CLI, reads the CLI's own session record in the bot's
# storage inside the container and prints one line of numbers. A runner without an adapter, a host run: unknown.
USAGE_MARK = "wouf-usage "
TOKENS = re.compile(r"[0-9]{1,12}/[0-9]{1,12}/[0-9]{1,12}/[0-9]{1,12}")
USAGE_LINE = re.compile(r"wouf-usage tokens=(" + TOKENS.pattern + r"|unknown) skipped=([0-9]{1,9})")
USAGE_SINCE = "/tmp/wouf-usage-since"

USAGE_ADAPTERS = {"claude": claude_usage}

def usage_adapter(cli: str | None) -> str | None:
    """The adapter for a runner's CLI (its program name), or None: that runner reports unknown."""
    name = Path(cli).name if cli else ""
    return name if name in USAGE_ADAPTERS else None

def usage_step(adapter: str, work: str) -> str:
    """The run script's line that prints the run's numbers, unknown when the adapter fails or runs over 60 s."""
    program = inspect.getsource(USAGE_ADAPTERS[adapter]) + (
        "\nimport sys\nsys.stdout.write(%s(*sys.argv[1:4]) + '\\n')\n" % USAGE_ADAPTERS[adapter].__name__)
    project = claude_project(work)
    return (f"printf '{USAGE_MARK}%s\\n' \"$(timeout 60 python3 -I -c {shlex.quote(program)} "
            f"\"$HOME\" \"$USAGE_SINCE\" {shlex.quote(project)} 2>/dev/null || echo 'tokens=unknown skipped=0')\"")

def run_steps_usage(adapter: str | None, work: str, command: str | None = None) -> tuple[list[str], list[str]]:
    """The script's steps before the bot starts (the time mark, also for a `usage =` command) and after it ended (the
    adapter's numbers; a command's steps are usage_command_steps)."""
    if not adapter and not command:
        return [], []
    return [f"USAGE_SINCE={USAGE_SINCE}", "touch \"$USAGE_SINCE\""], [usage_step(adapter, work)] if adapter else []

def usage_of(lines: list[str], adapter: str | None) -> tuple[str, int]:
    """The numbers of a run from its collected, masked output: the last usage line, which the script prints after the
    bot ended. Digits only, each below 10^12; anything else, or a run without an adapter, is unknown."""
    if not adapter:
        return "unknown", 0
    for line in reversed(lines):
        if line.startswith(USAGE_MARK.strip()):
            found = USAGE_LINE.fullmatch(line)
            return (found.group(1), int(found.group(2))) if found else ("unknown", 0)
    return "unknown", 0

# ---------------------------------------------------------------- the runner CLI's version

def cli_version(cli):
    """Run inside the box, as its own program: the first line `cli --version` prints (stdout and stderr), each byte
    outside printable ASCII as ?, at most 80 characters, spaces around it removed; unknown when the CLI is missing,
    fails or prints nothing. Only the first 80 bytes are kept; the rest is drained in 4096-byte chunks (the step's
    timeout bounds a flood), so later output never overrides the first line. The CLI gets PATH and HOME only (no
    key, no other variable) and no stdin; only the version text is printed."""
    import os, subprocess  # noqa: E401
    env = {name: os.environ[name] for name in ("PATH", "HOME") if name in os.environ}
    try:
        with subprocess.Popen([cli, "--version"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, env=env) as proc:
            head = proc.stdout.read(80)
            while proc.stdout.read(4096):
                pass
            code = proc.wait()
    except (OSError, ValueError):
        return "unknown"
    text = "".join(chr(b) if 0x20 <= b <= 0x7E else "?" for b in head.split(b"\n", 1)[0]).strip(" ")
    return text if code == 0 and text else "unknown"


# A boxed run's script runs `<cli> --version` once in the box, after its setup and before the agent CLI starts, and
# prints one marker line; the first marker line of the output is the version, so a line the bot prints later never
# counts. A host run has no step and records unknown.
CLI_VERSION_MARK = "wouf-cli-version "
CLI_VERSION_SECONDS = 10
CLI_VERSION = re.compile(r"[\x21-\x7e](?:[\x20-\x7e]{0,78}[\x21-\x7e])?")
CLI_VERSION_LINE = re.compile(re.escape(CLI_VERSION_MARK) + "(" + CLI_VERSION.pattern + ")")


def version_cli(command: str) -> str | None:
    """The program of a runner's command, wrappers removed (engine.runner_tools, as cli_of finds it); the caller
    gives the command the run starts, in a box the boxed one."""
    return (runner_tools(command) or [None])[-1] if command else None


def version_program() -> str:
    """cli_version as its own program (argument: the CLI), for the run script's step and team doctor."""
    return inspect.getsource(cli_version) + "\nimport sys\nsys.stdout.write(cli_version(sys.argv[1]) + '\\n')\n"


def cli_version_step(cli: str | None, pin: str = "") -> str:
    """The run script's line that prints the marker line with the CLI's version, unknown when it fails or runs over
    CLI_VERSION_SECONDS; without a pin it never fails the run (set -e) and prints nothing else. With a pin
    ([runner.X] version, PIN) the version is kept in V and the run stops with PIN_EXIT before the agent CLI starts when
    V does not name the pin as one of its words (core.pin_matches), unknown included, after one PIN_MARK line."""
    if not cli:
        asked = "unknown"
    else:
        asked = (f"$(timeout -k 2 {CLI_VERSION_SECONDS} python3 -I -c {shlex.quote(version_program())} {shlex.quote(cli)} "
                 f"2>/dev/null || echo unknown)")
    if not pin:
        return f"printf '{CLI_VERSION_MARK}unknown\\n'" if not cli else f"printf '{CLI_VERSION_MARK}%s\\n' \"{asked}\""
    if not PIN.fullmatch(pin):
        die(f"version {visible(pin)!r} is not a version")
    return (f"V=\"{asked}\"; printf '{CLI_VERSION_MARK}%s\\n' \"$V\"; "
            f"case \" $(printf '%s' \"$V\" | tr '()' '  ') \" in *' {pin} '*|*' v{pin} '*) ;; "
            f"*) printf '{PIN_MARK}%s\\n' {shlex.quote(PIN_SAID.format(pin=pin))}; exit {PIN_EXIT};; esac")


# What a pinned run prints and ends with when its CLI reports another version: no agent CLI has started.
PIN_MARK = "wouf-cli-pin "
PIN_SAID = "the runner CLI does not report version {pin}, which [runner] version pins; the agent CLI did not start"
PIN_EXIT = 78


def cli_version_steps(boxed: bool, command: str, pin: str = "") -> list[str]:
    """The run script's version step: in a box only (a host run has none), for the program of the boxed command,
    with the runner's pin when it has one."""
    return [cli_version_step(version_cli(command), pin)] if boxed else []


def cli_version_of(lines: list[str], boxed: bool) -> tuple[str, list[str]]:
    """(the version, the output without its marker lines) from a run's collected, masked output: the first marker
    line's text when it is CLI_VERSION, else unknown; a host run (no step) is unknown whatever it printed."""
    marked = [line for line in lines if line.startswith(CLI_VERSION_MARK.strip())]
    found = CLI_VERSION_LINE.fullmatch(marked[0]) if boxed and marked else None
    return found.group(1) if found else "unknown", [line for line in lines
                                                    if not line.startswith(CLI_VERSION_MARK.strip())]


def cli_version_kept(stage: Path, lines: list[str], boxed: bool) -> list[str]:
    """At the run's collection: run.json's one field written after the run, cli_version (cli_version_of; unknown
    for a host run), and the output without the marker lines. run.json is read again from the stage, never taken
    from the supervisor's spec, which holds the argv and the route from the pipe, unmasked."""
    version, rest = cli_version_of(lines, boxed)
    spec = read_json(Path(stage) / "run.json")
    if spec:
        write_json(Path(stage) / "run.json", {**spec, "cli_version": version})
    return rest


def cli_version_line(spec: dict) -> str:
    """team result's line of a finished run: its runner and the version run.json keeps, unknown for anything that is
    not CLI_VERSION (a run of before the field, a hand-edited record)."""
    kept = read_json(Path(spec["stage"]) / "run.json").get("cli_version")
    version = kept if isinstance(kept, str) and CLI_VERSION.fullmatch(kept) else "unknown"
    return f"team: runner CLI {visible(str(spec.get('runner') or 'unknown'))[:120]}: {version}"


# The lines of the run script's own that team result and the return block never show.
OUTPUT_MARKS = (USAGE_MARK.strip(), CLI_VERSION_MARK.strip())


def receipt(task: str, outcome: str, signal: str, tokens: str) -> None:
    """The lead's receipt of a run's end, as lead_log, with the run's numbers as its cost."""
    cost = f"tokens={tokens if TOKENS.fullmatch(tokens) else 'unknown'}"
    done = subprocess.run([sys.executable, str(PACK / "bin" / "log"), "add", "lead", task, outcome,
                           mask_secrets(signal, KNOWN)[:120], "--cost", cost], capture_output=True, text=True,
                          env={**os.environ, "WOUF_LOG_DIR": str(log_dir()), "WOUF_MASK": json.dumps(KNOWN)})
    if done.returncode:
        say(f"team: receipt not written: {done.stderr.strip()[:200]}", err=True)


# ---------------------------------------------------------------- out/usage.json and `usage =`

# A runner's own report, written into the task folder's out/ in the sandbox and masked on the way back like every
# file. Only `tokens` is required; anything that is not the schema makes the run's numbers come from the adapter
# line, or unknown, and is named in result.json (usage_error).
USAGE_FILE = "usage.json"
USAGE_SCHEMA = "wouf.usage.v1"
USAGE_KEYS = ("input", "cache_read", "cache_write", "output")
USAGE_TOP = ("schema", "tokens", "seconds", "unknown_runs", "runs")
USAGE_RUN = ("role", "runner", "tier", "model", "tokens", "seconds")


def count(value) -> bool:
    return type(value) is int and 0 <= value < 10 ** 12


def tokens_of(value) -> bool:
    return type(value) is dict and set(value) == set(USAGE_KEYS) and all(count(value[k]) for k in USAGE_KEYS)


def seconds_of(value) -> bool:
    return count(value) or type(value) is float and math.isfinite(value) and 0 <= value < 10 ** 12


def usage_problem(data) -> str | None:
    """What keeps data from being wouf.usage.v1, or None."""
    if type(data) is not dict:
        return "not a JSON object"
    if not set(data) <= set(USAGE_TOP) or data.get("schema", USAGE_SCHEMA) != USAGE_SCHEMA:
        return f"keys other than {', '.join(USAGE_TOP)}, or another schema"
    if not tokens_of(data.get("tokens")):
        return f"tokens is not {', '.join(USAGE_KEYS)} as integers from 0 to 10^12 - 1"
    if "seconds" in data and not seconds_of(data["seconds"]) or "unknown_runs" in data and not count(
            data["unknown_runs"]):
        return "seconds or unknown_runs is not a number from 0 to 10^12 - 1"
    runs = data.get("runs", [])
    if type(runs) is not list:
        return "runs is not a list"
    for run in runs:
        if type(run) is not dict or not set(run) <= set(USAGE_RUN) or not tokens_of(run.get("tokens")) or (
                "seconds" in run and not seconds_of(run["seconds"])) or not all(
                type(run[k]) is str for k in ("role", "runner", "tier", "model") if k in run):
            return "a run is not {role, runner, tier, model, tokens, seconds}"
    return None


def usage_file(path) -> tuple[dict | None, str | None]:
    """A run's out/usage.json: (the dict, None) when it is wouf.usage.v1, (None, why) when it is not, (None, None)
    when there is none. Only a regular file is read."""
    path = Path(path)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None, None
    except OSError:
        return None, f"out/{USAGE_FILE} could not be read"
    if not stat.S_ISREG(info.st_mode):
        return None, f"out/{USAGE_FILE} is not a regular file"

    def refuse(constant):
        raise ValueError(constant)
    try:
        data = json.loads(path.read_text(encoding="utf-8"), parse_constant=refuse)
    except (OSError, ValueError, RecursionError):
        return None, f"out/{USAGE_FILE} is not JSON"
    problem = usage_problem(data)
    return (None, f"out/{USAGE_FILE} is not {USAGE_SCHEMA}: {problem}") if problem else (data, None)


def read_usage(path) -> dict | None:
    """The dict of a wouf.usage.v1 file, or None: missing, not a regular file, not JSON, not the schema."""
    return usage_file(path)[0]


def usage_config(ini, section: str, cli: str | None, boxed: bool) -> tuple[str | None, str | None]:
    """[runner.X] usage, checked before the run takes its lock: (adapter, command). builtin:<adapter>, or a one-line
    shell command; empty or missing: the adapter the CLI's name chooses, as before the key. Only a boxed run reports
    numbers (a host run would read this computer's own session records)."""
    value = get(ini, section, "usage")
    builtin = value[len("builtin:"):] if value.startswith("builtin:") else None
    if builtin is not None and builtin not in USAGE_ADAPTERS or not value.isprintable():
        known = " or ".join(f"builtin:{name}" for name in USAGE_ADAPTERS)
        die(f"[{section}] usage = {visible(value)}: {known}, a one-line shell command, or empty")
    if not boxed:
        return None, None
    if not value:
        return usage_adapter(cli), None
    return (builtin, None) if builtin is not None else (None, value)


def usage_command_steps(command: str | None) -> list[str]:
    """The run script's steps for a `usage =` command, after the CLI and before out/ is copied out. The command runs in
    the task folder with $T and $USAGE_SINCE, at most 60 s (a KILL 5 s after the TERM), its output dropped. The bot's
    own out/usage.json is kept: a command that exits 0 replaces it (or leaves it), and one that fails gets its
    report back, so a failed command never costs a valid report. Whatever it does, the run's exit code stays the
    CLI's."""
    if not command:
        return []
    prev = f"\"$T/{USAGE_FILE}.prev\""
    kept = f"\"$T/out/{USAGE_FILE}\""
    return [f"rm -f {prev}; if [ -f {kept} ] && [ ! -L {kept} ]; then cp -f {kept} {prev} 2>/dev/null || true; fi",
            f"(cd \"$T\" && T=\"$T\" USAGE_SINCE=\"$USAGE_SINCE\" timeout -k 5 60 sh -c {shlex.quote(command)}) "
            f"</dev/null >/dev/null 2>&1 || {{ [ -f {prev} ] && mv -f {prev} {kept}; }}; rm -f {prev}"]


def run_numbers(stage: Path, lines: list[str], spec: dict) -> tuple[str, int, dict, list[str]]:
    """A run's numbers for its result: (tokens, skipped, fields, the output without its usage lines). A valid
    out/usage.json first, for every runner (a `usage =` command's, or the one an agency or a bot writes itself; the
    stage's out/ is new for each run), else the adapter line, else unknown. fields hold usage (the dict or None),
    usage_source (file, adapter, none) and, for a file that is not the schema, usage_error."""
    tokens, unread = usage_of(lines, spec.get("usage"))
    rest = [line for line in lines if not line.startswith(USAGE_MARK.strip())]
    found, problem = usage_file(Path(stage) / "out" / USAGE_FILE)
    if found:
        return "/".join(str(found["tokens"][k]) for k in USAGE_KEYS), 0, {"usage": found, "usage_source": "file"}, rest
    fields = {"usage": None, "usage_source": "adapter" if TOKENS.fullmatch(tokens) else "none"}
    return tokens, unread, {**fields, **({"usage_error": problem} if problem else {})}, rest


# ---- [egress] parent ----
# Kept here because flow, status and bwrap all read it and core, engine and run are at their line budgets.
# The one upstream HTTP proxy the egress proxy and the key proxy reach public hosts through (a
# network where nothing connects out directly). The rule is the proxies' own (parse_parent), written again here
# because they import nothing of the pack: a host name, an IPv4 address or a bracketed IPv6 address, and one port.
PARENT = re.compile(r"((?=[^:]{1,253}:)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*"
                    r"|\[[0-9a-f:.]+\]):([0-9]{1,5})", re.ASCII)


def egress_parent(ini) -> str:
    """[egress] parent as the canonical host:port, empty when unset; an unreadable value stops the command here,
    before anything is staged: no URL, no user, no list, and no number a resolver could read as an address."""
    raw = get(ini, "egress", "parent")
    found = PARENT.fullmatch(raw.lower())
    host = found.group(1) if found and 0 < int(found.group(2)) < 65536 else ""
    try:
        if host.startswith("["):
            host = f"[{ipaddress.IPv6Address(host[1:-1]).compressed}]"
        elif host.rsplit(".", 1)[-1][:1].isdigit():
            host = str(ipaddress.IPv4Address(host))
    except ValueError:
        host = ""
    if raw and not host:
        die(f"[egress] parent in team/config.ini: {visible(raw)!r} is not one HOST:PORT (a host name or address, "
            "[v6] in brackets, and one port 1-65535; no URL, no user, no list)")
    return f"{host}:{int(found.group(2))}" if host else ""


# ---- [egress] ech ----
# A human's exception, per host: the egress proxy (--ech) lets a ClientHello with an encrypted_client_hello extension
# through when its visible server name is the CONNECT name. It opens no host. Only this config line sets it.
ECH_HOST = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*", re.ASCII)


def egress_ech(ini) -> list:
    """[egress] ech as exact host names (comma or space separated; lower case, a trailing dot removed), empty when
    unset; anything else stops the command here, before anything is staged: no .suffix, no address, no port, no
    pattern, no URL."""
    raw = get(ini, "egress", "ech")
    hosts = [h.lower()[:-1] if h.endswith(".") else h.lower() for h in re.split(r"[\s,]+", raw) if h]
    for host in hosts:
        if len(host) > 253 or not ECH_HOST.fullmatch(host) or host.rsplit(".", 1)[-1][:1].isdigit():
            die(f"[egress] ech in team/config.ini: {visible(host)!r} is not one host name (exact names only, comma "
                "or space separated; no .suffix, no address, no port, no pattern, no URL)")
    return list(dict.fromkeys(hosts))


def proxy_options(egress: dict) -> list:
    """The egress proxy's --parent and --ech arguments of a list egress_via filled; never the key proxy's --ech."""
    parent = ["--parent", egress["parent"]] if egress.get("parent") else []
    return parent + [arg for host in egress.get("ech", []) for arg in ("--ech", host)]


def egress_via(ini) -> dict:
    """What a proxy list gets for [egress] parent and [egress] ech: {"parent": host:port, "ech": [host, ...]} for those
    set, and one line for each that says so; nothing when neither is."""
    parent, ech = egress_parent(ini), egress_ech(ini)
    if parent:
        say(f"team: egress: every public host is reached through the upstream proxy {parent} ([egress] parent); "
            "there is no direct connection beside it", err=True)
    if ech:
        say(f"team: egress: an encrypted_client_hello passes for {' '.join(ech)} ([egress] ech) when its visible "
            "name is the host asked for; the name inside it is not seen", err=True)
    return {**({"parent": parent} if parent else {}), **({"ech": ech} if ech else {})}

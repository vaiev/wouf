"""teamlib.setup: `team setup` asks the setup's questions in the terminal and writes the answers into team/config.ini
(T-62), so a first team needs no agent CLI to be configured; the lead's setup skill runs the same command with flags.

It finds what is installed from PATH alone (a container engine counts when `<engine> info` answers on this
computer, through the context or socket team runs use; one set to another machine is not asked), reads no key or SSH
file and installs nothing. It asks at most five questions, each with its default in
brackets: where bots run, which agent CLI, the team's name, autonomy and the test command for [flow] gate. It writes
only those keys (and, for bwrap, network = egress; for a container engine other than the configured one, engine),
each on the line it already has, so comments and every other line stay as they were; an unchanged answer writes
nothing. It never takes a key: it prints the line that stores one, or the login to run. It ends with the five lines
skills/setup.md returns, then runs team doctor and exits with its status; at a terminal it says last what to do next.
Where Claude Code is used it sees to it that CLAUDE.md leads to AGENTS.md (init.claude_line)."""

from __future__ import annotations

import importlib
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from teamlib.core import (KNOWN, PACK, PROJECT, active_bots, config, die, env_dir, get, mask_bytes, mask_secrets,
                          put_bytes, say, secrets_module, team_dir, words)
from teamlib.engine import cli_of, runner_names, tier_models

USAGE = """
  team setup [--yes] [--mode container|bwrap|host] [--runner NAME] [--name NAME] [--autonomy ask|auto]
             [--gate COMMAND]
                                      the setup's questions in this terminal, the answers into team/config.ini:
                                      where bots run, agent CLI, name, autonomy, test gate (--yes: every default;
                                      a flag answers its question); never takes a key; ends with team doctor
"""

USAGE_LINE = ("usage: team setup [--yes] [--mode container|bwrap|host] [--runner NAME] [--name NAME] "
              "[--autonomy ask|auto] [--gate COMMAND]")
MODES = ("container", "bwrap", "host")
ENGINES = ("docker", "podman")
FLAGS = {"--mode": "mode", "--runner": "runner", "--name": "name", "--autonomy": "autonomy", "--gate": "gate"}
# Where each answer lives in config.ini.
KEYS = {"mode": ("environment", "mode"), "runner": ("team", "runner"), "name": ("team", "name"),
        "autonomy": ("team", "autonomy"), "gate": ("flow", "gate")}
HOST_LINE = "no sandbox: to try things out only"
NO_GATE = "Paths only; no tests configured"
# Where a first key comes from; a name not here is one the provider's own console gives out.
KEY_FROM = {"CLAUDE_CODE_OAUTH_TOKEN": "claude setup-token prints one for a Claude subscription"}
REMOTE = ("DOCKER_HOST", "DOCKER_CONTEXT", "CONTAINER_HOST", "CONTAINER_CONNECTION")


def ask_line(prompt: str) -> str:
    """The one prompt: a test replaces it to feed answers."""
    return input(prompt)


def interactive() -> bool:
    return sys.stdin.isatty()


def parse(args: list[str]) -> tuple[dict, bool]:
    given, rest, yes = {}, list(args), False
    while rest:
        arg = rest.pop(0)
        if arg == "--yes":
            yes = True
        elif arg in FLAGS and rest:
            given[FLAGS[arg]] = rest.pop(0).strip()
        else:
            die(USAGE_LINE)
    return given, yes


def problem(field: str, value: str, ini) -> str:
    """Why an answer cannot be taken, or ''."""
    if not value.isprintable():
        return "one line of plain text"
    if mask_secrets(value, KNOWN) != value:
        return "this looks like a key: setup never takes one (it prints the line that stores it)"
    if field == "mode" and value not in MODES:
        return "container, bwrap or host"
    if field == "runner" and value not in (*runner_names(ini), "auto"):
        return ", ".join(runner_names(ini))
    if field == "name" and not 0 < len(value) <= 40:
        return "a name of 1 to 40 characters"
    if field == "autonomy" and value not in ("ask", "auto"):
        return "ask or auto"
    return ""


def quiet(argv: list[str], env: dict) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, env=env, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None


def on_this_computer(name: str, endpoint: str) -> bool:
    """A socket or pipe, or tcp to this computer; ssh only for a podman machine on this computer, which podman
    reaches with its own key. Never docker over ssh, even to localhost: docker's ssh reads the user's SSH files."""
    parts = urlsplit(endpoint)
    loopback = parts.hostname in ("localhost", "127.0.0.1", "::1")
    return (parts.scheme in ("unix", "npipe") or (parts.scheme == "tcp" and loopback)
            or (name == "podman" and parts.scheme == "ssh" and loopback))


def podman_connection() -> str:
    """The URI of the connection podman would use (CONTAINER_CONNECTION, else the default), from its config only."""
    done = quiet(["podman", "system", "connection", "list", "--format", "{{.Name}}\t{{.URI}}\t{{.Default}}"],
                 dict(os.environ))
    rows = [line.split("\t") for line in (done.stdout if done and done.returncode == 0 else "").splitlines()]
    wanted = os.environ.get("CONTAINER_CONNECTION")
    return next((row[1] for row in rows if len(row) == 3 and (row[0] == wanted if wanted else row[2] == "true")), "")


def endpoint_of(name: str) -> str:
    """Where the engine would connect as team runs call it, read without connecting; '' when it cannot say."""
    if name == "docker":
        if os.environ.get("DOCKER_HOST"):
            return os.environ["DOCKER_HOST"]
        done = quiet([name, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], dict(os.environ))
        return done.stdout.strip() if done and done.returncode == 0 else ""
    # podman's order: a named connection, then CONTAINER_HOST, then the default connection.
    if os.environ.get("CONTAINER_CONNECTION"):
        return podman_connection() or "unknown://"
    return os.environ.get("CONTAINER_HOST") or podman_connection()


def engine_running(name: str) -> bool:
    """The engine answers `info` on this computer, with the context, connection or socket team runs use. One that
    would go to another machine is not asked: that would read SSH files or reach the network. Without an endpoint
    to read, it asks the default local engine (docker --context default) with no remote variable set."""
    if not shutil.which(name):
        return False
    endpoint = endpoint_of(name)
    if endpoint and not on_this_computer(name, endpoint):
        return False
    if endpoint:
        done = quiet([name, "info"], dict(os.environ))
    else:
        local = {k: v for k, v in os.environ.items() if k not in REMOTE}
        done = quiet([name, "--context", "default", "info"] if name == "docker" else [name, "info"], local)
    return bool(done) and done.returncode == 0


def detect(ini) -> dict:
    """What works here, from PATH and `<engine> info` alone."""
    configured = get(ini, "environment", "engine", "docker")
    order = [configured, *(e for e in ENGINES if e != configured)] if configured in ENGINES else list(ENGINES)
    running = [e for e in order if engine_running(e)]
    clis = [n for n in runner_names(ini) if n != "local" and shutil.which(cli_of(ini, n) or "")]
    return {"engines": running, "bwrap": sys.platform.startswith("linux") and bool(shutil.which("bwrap")),
            "clis": clis}


def defaults(ini, found: dict) -> dict:
    mode = get(ini, "environment", "mode")
    if mode not in MODES:
        mode = "container" if found["engines"] else "bwrap" if found["bwrap"] else "host"
    runner = get(ini, "team", "runner", "auto")
    if runner == "auto":
        hinted = "claude" if os.environ.get("CLAUDECODE") and "claude" in runner_names(ini) else ""
        runner = hinted or (found["clis"] + ["claude"])[0]
    return {"mode": mode, "runner": runner, "name": get(ini, "team", "name", "WOUF"),
            "autonomy": get(ini, "team", "autonomy", "ask"), "gate": get(ini, "flow", "gate")}


QUESTIONS = (("mode", "Where bots run (container, bwrap, host)"), ("runner", "Which agent CLI ({runners})"),
             ("name", "Team name"), ("autonomy", "Autonomy (ask, auto)"),
             ("gate", "Test command for [flow] gate (- for none)"))


def ask(ini, field: str, question: str, default: str) -> str:
    shown = default if default else "none"
    while True:
        try:
            answer = ask_line(f"{question.format(runners=', '.join(runner_names(ini)))} [{shown}]: ").strip()
        except EOFError:
            die("setup stopped: no answer; nothing was written", 1)
        value = default if not answer else "" if field == "gate" and answer == "-" else answer
        why = problem(field, value, ini) or refused_auto(field, value, None)
        if not why:
            return value
        say(f"  {why}")


def refused_auto(field: str, value: str, mode: str | None) -> str:
    if field == "runner" and value == "auto" and mode in ("container", "bwrap"):
        return f"runner auto: {mode} installs the agent CLI, so name it (claude, codex, agy, local)"
    return ""


def answers(ini, given: dict, yes: bool, found: dict) -> dict:
    for field, value in given.items():
        value = "" if field == "gate" and value == "-" else value
        if problem(field, value, ini):
            die(f"{field}: {problem(field, value, ini)}\n{USAGE_LINE}")
        given[field] = value
    chosen, default = {}, defaults(ini, found)
    for field, question in QUESTIONS:
        if (field == "runner" and chosen["mode"] == get(ini, "environment", "mode") == "host"
                and get(ini, "team", "runner", "auto") == "auto"):
            default["runner"] = "auto"  # a host team may keep auto: Enter on a rerun changes nothing
        if field in given:
            chosen[field] = given[field]
        elif yes:
            chosen[field] = default[field]
        else:
            chosen[field] = ask(ini, field, question, default[field])
        why = refused_auto(field, chosen[field], chosen.get("mode"))
        if why and (field in given or yes):
            die(f"{why}\n{USAGE_LINE}")
        while why:
            say(f"  {why}")
            chosen[field] = ask(ini, field, question, "")
            why = refused_auto(field, chosen[field], chosen["mode"])
    return chosen


def changes(ini, chosen: dict, found: dict) -> dict:
    """{(section, key): value} for every answer that differs from the file."""
    wanted = {KEYS[field]: value for field, value in chosen.items()}
    if chosen["mode"] == "bwrap" and get(ini, "environment", "network", "bridge") not in ("none", "egress"):
        wanted[("environment", "network")] = "egress"
    # Only a team that turns to containers now gets the engine that runs here: a configured one keeps its own
    # (a stopped Docker Desktop, or docker_host on another machine, is not a reason to change it).
    configured = get(ini, "environment", "engine", "docker")
    if (chosen["mode"] == "container" and get(ini, "environment", "mode") != "container"
            and not get(ini, "environment", "docker_host") and found["engines"] and configured not in found["engines"]):
        wanted[("environment", "engine")] = found["engines"][0]
    return {key: value for key, value in wanted.items() if get(ini, *key) != value}


def rewrite(text: str, wanted: dict) -> str:
    """The file with each wanted key's line in its section set to `key = value`; every other line as it was."""
    # Lines end at \n only, as configparser reads them; str.splitlines would also split at U+2028 and the like.
    lines, section, left = re.findall(r"[^\n]*\n|[^\n]+\Z", text), "", dict(wanted)
    for i, line in enumerate(lines):
        head = re.match(r"\[([^\]]+)\]\s*$", line)
        if head:
            section = head.group(1).strip()
            continue
        match = re.match(r"([A-Za-z0-9_.-]+)\s*=", line)
        if match and (section, match.group(1)) in left:
            end = line[len(line.rstrip("\r\n")):] or "\n"
            value = left.pop((section, match.group(1)))
            lines[i] = f"{match.group(1)} ={' ' + value if value else ''}{end}"
    if left:
        die(f"team/config.ini has no line for {', '.join(f'[{s}] {k}' for s, k in left)}: add it, then run setup "
            "again", 1)
    return "".join(lines)


def save(wanted: dict) -> None:
    path = team_dir() / "config.ini"
    text = rewrite(path.read_bytes().decode("utf-8"), wanted)
    data = text.encode("utf-8")
    if mask_bytes(data) != data:
        lines = [str(n) for n, line in enumerate(data.split(b"\n"), 1) if mask_bytes(line) != line]
        die(f"team/config.ini holds text that looks like a key or a stored value (line {', '.join(lines) or '?'}), "
            "which would be masked on the way: nothing was written", 1)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".config.ini.")
    try:
        put_bytes(Path(temp), data, os.stat(path).st_mode & 0o777, fd=fd)
        os.replace(temp, path)
    except BaseException:
        os.unlink(temp)
        raise


def key_line(ini, mode: str, runner: str) -> tuple[str, bool]:
    """(the Keys line, whether something is still to do), from the runner's auth and the store's names only."""
    if runner == "auto":
        return "those of the CLI auto picks (.agents/bin/team runners shows it)", True
    auth = words(get(ini, f"runner.{runner}", "auth"))
    if "login" in auth:
        if mode == "host":
            return f"sign {cli_of(ini, runner) or runner} in yourself, in your own terminal", True
        return ("a login per bot: after .agents/bin/team bot create <id>, in your own terminal: "
                ".agents/bin/team bot login <id>"), True
    if not auth:
        return "none needed", False
    try:
        have = [name for name in auth if name in secrets_module().names()]
    except Exception:  # noqa: BLE001 - a store that cannot list its names says nothing is stored
        have = []
    if have:
        return f"{have[0]} is stored", False
    others = f" (or {' or '.join(auth[1:])})" if auth[1:] else ""
    source = f"; for {auth[0]}, {KEY_FROM[auth[0]]}" if auth[0] in KEY_FROM else ""  # --yes has no next steps
    return (f"none stored; in your own terminal: cd {shlex.quote(str(PROJECT))} && .agents/bin/secret set "
            f"{auth[0]}{others}{source}"), True


def where_line(ini, mode: str) -> str:
    if mode == "container":
        return f"container ({get(ini, 'environment', 'engine', 'docker')})"
    if mode == "bwrap":
        proxy = get(ini, "egress", "proxy") or "the pack's .agents/tools/egress_proxy.py"
        return f"bwrap (network = {get(ini, 'environment', 'network')}, egress proxy: {proxy})"
    return f"host ({HOST_LINE})"


def report(ini, chosen: dict) -> None:
    mode, runner = chosen["mode"], chosen["runner"]
    shown = runner if runner != "auto" else "auto (the CLI this session runs in, else the first installed)"
    wired = any(get(ini, f"runner.{runner}", k) for k in ("mcp_arg", "mcp_path"))
    keys, missing_key = key_line(ini, mode, runner)
    missing = ["the key or login above"] if missing_key else []
    bare = [d["id"] for d in active_bots() if not (env_dir() / d["id"]).is_dir()]
    missing += [f"storage for {', '.join(bare)} (.agents/bin/team bot create <id>)"] if bare else []
    missing += [] if (PROJECT / ".git").exists() else ["a git repository with a first commit (git init)"]
    models = tier_models(ini, runner) if runner in runner_names(ini) else "default"
    say(f"Bots run: {where_line(ini, mode)}")
    say(f"Agent CLI: {shown} ({models}; connectors {'wired' if wired else 'not wired'})")
    say(f"Keys: {keys}")
    say(f"Name: {chosen['name']}, autonomy: {chosen['autonomy']}, test gate: {chosen['gate'] or NO_GATE}")
    say(f"Still missing: {'; '.join(missing) or 'nothing setup can see; team doctor below checks the rest'}")


def meet_claude(chosen: dict, found: dict) -> None:
    """CLAUDE.md leads to AGENTS.md where Claude Code runs the bots or is installed: the lead may be a session of it."""
    if chosen["runner"] == "claude" or "claude" in found["clis"]:
        said = importlib.import_module("teamlib.init").claude_line(PROJECT.resolve())
        if said:
            say(said)


def next_steps(ini, chosen: dict, found: dict) -> list[str]:
    """What a human at the terminal does after setup, in order: the key if one is missing, then the lead's session,
    which does the rest (skills/setup.md: bots, doctor, smoke test)."""
    runner, steps = chosen["runner"], []
    auth = words(get(ini, f"runner.{runner}", "auth")) if runner != "auto" else []
    if auth and "login" not in auth and key_line(ini, chosen["mode"], runner)[1]:
        source = f" ({KEY_FROM[auth[0]]})" if auth[0] in KEY_FROM else ""
        steps.append(f"store the key: .agents/bin/secret set {auth[0]}{source}")
    cli = cli_of(ini, runner) if runner in found["clis"] else ""
    steps.append(f"start {cli or 'your agent CLI'} in this folder and say: \"{chosen['name']}, finish the setup.\"")
    return [f"  {number}. {step}" for number, step in enumerate(steps, 1)]


def do_setup(args: list[str]) -> int:
    given, yes = parse(args)
    ini = config()
    if not yes and not interactive():
        die(f"not a terminal: answer with flags and --yes\n{USAGE_LINE}")
    found = detect(ini)
    say(f"Found here: engines {', '.join(found['engines']) or 'none running'}; bwrap "
        f"{'yes' if found['bwrap'] else 'no'}; agent CLIs {', '.join(found['clis']) or 'none'}")
    chosen = answers(ini, given, yes, found)
    wanted = changes(ini, chosen, found)
    if wanted:
        save(wanted)
    ini = config()
    say(f"team/config.ini: {len(wanted)} value(s) changed" if wanted else "team/config.ini: unchanged")
    meet_claude(chosen, found)
    report(ini, chosen)
    sys.stdout.flush()
    code = subprocess.run([sys.executable, str(PACK / "bin" / "team"), "doctor"]).returncode
    if not yes:  # with --yes the lead runs it and goes on by skills/setup.md
        say("\n".join(["", "The settings are written. Next:", *next_steps(ini, chosen, found)]))
    return code


COMMANDS = {"setup": do_setup}

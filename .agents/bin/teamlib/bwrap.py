"""mode = bwrap: the bubblewrap argv of one bot sandbox, whether bubblewrap works on this computer, the run path
of team run with network = none (PLAN T-0060, package 4) or egress (package 6), which teamlib.run reaches only through
run.BOX, the bot lifecycle on env/<member>/box (package 5) and the team prefix env/_prefix that stands in for the team
image (package 7), which teamlib.engine reaches only through engine.BOX.

Importing this module starts no process and writes no file. tests/test_bwrap_isolation.py proves the sandbox against
a real bwrap, tests/test_bwrap_run.py the runs, tests/test_bwrap_egress.py the runs with network = egress,
tests/test_bwrap_prefix.py the prefix."""

from __future__ import annotations

import contextlib
import fcntl
import glob
from decimal import Decimal, InvalidOperation
from functools import lru_cache
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from teamlib import engine, gate, keyroute, run, usage
from teamlib.core import (active_bots, config, copy_regular, die, display, env_dir, get, lead_log, mask_secrets, put, read_json,
                          say, team_dir, visible, words)
from teamlib.core import (LAST_ERROR, PROXY_FIX, egress_proxy_name, egress_proxy_said, egress_proxy_text,
                          folder_below, mkdir_below, put_below, read_below, sink, install_line, task_problem)

# Always on: every namespace of its own (user, PID, network, IPC, UTS, cgroup), no host environment variable, no
# controlling terminal, no capability, and the sandbox dies with the process that started it. --unshare-user is
# explicit because --disable-userns needs it and --unshare-all only tries it. --share-net is never used for a bot.
FLAGS = ("--unshare-all", "--unshare-user", "--clearenv", "--new-session", "--die-with-parent", "--cap-drop", "ALL")
# Bubblewrap 0.8.0 brought --disable-userns: no user namespace can be created inside the sandbox.
DISABLE_USERNS = (0, 8, 0)
# The host's programs, read-only: each kept as the symlink the host has, else bound.
HOST_DIRS = ("/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/libx32")
# The only parts of the host's /etc a bot sees, read-only (glob patterns, each match bound on its own).
HOST_ETC = ("ssl", "ca-certificates", "pki", "alternatives", "ld.so.*", "localtime", "nsswitch.conf", "hosts")
# The run's own paths: the name a caller uses in binds, the path in the sandbox, and whether the bot may write it.
BINDS = {"passwd": ("/etc/passwd", False), "group": ("/etc/group", False), "prefix": ("/opt/wouf", False),
         "box": ("/bot", True), "inbox": ("/inbox", False), "pack": ("/wouf", False),
         "bundle": ("/repo.bundle", False), "outbox": ("/outbox", True), "ctl": ("/run/wouf", False)}
# New for each sandbox, nothing of the host's: a private /tmp, a minimal /dev and the sandbox's own /proc.
PRIVATE = ("--tmpfs", "/tmp", "--dev", "/dev", "--proc", "/proc")
BRIDGE = ("network = bridge is refused in bwrap mode: bwrap shares this computer's network and loopback with the bot "
          "(its local services and session bus); use none or egress")
# Said at every start of a bwrap run: what it does not have that a container run has.
WEAKER = ("team: mode = bwrap: no syscall filter (no seccomp); "
          "the bot has its own namespaces, no network and only its own folders")
# The bot's PATH: the team prefix first (env/_prefix, read-only), then the host's programs, read-only (HOST_DIRS);
# nothing else of this computer's environment.
INSIDE_PATH = "/opt/wouf/bin:/usr/local/bin:/usr/bin:/bin"
UNUSABLE = ("mode = bwrap: bubblewrap cannot start a sandbox on this computer (is it installed, and are unprivileged "
            "user namespaces allowed?)")
# team bot stop: the run script's watchdog sends TERM to the agent CLI once ctl/stopped is there (/run/wouf/stopped
# inside), so the run still hands back its work; a sandbox still running this many seconds later is killed.
STOP_GRACE = 30
STOP_WATCH = ('( while [ ! -e /run/wouf/stopped ]; do sleep 1; done; kill -TERM "$p" 2>/dev/null ) >/dev/null 2>&1 &',
              "q=$!")
# The lines of teamlib.run's script the stop watchdog starts after (the CLI is $p) and ends with (the time limit's).
STARTED, ENDED = "\nw=$!\n", '\nkill "$w" 2>/dev/null\n'


def bwrap_version() -> tuple:
    """The installed bwrap's version as numbers, (0,) when there is none or it does not say; runs bwrap --version."""
    path = shutil.which("bwrap")
    if not path:
        return (0,)
    try:
        said = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return (0,)
    found = re.search(r"(\d+)\.(\d+)\.(\d+)", said)
    return tuple(int(part) for part in found.groups()) if found else (0,)



def scope_usable() -> bool:
    """Test the user manager, not merely whether systemd-run is installed."""
    try:
        return subprocess.run(["systemd-run", "--user", "--scope", "--quiet", "true"],
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


@lru_cache(maxsize=1)
def scope_no_expand_supported() -> bool:
    """Probe once per process whether systemd-run can leave command arguments literal."""
    try:
        help_text = subprocess.run(["systemd-run", "--help"], stdin=subprocess.DEVNULL,
                                   capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return "--expand-environment=" in help_text


def scope_environment() -> dict:
    return {name: os.environ[name] for name in ("PATH", "HOME", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")
            if name in os.environ}


MEMORY = re.compile(r"(\d+(?:\.\d+)?) ?([kmgtp]?)(?:i?b)?", re.IGNORECASE)


def systemd_memory(memory: str) -> str:
    """A container memory size (4g, 512m, 2048) as a byte count: systemd rejects lowercase suffixes like 4g."""
    match = MEMORY.fullmatch(memory.strip())
    if not match:
        die("invalid [environment] memory; set a size like 4g or 512m")
    return str(int(Decimal(match.group(1)) * 1024 ** "bkmgtp".index(match.group(2).lower() or "b")))


def limit_argv(argv: list[str], memory: str, cpus: str) -> list[str]:
    if not scope_usable():
        say("team: no CPU, memory or process limit on this computer", err=True)
        return argv
    try:
        quota = format(Decimal(cpus) * 100, "f")
        if "." in quota:
            quota = quota.rstrip("0").rstrip(".")
    except InvalidOperation:
        die("invalid [environment] cpus; set a number")
    if scope_no_expand_supported():
        expand = ["--expand-environment=no"]
    else:
        expand = []
        # Older systemd-run expands variables; $$ passes a literal $ through to the command.
        argv = [arg.replace("$", "$$") for arg in argv]
    return ["systemd-run", "--user", "--scope", "-p", f"MemoryMax={systemd_memory(memory)}", "-p", f"CPUQuota={quota}%",
            "-p", "TasksMax=1024", *expand, "env", "-i", *argv]

def host_mounts() -> list[str]:
    """The host's programs and the fixed /etc list, read-only, each only if it exists here."""
    argv: list[str] = []
    for path in HOST_DIRS:
        if os.path.islink(path):
            argv += ["--symlink", os.readlink(path), path]
        elif os.path.isdir(path):
            argv += ["--ro-bind", path, path]
    for pattern in HOST_ETC:
        for path in sorted(glob.glob(os.path.join("/etc", pattern))):
            if os.path.exists(path):
                argv += ["--ro-bind", path, path]
    return argv


def run_mounts(binds: dict) -> list[str]:
    """The run's own paths (BINDS names to host paths), each only if its source exists."""
    unknown = sorted(set(binds) - set(BINDS))
    if unknown:
        raise ValueError(f"unknown bwrap bind: {', '.join(unknown)}")
    argv: list[str] = []
    for name, (inside, writable) in BINDS.items():
        source = binds.get(name)
        if source is not None and os.path.exists(source):
            argv += ["--bind" if writable else "--ro-bind", os.fspath(source), inside]
    return argv


def task_binds(stage_dir, task: str, login_dir=None) -> list[str]:
    """The bwrap mounts of one run with a storage per task (plan T-0167, option B), all writable: the task's
    <stage_dir>/box/work at /bot/tasks/<task>, box/home at /bot/home, box/logs at /bot/logs, and login_dir at
    /bot/login only when it is not None. /bot itself stays part of the sandbox's own root, which is new for each run,
    so no other task's folder, HOME or receipts is there. A task id that could name another path is refused. Builds
    the arguments only: no file is made and no process started."""
    problem = task_problem(task)
    if problem:
        raise ValueError(problem)
    box = Path(stage_dir) / "box"
    argv = ["--bind", os.fspath(box / "work"), f"/bot/tasks/{task}", "--bind", os.fspath(box / "home"), "/bot/home",
            "--bind", os.fspath(box / "logs"), "/bot/logs"]
    if login_dir is not None:
        argv += ["--bind", os.fspath(login_dir), "/bot/login"]
    return argv


def box_argv(binds: dict, network: str, version: tuple | None = None) -> list[str]:
    """The bwrap argv of one bot sandbox, up to and including "--": the command follows. binds maps BINDS names to
    host paths; nothing else of the host is mounted. The bot has no network with none and with egress (it reaches
    the proxy through the relay on its own loopback); bridge is refused. version is the installed bwrap's (asked when
    not given), for --disable-userns."""
    if network == "bridge":
        raise ValueError(BRIDGE)
    if network not in ("none", "egress"):
        raise ValueError(f"network = {network} is not available in bwrap mode; use none or egress")
    found = bwrap_version() if version is None else version
    disable = ["--disable-userns"] if tuple(found) >= DISABLE_USERNS else []
    return ["bwrap", *FLAGS, *disable, *host_mounts(), *run_mounts(binds), *PRIVATE, "--chdir", "/", "--"]


def bwrap_usable() -> bool:
    """Whether one trial sandbox starts and exits cleanly here: bwrap installed and unprivileged user namespaces
    allowed. The version number alone proves neither (PLAN A1). Starts a process only when called."""
    if not shutil.which("bwrap"):
        return False
    try:
        done = subprocess.run([*box_argv({}, "none"), "/bin/sh", "-c", "exit 0"], stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


# ---------------------------------------------------------------- the run path (teamlib.run, through run.BOX)

def check(ini, dry: bool) -> None:
    """Before anything is staged: network = none or egress (bridge refused, saying why), then, outside a dry run, a
    trial sandbox."""
    network = get(ini, "environment", "network", "bridge")
    if network == "bridge":
        die(BRIDGE)
    if network not in ("none", "egress"):
        die(f"network = {visible(network)} is not available in bwrap mode; use none or egress")
    if not dry and not bwrap_usable():
        die(UNUSABLE)


def stage(member: str, connectors: list, stage_dir, keys: dict | None = None) -> dict:
    """The run's own folders, next to what teamlib.run staged: the bot's storage (made on its first run), the pack,
    a fresh outbox/, an empty ctl/ and the bot's passwd and group; with network = egress, the proxy in ctl/ and an
    empty egress/ for its log. Says what the sandbox lacks, once per run. keys: the run's key plan (None: its key
    in the bot), whose key mode a new box is born with and an old one must have (BOX_MODE)."""
    box = make_box(member, "bot" if keys is None else "proxy", (keys or {}).get("runner", "-"))
    for sub in ("outbox", "ctl", "etc", "egress"):
        run.remove_tree(stage_dir / sub)  # what an earlier bot left there, made unreadable included
        (stage_dir / sub).mkdir(mode=0o700)
    put(stage_dir / "etc" / "passwd", f"bot:x:{os.getuid()}:{os.getgid()}:bot:/bot/home:/bin/sh\n")
    put(stage_dir / "etc" / "group", f"bot:x:{os.getgid()}:\n")
    say(WEAKER, err=True)
    ini = config()
    staged = {"network": "none", "box": str(box), "pack": str(run.pack_stage(member, connectors, stage_dir)),
              "memory": get(ini, "environment", "memory", "4g"), "cpus": get(ini, "environment", "cpus", "2")}
    return {**staged, **egress_stage(stage_dir, keys)}


def launch(spec: dict) -> tuple:
    """(argv, environment) of the run's sandbox: the mount table of BINDS from the stage's own folders only (never
    run.json, result.json, output.log or the bot's logs), the run script, and an empty environment. The keys and
    WOUF_MASK of this run's values come on stdin (teamlib.run.execute). With network = egress the proxies are started
    once that argv is built (proxies_up), and the script starts the relays before anything else. First the box's
    key mode again, under member's lock: a reset since the run's check refuses its launch."""
    box_check(spec["member"], "proxy" if spec.get("key_proxy") else "bot", spec.get("runner", "-"))
    at = Path(spec["stage"])
    binds = {"passwd": at / "etc" / "passwd", "group": at / "etc" / "group", "box": spec["box"], "inbox": at / "in",
             "pack": spec["pack"], "outbox": at / "outbox", "ctl": at / "ctl", "prefix": prefix_dir() / "opt"}
    if spec.get("repo"):
        binds["bundle"] = at / "in" / "repo.bundle"
    argv = box_argv({name: str(path) for name, path in binds.items()}, spec["network"])
    script, proxy = egress_launch(spec, watched(spec["script"]))
    command = [shutil.which("bwrap") or "bwrap", *argv[1:-1], "--setenv", "PATH", INSIDE_PATH, *proxy, "--", "sh", "-c",
               script, "sh", *spec["argv"]]
    limited = limit_argv(command, spec.get("memory", "4g"), spec.get("cpus", "2"))
    env = scope_environment() if limited is not command else {}
    proxies_up(spec, command, env, limited)  # both: without --expand-environment, limit_argv writes each $ as $$
    return limited, env


def watched(script: str) -> str:
    """The run script with the stop watchdog: started with the time limit's, ended with it."""
    if script.count(STARTED) != 1 or script.count(ENDED) != 1:
        raise ValueError("the run script has no single place for the stop watchdog")
    script = script.replace(STARTED, STARTED + "\n".join(STOP_WATCH) + "\n")
    return script.replace(ENDED, '\nkill "$w" "$q" 2>/dev/null\n')


def collect(spec: dict, binary: list, skipped: list, masks=()) -> None:
    """After bwrap has exited: the proxy stopped and its log masked into egress.log (network = egress), outbox/out
    into out/ (regular files and real folders only, masked), and of outbox/logs only the bot's own receipts, a regular
    file, merged into its logs. Nothing else there is read."""
    proxy_down(spec, masks)
    at, member = Path(spec["stage"]), spec["member"]
    out, logs = at / "out", at / "outbox" / "logs"
    run.remove_tree(out)
    out.mkdir()
    skipped += ["out" if name == "." else f"out/{name}" for name in copy_regular(at / "outbox" / "out", out, binary)]
    receipts = logs / f"{member}.jsonl"
    if logs.is_symlink() or not os.path.lexists(receipts) or not stat.S_ISREG(os.lstat(receipts).st_mode):
        return
    run.merge_log(receipts, Path(spec["log_dir"]) / f"{member}.jsonl", masks)  # its folder made without a link


# ---------------------------------------------------------------- network = egress (the run path)

# The bot has no network. The egress proxy ([egress] proxy, empty: the pack's own), listens on ctl/egress.sock in
# a sandbox of its own that shares this computer's network; in the bot's sandbox the same program with --relay takes
# 127.0.0.1:3128 to that socket (ctl/ is /run/wouf in both, read-only in the bot's), and only loopback goes around
# it, as in a container run (teamlib.engine.EGRESS_ENV).
EGRESS: list = []  # this run's allowlist and proxy (teamlib.engine.egress_prepare), for stage in the same process
PROXY: list = []  # the running proxies' processes, in the supervisor, from launch to collect
SOCKET, PROGRAM = "egress.sock", "egress_proxy.py"
BOT_PROXY = {name: value.replace("//proxy:", "//127.0.0.1:") for name, value in engine.EGRESS_ENV.items()}
def relay(sock: str, port: int) -> str:
    """The relay of a port on the bot's loopback to a socket in ctl/, before the run script, waited for until it
    listens (/proc/net/tcp: the port in hex, 0A listening)."""
    return (f"python3 -I /run/wouf/{PROGRAM} --relay /run/wouf/{sock} --bind 127.0.0.1 --port {port} "
            "</dev/null >/dev/null 2>&1 &\n"
            f"i=0; while [ $i -lt 100 ] && ! grep -q ':{port:04X} 00000000:0000 0A' /proc/net/tcp; "
            "do i=$((i+1)); sleep 0.1; done\n")


RELAY = relay(SOCKET, engine.EGRESS_PORT)
# In the proxy's sandbox: the proxy until the supervisor's end of its stdin closes (collect, or the supervisor was
# killed), then TERM, on which the proxy removes its socket. Nothing is ever written to that stdin; fd 3 keeps it,
# since a background list reads /dev/null.
LIFELINE = ('exec 3<&0\npython3 -I "$0" "$@" </dev/null 3<&- & p=$!\n'
            '( cat <&3 >/dev/null; kill -TERM "$p" 2>/dev/null ) &\nexec 3<&-\nwait "$p"\n')
# Of /etc, the proxy sees HOST_ETC and the resolver's configuration.
PROXY_ETC = ("resolv.conf", "gai.conf", "host.conf")
PROXY_WAIT = 20
# proxies_end: the seconds a proxy has to end once its stdin is closed, then its sandbox is killed through the pid
# bwrap gave on --info-fd (INFO: its read end, by bwrap's pid), its init and with it all inside, then bwrap's group.
PROXY_END = 10
INFO: dict = {}

# [egress] keys = proxy (step 4 of docs/plans/KEY-PROXY.md): the key proxy ([egress] key_proxy, empty: the pack's
# own), in a second sandbox beside the egress proxy's, sharing this computer's network like it and listening on
# ctl/key.sock; a second relay in the bot's sandbox takes 127.0.0.1:8080 there. The routed real key reaches it on its
# stdin only; the bot gets the route's dummy (teamlib.keyroute.key_split) and the base URL.
KEY_SOCKET, KEY_PROGRAM, KEY_PORT = "key.sock", "key_proxy.py", 8080
KEY_CA = "key-ca.pem"  # [egress] key_ca in ctl/, read once at the key proxy start: the gateway's one added CA
KEY_ADDRESS = f"127.0.0.1:{KEY_PORT}"
KEY_RELAY = relay(KEY_SOCKET, KEY_PORT)
KEY_PROXY: list = []  # this run's proxy list (keys, routes, requests), from key_start to proxy_down
# The key proxy's own start, not LIFELINE: Python in place of sh, so the supervisor's pipe is its stdin, the keys
# first and then held open; its EOF (collect, or the supervisor's end) ends the proxy, which removes its socket.
KEY_START = 'exec python3 -I "$0" "$@"\n'
# Each proxy sandbox by its program in ctl/: its socket there, its raw log in egress/, its log in the stage, the
# line it says once it listens, its start script and its name in a message.
SANDBOXES = {PROGRAM: (SOCKET, "proxy.log", "egress.log", engine.EGRESS_READY, LIFELINE, "egress proxy"),
             KEY_PROGRAM: (KEY_SOCKET, "key-proxy.log", "key-proxy.log", "key-proxy: listening", KEY_START,
                           "key proxy")}


def egress_chosen(egress: dict) -> dict:
    """teamlib.engine.egress_prepare in bwrap mode: no container engine to check; the list is kept for stage."""
    EGRESS[:] = [egress]
    return egress


def egress_stage(stage_dir: Path, keys: dict | None = None) -> dict:
    """With network = egress: the proxy program into ctl/ (both sandboxes run it from there, read-only) and what
    the run's spec gets; nothing with none. bwrap_egress is the proxy sandbox's input; egress records the lists in
    run.json as container mode does (egress.private), which teamlib.engine.egress_end leaves alone in bwrap mode.
    keys: the run's key plan; a route to a pair of [egress] private (the team's model gateway) leaves that pair out
    of the egress proxy's pairs, so the bot reaches it through the key proxy alone."""
    if not EGRESS:
        return {}
    source = EGRESS[0]["source"]  # the path the run's check gave; opened again only through egress_proxy_text
    program = egress_proxy_text(source)
    if program is None:
        die(f"the egress proxy {visible(source)} is not a regular file; leave [egress] proxy empty for the pack's own")
    put(stage_dir / "ctl" / PROGRAM, program)
    lists = {"allow": list(EGRESS[0]["allow"]), "private": egress_pairs(EGRESS[0].get("private", []), keys)}
    if EGRESS[0].get("parent"):  # [egress] parent: both proxies' sandboxes get it, run.json records it
        lists["parent"] = EGRESS[0]["parent"]
    if EGRESS[0].get("ech"):  # [egress] ech: the egress proxy's alone, run.json records it
        lists["ech"] = list(EGRESS[0]["ech"])
    return {"network": "egress", "bwrap_egress": lists, "egress": dict(lists)}


def egress_pairs(pairs: list, keys: dict | None) -> list:
    """The egress proxy's private pairs: [egress] private without the pair a run's key route ends at, which is the
    key proxy's alone (proxy_args); never :3128's, so the bot has no way to the gateway past the key proxy."""
    route = keys.get("route") if keys else None
    routed = route["host"] if route and keyroute.is_private(route) else None
    return [pair for pair in pairs if pair != routed]


def egress_launch(spec: dict, script: str) -> tuple[str, list[str]]:
    """With network = egress: the script with the relay first and the bot's proxy variables; with keys = proxy also
    the key proxy's relay and the base URL, and NO_PROXY naming the key proxy's host. The script as it is without."""
    if not spec.get("bwrap_egress"):
        return script, []
    variables = dict(BOT_PROXY)
    if KEY_PROXY:
        script = KEY_RELAY + script
        variables.update(key_variables(KEY_PROXY[0]["routes"][0]))
    return RELAY + script, [arg for name, value in variables.items() for arg in ("--setenv", name, value)]


def key_variables(route: dict) -> dict:
    """The bot's NO_PROXY and no_proxy with the key proxy's host added where it is not named (an http:// base URL
    must not go to :3128), and the route's base URL at the key proxy's address."""
    host = KEY_ADDRESS.rsplit(":", 1)[0]
    near = {name: BOT_PROXY[name] + ("" if host in BOT_PROXY[name].split(",") else f",{host}")
            for name in ("NO_PROXY", "no_proxy")}
    return {**near, **keyroute.base_url(route, KEY_ADDRESS)}


def key_start(spec: dict, proxy: dict) -> str:
    """teamlib.keyroute.START["bwrap"]: the key proxy's program into ctl/ and its proxy list kept for launch, which
    starts it once the end check has seen the bot's final environment and argv (proxies_up); nothing starts here.
    The address the bot reaches it at, through its relay."""
    if not spec.get("bwrap_egress"):
        keyroute.refuse(spec["runner"], "needs the egress proxy's sandbox beside its own (network = egress)")
    program = egress_proxy_text(proxy["program"])
    if program is None:
        keyroute.refuse(spec["runner"], f"needs the key proxy: {visible(proxy['program'])} is not a regular file")
    put(Path(spec["stage"]) / "ctl" / KEY_PROGRAM, program)
    if proxy.get("ca"):  # [egress] key_ca for a private route: read once, by the rule of the proxy's own file
        text = egress_proxy_text(proxy["ca"])
        if text is None:
            keyroute.refuse(spec["runner"], f"has [egress] key_ca {visible(proxy['ca'])}, which is not a regular file "
                                            "in this project (no link or .. is followed)")
        put(Path(spec["stage"]) / "ctl" / KEY_CA, text)
    KEY_PROXY[:] = [proxy]
    return KEY_ADDRESS


keyroute.START["bwrap"] = key_start


def proxies_up(spec: dict, command: list[str], env: dict, limited=()) -> None:
    """With network = egress, before the bot's sandbox: with keys = proxy the end check on the bot's final
    environment and argv (as built and as limit_argv gave it) and on the key proxy's argv, then the key proxy with
    its keys on stdin; then the egress proxy. Any abort after the key proxy's start (a refusal or an error) ends both
    and removes their sockets."""
    if not spec.get("bwrap_egress"):
        return
    if KEY_PROXY:
        keyroute.model_host_closed(spec, spec["bwrap_egress"]["allow"])  # no way to the model past the relay
        keyroute.end_check(spec, KEY_PROXY[0]["keys"], {}, {}, wrapped(spec, command, env, limited))
    try:
        if KEY_PROXY:
            keys = KEY_PROXY[0]["keys"]
            proxy_up(spec, KEY_PROGRAM, "".join(f"{name}={value}\n" for name, value in keys.items()) + "\n")
        proxy_up(spec)
    except BaseException:
        proxy_down(spec)
        raise


def wrapped(spec: dict, command: list[str], env: dict, limited=()) -> list[tuple[str, str]]:
    """(place, text) of what launch built around the bot, for the end check: each --setenv of the bot's sandbox
    (PATH, the proxy variables, the base URL) and the environment it is started with, every word of its argv (the
    run script with the relays) before and after limit_argv, and the key proxy sandbox's argv. A command without
    its script refuses the run."""
    cut = next((i for i in range(len(command)) if command[i:i + 3] == ["--", "sh", "-c"]), None)
    if cut is None:
        keyroute.refuse(spec["key_proxy"]["runner"], "cannot check what reaches the bot: no -- sh -c in its sandbox")
    places = [("the bot's environment", f"{command[i + 1]}={command[i + 2]}") for i in range(cut)
              if command[i] == "--setenv"]
    places += [("the bot's environment", f"{name}={value}") for name, value in env.items()]
    places += [("the bot's argv", word) for word in [*command, *limited]]
    return places + [("the key proxy's argv", word) for word in proxy_argv(spec, KEY_PROGRAM)]


def proxy_argv(spec: dict, program: str = PROGRAM) -> list[str]:
    """A proxy's sandbox: its own namespaces but this computer's network, no variable, the host's programs and
    resolver read-only, ctl/ writable at /run/wouf for the socket with the program in it read-only. Its socket is
    /run/wouf/<socket> there, whatever the length of the stage's host path (AF_UNIX takes 108 bytes). No
    --die-with-parent: its start script ends it on the EOF of its stdin, so that its socket goes too."""
    ctl, inside = os.path.join(spec["stage"], "ctl"), BINDS["ctl"][0]
    disable = ["--disable-userns"] if bwrap_version() >= DISABLE_USERNS else []
    etc = [arg for name in PROXY_ETC if os.path.exists(f"/etc/{name}") for arg in ("--ro-bind", f"/etc/{name}",
                                                                                   f"/etc/{name}")]
    ca = key_ca_bind(ctl, inside) if program == KEY_PROGRAM else []
    return [shutil.which("bwrap") or "bwrap", "--unshare-all", "--share-net", "--unshare-user", "--clearenv",
            "--new-session", "--cap-drop", "ALL", *disable, *host_mounts(), *etc, *PRIVATE, "--bind", ctl, inside,
            "--ro-bind", os.path.join(ctl, program), f"{inside}/{program}", *ca, "--chdir", "/", "--setenv", "PATH",
            INSIDE_PATH, "--", "sh", "-c", SANDBOXES[program][4], f"{inside}/{program}", *proxy_args(spec, program)]


def key_ca_bind(ctl: str, inside: str) -> list[str]:
    """The key proxy sandbox's read-only bind of [egress] key_ca in ctl/, where its run has one."""
    return ["--ro-bind", os.path.join(ctl, KEY_CA), f"{inside}/{KEY_CA}"] if KEY_PROXY[0].get("ca") else []


def proxy_args(spec: dict, program: str) -> list[str]:
    """The egress proxy's: its socket, the allowlist and the private pairs. The key proxy's: its socket, the routes
    (PREFIX=HOST,HEADER,KEYNAME,PATH...: names only, the key comes on stdin), the request cap of [budget]
    requests_per_run, and for a route to a pair of [egress] private that pair (--private) and [egress] key_ca
    (--ca-file); both get [egress] parent, which never carries a private pair."""
    inside = BINDS["ctl"][0]
    parent = ["--parent", spec["bwrap_egress"]["parent"]] if spec["bwrap_egress"].get("parent") else []
    ech = [arg for host in spec["bwrap_egress"].get("ech", []) for arg in ("--ech", host)]  # the egress proxy's
    if program == KEY_PROGRAM:
        return ["--key-unix", f"{inside}/{KEY_SOCKET}", *key_args(KEY_PROXY[0], inside), *parent]
    allow = [arg for host in spec["bwrap_egress"]["allow"] for arg in ("--allow", host)]
    allow += [arg for pair in spec["bwrap_egress"].get("private", []) for arg in ("--private", pair)]
    return ["--unix", f"{inside}/{SOCKET}", *allow, *parent, *ech]


def key_args(proxy: dict, inside: str) -> list[str]:
    """The key proxy's routes, its request cap, the pair of a route to [egress] private and [egress] key_ca."""
    routes = [arg for r in proxy["routes"] for arg in
              ("--route", ",".join([f"{r['prefix']}={r['host']}", r["header"], r["key"], *r["paths"]]))]
    cap = ["--max-requests", str(proxy["requests"])] if proxy.get("requests") else []
    pairs = [arg for r in proxy["routes"] if keyroute.is_private(r) for arg in ("--private", r["host"])]
    ca = ["--ca-file", f"{inside}/{KEY_CA}"] if proxy.get("ca") else []
    return [*routes, *cap, *pairs, *ca]


def proxy_up(spec: dict, program: str = PROGRAM, stdin: str = "") -> None:
    """A proxy started and listening before the bot's sandbox is: its output (its banner and one line per
    connection or request) into its raw log in egress/, an empty environment, on its stdin only `stdin` (the key
    proxy's keys; the pipe stays open). bwrap says the pid of the sandbox's init on --info-fd, for proxies_end."""
    at = Path(spec["stage"])
    socket_name, log_name, _, ready, _, name = SANDBOXES[program]
    raw = at / "egress" / log_name
    (at / "ctl" / socket_name).unlink(missing_ok=True)
    argv, (info, write) = proxy_argv(spec, program), os.pipe()
    os.set_blocking(info, False)
    try:
        with raw.open("w", encoding="utf-8") as log:
            PROXY.append(subprocess.Popen([argv[0], "--info-fd", str(write), *argv[1:]], env={}, stdin=subprocess.PIPE,
                                          stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                                          pass_fds=(write,)))
    except BaseException:
        os.close(info)
        raise
    finally:
        os.close(write)
    INFO[PROXY[-1].pid] = info
    feed(PROXY[-1], stdin)
    deadline = time.monotonic() + PROXY_WAIT
    while ready not in raw.read_text(encoding="utf-8", errors="replace"):
        if time.monotonic() > deadline or PROXY[-1].poll() is not None:
            proxy_failed(spec, raw, name)
        time.sleep(0.1)


def feed(proc: subprocess.Popen, text: str) -> None:
    """`text` on the proxy's stdin, which stays open; a proxy that ended already is left to proxy_up's wait."""
    if not text:
        return
    try:
        proc.stdin.write(text.encode())
        proc.stdin.flush()
    except OSError:
        pass


def proxy_failed(spec: dict, raw: Path, name: str) -> None:
    """A proxy that did not start: both proxies ended, then the run stops with the end of its log, masked."""
    masks = [value for proxy in KEY_PROXY for value in proxy["keys"].values()]
    said = visible(mask_secrets(raw.read_text(encoding="utf-8", errors="replace").strip(), masks))[-300:]
    proxy_down(spec)
    die(f"the {name} did not start: {said}")  # masked whole, then cut: no key is cut in two


def proxy_down(spec: dict, masks=()) -> None:
    """The proxies ended (their stdin closed; one still there PROXY_END s later killed), their sockets gone,
    and each log into the stage (egress.log, key-proxy.log), masked, the key proxy's keys included; the raw ones are
    removed. No-op without egress."""
    if not spec.get("bwrap_egress"):
        return
    masks = [*masks, *(value for proxy in KEY_PROXY for value in proxy["keys"].values())]
    KEY_PROXY.clear()
    proxies_end()
    at = Path(spec["stage"])
    for socket_name, log_name, kept, *_ in SANDBOXES.values():
        (at / "ctl" / socket_name).unlink(missing_ok=True)
        raw = at / "egress" / log_name
        if raw.is_file() and not raw.is_symlink():
            lines = [line for line in raw.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
            put(at / kept, mask_secrets("".join(f"{line}\n" for line in lines), masks))
            raw.unlink()


def proxy_down_said(spec: dict, masks=()) -> None:
    """proxy_down in teamlib.run.supervise's failure path: an error in it is said, masked, and not raised, so the
    clean-up after it (result.json, the lead log, the release, the record) still runs, with the run's own reason."""
    masks, reason = [*masks, *(value for proxy in KEY_PROXY for value in proxy["keys"].values())], LAST_ERROR[0]
    try:
        proxy_down(spec, masks)
    except BaseException as error:  # the run's own error is raised after the clean-up
        LAST_ERROR[0] = reason
        said = visible(mask_secrets(f"{type(error).__name__}: {error}", masks))[:300]
        try:  # a stderr that cannot be written (full, closed) does not stop the clean-up either
            say(f"team: the proxies of this run did not end cleanly: {said}", err=True)
        except (OSError, ValueError):
            pass


def proxies_end() -> None:
    """Every running proxy's stdin closed at once, then each waited for; one still there PROXY_END s later is killed:
    its sandbox's init (the pid from --info-fd; the sandbox has a session of its own), then bwrap's process group."""
    for proc in PROXY:
        try:
            proc.stdin.close()
        except OSError:
            pass
    for proc in PROXY:
        try:
            proc.wait(PROXY_END)
        except subprocess.TimeoutExpired:
            sandbox_kill(INFO.get(proc.pid))
            signal_group(proc.pid, 9)
            proc.wait()
    for info in INFO.values():
        os.close(info)
    INFO.clear()
    PROXY.clear()


def sandbox_kill(info: int | None) -> None:
    """The sandbox's init killed, by the pid bwrap wrote on --info-fd ("child-pid"), when it wrote one: the kernel
    then kills everything in its PID namespace. bwrap is still there, so that pid is still its child's."""
    try:
        said = os.read(info, 4096) if info is not None else b""
    except OSError:
        said = b""
    found = re.search(rb'"child-pid": *(\d+)', said)
    if found:
        try:
            os.kill(int(found.group(1)), 9)
        except (ProcessLookupError, PermissionError):
            pass


# ---------------------------------------------------------------- the bot lifecycle (teamlib.engine, engine.BOX)

# What team bot does here in bwrap mode; reset and remove stay engine's (archive and remove env/<member>, box/ in it,
# links kept as links), and call stop, drop and create here.
ACTIONS = ("create", "stop", "inspect", "login")


def bot_command(ini, action: str, member: str, decl: dict, rest: list[str]) -> None:
    {"create": create, "stop": stop, "inspect": inspect, "login": login}[action](ini, member, decl, rest)


def make_box(member: str, mode: str | None = None, runner: str = "-") -> Path:
    """env/<member>/box, the bot's /bot, readable by this user only; logs/ next to it. Its key mode is fixed before
    the box's own mkdir (box_born); with mode, a box of another mode refuses the run. Without (a login), a new box
    is born a bot's: the CLI keeps its sign-in there."""
    try:  # from the team folder down, never through a link (os.mkdir with dir_fd, folders opened O_NOFOLLOW)
        mkdir_below(team_dir(), ("env", member, "logs"))
        box_birth(member, mode, runner)
        mkdir_below(team_dir(), ("env", member, "box"), 0o700)
    except OSError as error:
        die(visible(f"env/{member}: not made: {error.strerror or error} (links are not followed)"))
    return env_dir() / member / "box"


# The key mode of a box (decided 2026-12-17, #247): two runs of one member with different key modes cannot share a
# box; changing the mode needs team bot reset. env/<member>/box-mode, beside the box and outside every sandbox's
# binds (no bot can write or change it), holds "bot" or "proxy". It is fixed when the box is born, before the box's
# own mkdir: written whole under a name of its own (O_CREAT | O_EXCL | O_NOFOLLOW), then put in place with link(),
# which fails when one is there; a run that loses that race reads the winner's mode. Every run, of either kind,
# compares it with its own key plan before it stages anything (keyroute.key_plan through keyroute.BOX), where it
# makes the box, and again at its launch. A box without one (from before) counts as "bot". Nothing in the box is
# read, and team bot reset archives env/<member>, box and mode together.
#
# Reset and launch are serialized per member, one boundary (round 4 of #247): env/.locks/<member>, an fcntl lock,
# so a crash frees it. A run holds it shared from the moment it resolves the box (box_kept) until its sandbox's
# process group is registered in result.json: team run until its supervisor says running, the supervisor from
# before that until the launch. team bot reset and team bot remove take it exclusive, then stop the member's runs
# and refuse while one of its process groups is still there. Runs never wait for each other; nothing else takes it.
LOCKS = ".locks"  # env/.locks/<member>: the lock of reset against launch
LOCK_WAIT = 60  # s a reset waits for runs between their box check and their launch, and a run for a reset
HELD: dict = {}  # member: the descriptor of this process's lock


def box_lock(member: str, exclusive: bool = False) -> None:
    """member's lock, shared for a run, exclusive for a reset or remove; held by this process until box_unlock or
    its end. Taken once per process; one not got within LOCK_WAIT s refuses, naming what holds it."""
    if member in HELD:
        return
    try:  # from the team folder down, never through a link
        mkdir_below(team_dir(), ("env", LOCKS), 0o700)
        folder = folder_below(team_dir(), ("env", LOCKS), False)
        try:
            fd = os.open(member, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=folder)
        finally:
            os.close(folder)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            raise OSError("not a regular file")
    except OSError as error:
        die(visible(f"env/{LOCKS}/{member}: not opened: {error.strerror or error} (links are not followed)"))
    deadline = time.monotonic() + LOCK_WAIT
    while not box_try(fd, exclusive):
        if time.monotonic() > deadline:
            os.close(fd)
            die(f"{member}: a reset of it is under way; run it again when that is done" if not exclusive else
                f"{member}: a run of it is between its box check and its launch, or a login of it runs; "
                "reset it again when that is done")
        time.sleep(0.1)
    HELD[member] = fd


def box_try(fd: int, exclusive: bool) -> bool:
    """Whether the lock on fd was got now."""
    try:
        fcntl.flock(fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def box_unlock(member: str) -> None:
    """member's lock let go by this process (its run's process group is registered, or its supervisor runs)."""
    fd = HELD.pop(member, None)
    if fd is not None:
        os.close(fd)


def box_reset(ini, member: str) -> None:
    """What team bot reset and team bot remove do first in bwrap mode: member's lock taken exclusive (after any run
    between its box check and its launch), the member's runs stopped as before, and a refusal while one of their
    process groups is still there. The lock is held until the command ends."""
    box_lock(member, exclusive=True)
    engine.bot_command(ini, "stop", member, [])
    box_quiet(member)


def box_quiet(member: str) -> None:
    """A reset's or remove's refusal while a process group of member's runs is still there, a few seconds after
    team bot stop: its box and files stay."""
    deadline = time.monotonic() + 5
    while True:
        groups = [result["group"] for result in map(read_json, (env_dir() / member / "tasks").glob("*/result.json"))
                  if result.get("state") == "running" and isinstance(result.get("group"), int)
                  and signal_group(result["group"], 0)]
        if not groups or time.monotonic() > deadline:
            break
        time.sleep(0.2)
    if groups:
        die(f"{member}: a run's sandbox is still there (process group {groups[0]}); its box and files stay: "
            f"stop it, then reset again")


BOX_MODE = "box-mode"
KEY_MODES = ("bot", "proxy")


def box_mode(member: str) -> str | None:
    """The key mode of member's box (BOX_MODE, read without a link); "bot" for a box without one; None for neither.
    A mode file that is not a regular file or holds anything else is an OSError."""
    text = read_below(team_dir(), ("env", member, BOX_MODE))  # from the team folder down, no link followed
    if text is None:
        return "bot" if os.path.lexists(env_dir() / member / "box") else None
    if text.strip() not in KEY_MODES:
        raise OSError(f"env/{member}/{BOX_MODE} holds no key mode")
    return text.strip()


def box_birth(member: str, mode: str | None, runner: str) -> None:
    """Before the box's own mkdir: its key mode fixed (mode, or "bot" for a login's), and with mode a box of
    another mode refused."""
    born = box_born(member, mode or "bot")
    if mode and born != mode:
        box_refused(member, born, mode, runner)


def box_born(member: str, mode: str) -> str:
    """The key mode of member's box, fixed now when it has none written: mode for a new box, "bot" for an old box
    without one; a run that loses the race gets the winner's."""
    found = box_mode(member)
    if not os.path.lexists(env_dir() / member / BOX_MODE):
        box_settle(member, found or mode)
    return box_mode(member) or found or mode


def box_settle(member: str, mode: str) -> None:
    """BOX_MODE put in place whole: written under a name of this process, linked to BOX_MODE (no link followed, an
    existing one kept: that run won), the own name removed."""
    folder = folder_below(team_dir(), ("env", member), True)
    own = f".{BOX_MODE}.{os.getpid()}.{os.urandom(4).hex()}"
    try:
        fd = os.open(own, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            sink(handle, f"{mode}\n")
        try:
            os.link(own, BOX_MODE, src_dir_fd=folder, dst_dir_fd=folder, follow_symlinks=False)
        except FileExistsError:
            pass
    finally:
        with contextlib.suppress(OSError):
            os.unlink(own, dir_fd=folder)
        os.close(folder)


def box_kept(member: str, mode: str, runner: str) -> None:
    """keyroute.BOX["bwrap"]: a run of member with key mode `mode` on a box of another mode is refused, before
    anything is staged; no box yet: its stage gives the new one this mode. The run holds member's lock from here
    (box_lock) until its process group is registered."""
    box_lock(member)
    box_check(member, mode, runner)


def box_check(member: str, mode: str, runner: str) -> None:
    """A box of member whose key mode is not mode refused (one that cannot be read too); no lock taken."""
    try:
        found = box_mode(member)
    except OSError:
        found = "unreadable"
    if found and found != mode:
        box_refused(member, found, mode, runner)


vars(keyroute).setdefault("BOX", {})["bwrap"] = box_kept  # BOX also for a keyroute of before it (golden tests)


def box_refused(member: str, found: str, mode: str, runner: str) -> None:
    """The refusal of a run whose key mode is not its box's: names the modes and the reset, never a value."""
    keys = {"bot": "the key in the bot", "proxy": "[egress] keys = proxy"}
    die(f"{runner} on {member}: its box has key mode {found}, this run {mode} ({keys[mode]}); two runs of one member "
        f"with different key modes cannot share a box, and a box used with the key in the bot may keep it: give "
        f"{member} a new box first: team bot reset {member}")


def create(ini, member: str, decl: dict, rest: list[str]) -> None:
    if decl.get("status", "active") not in ("active", "trial"):
        die(f"{member} is {decl.get('status')}; the human approves it first (set status: active)")
    box = make_box(member, "proxy" if keyroute.keys_on(ini) else "bot", runner_named(ini, decl))
    ensure_prefix(ini)
    lead_log("-", "done", f"created {member}")
    say(f"{display(ini, decl)} is ready: folder {box} (bwrap sandbox, seen as /bot)")


def stop(ini, member: str, decl: dict, rest: list[str]) -> None:
    """stopped and ctl/stopped for each running task: the run script ends the agent CLI with TERM and still hands
    back what it did. Each sandbox still running STOP_GRACE s later is killed with its process group."""
    groups, stopped = [], 0
    for state in (env_dir() / member / "tasks").glob("*/result.json"):
        result = read_json(state)
        if result.get("state") != "running":
            continue
        put(state.parent / "stopped", "")
        ctl = state.parent / "ctl"
        if ctl.is_dir() and not ctl.is_symlink():
            put(ctl / "stopped", "")
        stopped += 1
        groups += [result["group"]] if isinstance(result.get("group"), int) else []
    deadline = time.monotonic() + STOP_GRACE
    while groups and time.monotonic() < deadline:
        time.sleep(0.2)
        groups = [group for group in groups if signal_group(group, 0)]
    for group in groups:
        signal_group(group, 9)
    lead_log("-", "done", f"stopped {member} ({stopped} running)")
    say(f"{display(ini, decl)}: stopped {stopped} running task(s)")


def drop(member: str) -> None:
    """Remove env/<member> after engine archived it, for reset and remove: the bot owns its box and may have made
    folders in it read-only, so they are opened first (teamlib.run.remove_tree, no link followed); a storage that
    stays is an error, never a done."""
    try:
        run.remove_tree(env_dir() / member)
    except OSError as error:
        die(f"the storage of {member} could not be removed ({type(error).__name__}); its archive is kept")
    if os.path.lexists(env_dir() / member):
        die(f"the storage of {member} could not be removed; its archive is kept")


def signal_group(group: int, signal: int) -> bool:
    """Whether the process group was there for the signal (0: only asks)."""
    try:
        os.killpg(group, signal)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def inspect(ini, member: str, decl: dict, rest: list[str]) -> None:
    """The names in a folder of the box (or the one file), shown as /bot/...: a folder ends in /, a link in @. No
    link is followed, so nothing outside the box is listed."""
    box = env_dir() / member / "box"
    parts = [part for part in (rest[0] if rest else "").split("/") if part not in ("", ".")]
    lead_log("-", "done", f"inspected {member} /bot/{'/'.join(parts)}")
    if not box.is_dir() or box.is_symlink():
        die(f"{member} has no storage yet: team bot create {member}")
    here = box
    for part in parts:
        here = here / part
        if part == ".." or here.is_symlink() or not here.exists():
            die(f"/bot/{visible('/'.join(parts))}: not in the storage of {member} (links are not followed)")
    found = sorted(here.iterdir()) if here.is_dir() else [here]
    say("\n".join("/bot/" + visible("/".join(path.relative_to(box).parts))
                  + ("@" if path.is_symlink() else "/" if path.is_dir() else "") for path in found))


def runner_named(ini, decl: dict) -> str:
    """The runner a refusal names: picked as a run picks it; "auto" where none is found (said nowhere)."""
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            return engine.pick_runner(ini, decl.get("runner"))
    except SystemExit:
        return "auto"


def in_box(member: str, script: str, ctl: Path | None = None, mode: str | None = None,
           **streams) -> subprocess.CompletedProcess:
    """script in a sandbox on the bot's storage alone: box as /bot, HOME=/bot/home, its own passwd, no network and
    no variable of this computer's environment but TERM. With ctl (a started proxy's ctl/, read-only at /run/wouf),
    the relay first and the proxy's variables, as in an egress run: still no network of its own. With mode, a box
    of another key mode refuses (make_box). It holds member's lock (shared, like a run) from the box check until
    its sandbox ends, so a reset waits for it and cannot give member a new box under it (a login has no process
    group a reset could stop); a lock this process held before stays held."""
    taken = member not in HELD
    box_lock(member)
    try:
        return boxed(make_box(member, mode, "login" if mode else "-"), script, ctl, streams)
    finally:
        if taken:
            box_unlock(member)


def boxed(box: Path, script: str, ctl: Path | None, streams: dict) -> subprocess.CompletedProcess:
    """in_box's sandbox on box, run to its end."""
    with tempfile.TemporaryDirectory() as etc:
        put(Path(etc) / "passwd", f"bot:x:{os.getuid()}:{os.getgid()}:bot:/bot/home:/bin/sh\n")
        put(Path(etc) / "group", f"bot:x:{os.getgid()}:\n")
        binds = {"passwd": str(Path(etc) / "passwd"), "group": str(Path(etc) / "group"), "box": str(box),
                 "prefix": str(prefix_dir() / "opt")}
        if ctl is not None:
            binds["ctl"] = str(ctl)
        argv = box_argv(binds, "none")
        term = os.environ.get("TERM", "")
        shown = ["--setenv", "TERM", term] if re.fullmatch(r"[A-Za-z0-9._+-]{1,64}", term) else []
        proxy = [arg for name, value in BOT_PROXY.items() for arg in ("--setenv", name, value)] if ctl else []
        return subprocess.run([shutil.which("bwrap") or "bwrap", *argv[1:-1], "--setenv", "PATH", INSIDE_PATH,
                               "--setenv", "HOME", "/bot/home", *shown, *proxy, "--", "sh", "-c",
                               (RELAY if ctl else "") + script], env={}, **streams)


def login_check(member: str, test: str) -> bool:
    """teamlib.engine.login_check in bwrap mode: the runner's login_check in a sandbox on the box."""
    try:
        return in_box(member, test, stdin=subprocess.DEVNULL, capture_output=True).returncode == 0
    except OSError:
        return False


def login_proxy(ini, member: str, runner: str, stage: Path) -> dict | None:
    """The proxy of a login: [egress] proxy (empty: the pack's own) into ctl/, and of the network only the runner's
    model and login hosts ([egress] needs.<runner>, else the built-in list of its CLI), never [egress] allow; None
    where that file is refused, and the login then has no network. The box never shares this computer's network
    (FLAGS)."""
    program = egress_proxy_text(egress_proxy_name(ini))
    if program is None:
        say(f"team: {egress_proxy_said(ini)} is not a regular file in this project: the login of {member} has no "
            f"network; a runner that signs in online needs the egress proxy: {PROXY_FIX}", err=True)
        return None
    put(stage / "ctl" / PROGRAM, program)
    allow = engine.egress_needs(ini, runner)
    say(f"team: the login of {member} reaches: {' '.join(allow) or 'nothing but the proxy'}"
        + ("" if allow else f"; name its hosts in [egress] needs.{runner}"), err=True)
    return {"allow": allow, **usage.egress_via(ini)}


def login(ini, member: str, decl: dict, rest: list[str]) -> None:
    """The runner's login, interactive, in a sandbox on the bot's own storage; the login stays there and never
    reaches this computer. Then its login_check, the same way. A sign-in is a bot's: never on a proxy box."""
    runner = engine.pick_runner(ini, decl.get("runner"))
    box_check(member, "bot", runner)  # early, no lock; in_box checks again under the lock where it makes the box
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        die(f"'team bot login {member}' needs a person: run it in your own terminal, not through an agent")
    command = get(ini, f"runner.{runner}", "login")
    if not engine.uses_login(ini, runner) or not command:
        die(f"[runner.{runner}] needs auth = login and a login command for this")
    if not bwrap_usable():
        die(UNUSABLE)
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        for sub in ("ctl", "egress"):
            (stage / sub).mkdir(mode=0o700)
        spec = {"stage": str(stage), "bwrap_egress": login_proxy(ini, member, runner, stage)}
        try:
            if spec["bwrap_egress"]:
                proxy_up(spec)  # inside the try: an interrupt while it starts still ends it
            ctl = stage / "ctl" if spec["bwrap_egress"] else None
            done = in_box(member, f'mkdir -p "$HOME" && {command}', ctl=ctl, mode="bot")
        finally:
            proxy_down(spec)  # its log masked by the sinks, which bin/team gave every stored value
            kept = stage / "egress.log"
            if kept.is_file():
                try:  # from the team folder down, never through a link or into a FIFO
                    put_below(team_dir(), ("env", member, "logs", "login-egress.log"), kept.read_text(encoding="utf-8"))
                except OSError as error:
                    say(visible(f"login-egress.log of {member} not written: {error.strerror or error}"), err=True)
    ok = engine.login_check(ini, member, runner)
    lead_log("-", "done" if done.returncode == 0 and ok is not False else "failed", f"login {member} ({runner})")
    say(f"{display(ini, decl)}: login {'done' if ok else 'not confirmed' if ok is None else 'missing'}")


# ---------------------------------------------------------------- the team prefix (team image, bot create)

# env/_prefix stands in for the team image: opt/ is /opt/wouf in every bot sandbox (read-only, /opt/wouf/bin first
# on PATH), stamp.json the recipe hash it was built from, build.log the last build's output, masked. The recipe is
# the image's without root: the runners' install lines, the connectors' and team/provision.sh, each run as this user
# in a build sandbox with no network of its own, behind the egress proxy ([egress] allow and the install hosts), the
# new prefix writable at /opt/wouf and a HOME that is thrown away. [environment] setup and a line that fails for lack
# of root are skipped and named; nothing is ever retried as root. Its output is masked like a run's: bin/team gave the
# sinks every stored value before any command.
PREFIX = "_prefix"
NEEDS_ROOT = "needs root: ask the human to install it on this computer"
# What a line says when it failed for lack of root: a host folder it may not write, a package manager's lock, sudo.
ROOT_SAID = re.compile(r"permission denied|read-only file system|operation not permitted|are you root|must be root|"
                       r"need to be root|run as root|superuser|root privileges|eacces|could not open lock file|"
                       r"unable to acquire|no new privileges|^sudo: ", re.IGNORECASE | re.MULTILINE)
# The registries of the installers a line names, besides each URL's host.
INSTALL_HOSTS = {"npm": ("registry.npmjs.org",), "npx": ("registry.npmjs.org",),
                 "pip": ("pypi.org", "files.pythonhosted.org"), "pip3": ("pypi.org", "files.pythonhosted.org")}
BUILD_HOME, LINE_LIMIT = "/home/wouf", 1800


def prefix_dir() -> Path:
    return env_dir() / PREFIX


def prefix_recipe(ini) -> tuple[list[str], list[str]]:
    """(the lines a build runs, the lines it skips): the image recipe's RUN lines, setup skipped."""
    runners, warnings = engine.image_runners(ini)
    for warning in warnings:
        say(f"team: {warning}", err=True)
    if "auto" in runners:
        die(engine.NEEDS_RUNNER)
    lines = [install_line(ini, runner) for runner in sorted(runners)]  # {version}: the runner's pin
    for name in sorted({c for decl in active_bots() for c in words(decl.get("connectors", ""))}):
        try:
            lines.append(engine.connector(name).get("install", ""))
        except SystemExit:  # already named on stderr; only the bot that lists it is stopped, when it runs
            continue
    provision = team_dir() / "provision.sh"
    if provision.is_file():
        lines += [line for line in provision.read_text(encoding="utf-8").splitlines()
                  if not line.lstrip().startswith("#")]
    setup = get(ini, "environment", "setup")
    return [line.strip() for line in lines if line and line.strip()], [setup.strip()] if setup else []


def install_hosts(lines: list[str]) -> list[str]:
    """The hosts the lines name: each URL's host name (no address), and the registry of an installer they use."""
    hosts: list[str] = []
    for line in lines:
        found = [host.lower().rstrip(".") for host in re.findall(r"https?://([A-Za-z0-9.-]+)", line)]
        found += [host for word in re.findall(r"[\w.-]+", line) for host in INSTALL_HOSTS.get(word, ())]
        hosts += [host for host in found if engine.EGRESS_HOST.fullmatch(host)
                  and not host.rsplit(".", 1)[-1][:1].isdigit() and host not in hosts]
    return hosts


def prefix_command(ini) -> int:
    """team image in bwrap mode."""
    say(str(ensure_prefix(ini)))
    return 0


def ensure_prefix(ini) -> Path:
    """env/_prefix/opt, built when its stamp does not match the recipe. A failed line keeps the prefix there was."""
    lines, skipped = prefix_recipe(ini)
    home, digest = prefix_dir(), hashlib.sha256(json.dumps(lines).encode()).hexdigest()[:16]
    stamp = read_json(home / "stamp.json")
    if stamp.get("recipe") == digest and (home / "opt").is_dir() and not (home / "opt").is_symlink():
        skipped_lines(stamp.get("skipped", skipped))
        return home / "opt"
    say("team: building the team prefix env/_prefix (only when its recipe changes)", err=True)
    home.mkdir(parents=True, exist_ok=True)
    new = home / "opt.new"
    run.remove_tree(new)
    new.mkdir(mode=0o755)
    log: list[str] = []
    try:
        failed = build_lines(ini, lines, new, skipped, log)
    finally:
        put(home / "build.log", "".join(log))
    if failed:
        run.remove_tree(new)
        lead_log("-", "failed", "team prefix")
        die(f"the team prefix was not built: {visible(failed)!r} failed; the prefix there was is kept, the output "
            f"is in {home / 'build.log'}:\n" + "\n".join(visible(line) for line in log[-1][-1500:].splitlines()))
    run.remove_tree(home / "opt.old")
    if (home / "opt").exists() or (home / "opt").is_symlink():
        (home / "opt").rename(home / "opt.old")
    new.rename(home / "opt")
    run.remove_tree(home / "opt.old")
    put(home / "stamp.json", json.dumps({"recipe": digest, "skipped": skipped}, indent=2) + "\n")
    lead_log("-", "done", "team prefix built")
    skipped_lines(skipped)
    return home / "opt"


def skipped_lines(skipped: list[str]) -> None:
    for line in skipped:
        say(f"team: skipped {visible(line)!r}: {NEEDS_ROOT}", err=True)


def build_lines(ini, lines: list[str], new: Path, skipped: list[str], log: list[str]) -> str | None:
    """Each line in a build sandbox, behind the proxy when there is one; the first line that failed, not for lack
    of root (it joins skipped), or None."""
    if not lines:
        return None
    stage = prefix_dir() / "build"
    run.remove_tree(stage)
    for sub in ("ctl", "egress", "etc", "home"):
        (stage / sub).mkdir(mode=0o700, parents=True)
    put(stage / "etc" / "passwd", f"wouf:x:{os.getuid()}:{os.getgid()}:wouf:{BUILD_HOME}:/bin/sh\n")
    put(stage / "etc" / "group", f"wouf:x:{os.getgid()}:\n")
    spec = {"stage": str(stage), "bwrap_egress": build_proxy(ini, lines, stage)}
    if spec["bwrap_egress"]:
        proxy_up(spec)
    try:
        for line in lines:
            code, said = build_line(stage, new, line, bool(spec["bwrap_egress"]))
            log.append(f"$ {line}\n{said}\n[exit {code}]\n")
            if code and ROOT_SAID.search(said):
                skipped.append(line)
            elif code:
                return line
    finally:
        proxy_down(spec)  # its log masked by the sinks, which bin/team gave every stored value
        run.remove_tree(stage / "home")
    return None


def build_proxy(ini, lines: list[str], stage: Path) -> dict | None:
    """The proxy of a build: [egress] proxy (empty: the pack's own) into ctl/, the list [egress] allow plus the
    install hosts; None where that file is refused (the lines then have no network at all)."""
    program = egress_proxy_text(egress_proxy_name(ini))
    if program is None:
        say(f"team: {egress_proxy_said(ini)} is not a regular file in this project: the prefix build has no "
            f"network; {PROXY_FIX}", err=True)
        return None
    put(stage / "ctl" / PROGRAM, program)
    allow = engine.egress_base(ini)
    allow += [host for host in install_hosts(lines) if host not in allow]
    say(f"team: the prefix build reaches: {' '.join(allow) or 'nothing but the proxy'}", err=True)
    return {"allow": allow, **usage.egress_via(ini)}


def build_line(stage: Path, new: Path, line: str, egress: bool) -> tuple[int, str]:
    """(exit code, output) of one line in the build sandbox: the new prefix writable at /opt/wouf, HOME writable,
    the host's programs read-only, no network but the relay to the proxy, an empty environment but PATH, HOME,
    NPM_CONFIG_PREFIX and the proxy's variables. Its own PID namespace: nothing it starts outlives it."""
    binds = {"passwd": stage / "etc" / "passwd", "group": stage / "etc" / "group", "ctl": stage / "ctl"}
    argv = box_argv({name: str(path) for name, path in binds.items()}, "none")
    proxy = [arg for name, value in BOT_PROXY.items() for arg in ("--setenv", name, value)] if egress else []
    argv = [shutil.which("bwrap") or "bwrap", *argv[1:-1], "--bind", str(new), "/opt/wouf", "--bind",
            str(stage / "home"), BUILD_HOME, "--chdir", BUILD_HOME, "--setenv", "PATH", INSIDE_PATH, "--setenv", "HOME",
            BUILD_HOME, "--setenv", "NPM_CONFIG_PREFIX", "/opt/wouf", *proxy, "--", "sh", "-c",
            (RELAY if egress else "") + line]
    try:
        done = subprocess.run(argv, env={}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=LINE_LIMIT)
    except subprocess.TimeoutExpired as late:
        return 124, (late.stdout or b"").decode("utf-8", "replace") + f"\n(stopped after {LINE_LIMIT} s)"
    return done.returncode, done.stdout.decode("utf-8", "replace")


# ---------------------------------------------------------------- the gate (teamlib.gate.BOX)

GATE_LIMITS = ["4g", "2"]
GATE_LIMITED = [False]  # whether the last gate_run had a CPU and memory limit (gate.json's limits)


def gate_check(ini) -> str | None:
    """Before a gate runs: a network other than none stops the helper; a sandbox that cannot start is returned as
    the reason (teamlib.gate records the gate red and runs nothing), else None."""
    GATE_LIMITS[:] = [get(ini, "environment", "memory", "4g"), get(ini, "environment", "cpus", "2")]
    network = get(ini, "flow", "gate_network", "none") or "none"
    if network != "none":
        die(f"gate_network = {visible(network)} is refused in bwrap mode; use none")
    return None if bwrap_usable() else UNUSABLE


def gate_run(stage, cache, ref, head, command, start, script, limit, log) -> int:
    """A disposable checkout and home, with only the copied cache writable on the host."""
    hooks = stage / "hooks"
    hooks.mkdir()
    hooks.chmod(0o555)
    argv = box_argv({"bundle": str(stage / "repo.bundle")}, "none")
    env = {"PATH": INSIDE_PATH, "HOME": "/bot/home", "BUNDLE": "/repo.bundle", "GATE": command,
           "WOUF_BASE": start, "WOUF_HEAD": head, "WOUF_CACHE": "/bot/cache",
           "GIT_CONFIG_GLOBAL": "/bot/home/.gitconfig", "GIT_CONFIG_NOSYSTEM": "1", "LANG": "C.UTF-8"}
    setup = 'mkdir -p /bot/home /bot/work && : > "$GIT_CONFIG_GLOBAL" && cd /bot/work && ' + script
    argv = [shutil.which("bwrap") or "bwrap", *argv[1:-1], "--tmpfs", "/bot", "--ro-bind", str(hooks),
            "/bot/hooks", "--bind", str(cache), "/bot/cache",
            *(arg for key, value in env.items() for arg in ("--setenv", key, value)),
            "--", "timeout", "-k", "1", str(limit), "sh", "-c", setup]
    limited = limit_argv(argv, *GATE_LIMITS)
    GATE_LIMITED[0] = limited is not argv
    return gate.run_masked(limited, log, limit + 10, env=scope_environment() if limited is not argv else {})


getattr(gate, "BOX", [])[:] = [sys.modules[__name__]]


# team run reaches this module only through this hook (teamlib.run.sandbox); a run.py without it (main's, which
# tests/test_run_prepare swaps in) is left as it is.
getattr(run, "BOX", [])[:] = [sys.modules[__name__]]
# team bot the same way, through engine.BOX.
getattr(engine, "BOX", [])[:] = [sys.modules[__name__]]

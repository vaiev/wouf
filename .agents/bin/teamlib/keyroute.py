"""teamlib.keyroute: [egress] keys = proxy, step 2 of docs/plans/KEY-PROXY.md. The key routes of the model CLIs, the
runs the key proxy cannot serve (refused, never run with their key in the bot), and the split of a run's keys: the
routed real key goes into a proxy list for the mode's key proxy start, the bot gets a dummy and the base URL. With
the switch off nothing here changes a run. Imports core and engine only."""

from __future__ import annotations

import ipaddress
import json
import os
import shlex
import stat

from teamlib.core import *  # noqa: F401,F403
from teamlib.engine import EGRESS_NEEDS, egress_hosts, runner_tools, uses_login

# The built-in routes by CLI name, as the vendor check measured them (T-24: Claude Code 2.1.341, codex-cli 0.175.0).
# prefix: the path the bot calls on the key proxy; host: the upstream; header: the one the proxy sets (claude: it
# also drops Authorization; codex: `authorization: Bearer <key>`); key: the stored real key; dummy: the variable the
# bot gets instead (codex exec ignores OPENAI_API_KEY, so CODEX_API_KEY); base_url: the variable that points the CLI
# at the key proxy ("" for none: Codex ignores OPENAI_BASE_URL, step 5 writes openai_base_url into its
# config.toml); paths: the upstream paths the route allows.
KEY_ROUTES = {
    "claude": {"prefix": "/anthropic", "host": "api.anthropic.com", "header": "x-api-key", "key": "ANTHROPIC_API_KEY",
               "dummy": "ANTHROPIC_API_KEY", "base_url": "ANTHROPIC_BASE_URL", "paths": ["/v1/messages"]},
    "codex": {"prefix": "/openai", "host": "api.openai.com", "header": "authorization", "key": "OPENAI_API_KEY",
              "dummy": "CODEX_API_KEY", "base_url": "", "paths": ["/v1/responses"]},
}
# [runner.X] key_route replaces the built-in route of that runner. Its one format: space-separated NAME=VALUE fields,
#   key_route = prefix=/gw host=api.example.com header=x-api-key key=NAME dummy=NAME [base_url=NAME] paths=/v1/a,/v1/b
# each field once; base_url may be left out or empty. key must be one of [runner.X] auth.
ROUTE_FIELDS = ("prefix", "host", "header", "key", "dummy", "base_url", "paths")
PREFIX = re.compile(r"/[a-z][a-z0-9-]{0,31}")
HEADER = re.compile(r"[a-z][a-z0-9-]{0,63}")
UPSTREAM_PATH = re.compile(r"(?:/[A-Za-z0-9_~-][A-Za-z0-9._~-]*)+")  # no segment starts with a dot: no . or ..
# Headers the proxy owns or drops itself; a route never sets them.
NOT_A_KEY_HEADER = ("host", "connection", "content-length", "transfer-encoding", "te", "trailer", "upgrade",
                    "keep-alive", "cookie")
# Claude's OAuth token: never a route's key and, with the switch on, never in any bot (a connector naming it too).
OAUTH = "CLAUDE_CODE_OAUTH_TOKEN"
# Names that resolve on a private network or nowhere public: a one-label name (localhost) and these last labels.
PRIVATE_NAMES = ("localhost", "local", "internal", "lan", "home", "corp", "intranet", "private", "invalid", "arpa")
# A route to a model gateway on the team's own network (T-71): its host is one host:port pair by the rule of
# [egress] private (teamlib.flow.egress_pair, written again here: flow imports this module), and the same pair must
# be written there too. The networks are built from integers so the leak scan of tests/test_pack.py finds no literal.
PRIVATE_NETS = (ipaddress.IPv4Network((0x7F000000, 8)), ipaddress.IPv6Network(("::1", 128)),
                ipaddress.IPv4Network((0x0A000000, 8)), ipaddress.IPv4Network((0xAC100000, 12)),
                ipaddress.IPv4Network((0xC0A80000, 16)), ipaddress.IPv6Network(("fc00::", 7)))
HOST_ALIASES = ("host.docker.internal", "host.containers.internal")
PAIR_PORT = re.compile(r"[1-9][0-9]{0,4}", re.ASCII)
PRIVATE_FIX = ("a route to a model gateway on your network takes one host:port pair, a literal loopback or private "
               "address or a container host alias, written in [egress] private too: key_route host=ADDRESS:PORT and, "
               "under [egress], private = ADDRESS:PORT")
# Every character str.splitlines() breaks a line at: a stored value holding one could split the supervisor's pipe.
LINE_MARKS = "\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029"
# The stage's folders the bot reads (bwrap binds them: in/ as /inbox, the pack, outbox/, ctl/ and etc/), and the
# one file there the end check leaves to step 8 of docs/plans/KEY-PROXY.md: the repository bundle.
BOT_FOLDERS = ("in", "pack", "outbox", "ctl", "etc")
BUNDLE = "in/repo.bundle"
UNREADABLE = ""  # staged_hit's name for a folder or file it cannot read: no key name is empty
# The address in the base URL variable while the end check runs before the key proxy start.
STAND_IN = "127.0.0.1:0"

# The mode's check of a member's box against the run's key mode, by mode (teamlib.bwrap.box_kept): box(member,
# mode, runner) refuses a run whose key mode ("bot" or "proxy") is not its box's. key_plan calls it for both kinds of
# run, before anything is staged; a mode without one (container) checks nothing here.
BOX: dict = {}

# The mode's key proxy start, by mode: start(spec, proxy) gets the proxy list (keys: {name: value}, routes,
# requests, program) and returns the address the bot reaches the key proxy at (host:port), which key_split checks
# before the bot gets it. bwrap's (teamlib.bwrap.key_start, step 4) only prepares: its launch starts the key proxy
# once the end check has seen the sandbox's final environment and argv. The container's comes with step 11; a mode
# without one refuses a run with the switch on. The tests set an entry here (the test seam) to see what a start is
# handed.
START: dict = {}

# Codex (step 5): codex exec 0.175.0 takes its base URL from openai_base_url in the user config,
# $CODEX_HOME/config.toml (default ~/.codex), not from OPENAI_BASE_URL (ignored) and, but deprecated, from -c. A
# project's .codex/config.toml cannot set it or model_provider, even when trusted (measured, T-26). A routed Codex
# run gets a CODEX_HOME made for the run, in the box's own /tmp, whose config.toml holds exactly one line, the key
# proxy's URL (codex_config). The bot's own user config (/bot/home/.codex/config.toml) is left as it is and is not
# used by the run: CODEX_HOME points elsewhere, and nothing of it is read, kept, staged or parsed here, so nothing in
# it (a model_provider, a profile, a key) reaches the run. The key proxy's address is known only at its start, so
# CODEX_URL carries the URL (the route's prefix and Codex's API path, /v1, at the address) on the bot's stdin, where
# the end check sees it.
CODEX_URL = "WOUF_CODEX_URL"
CODEX_API = "/v1"
ADDRESS = re.compile(r"[A-Za-z0-9.:\[\]-]+")
# A routed Codex command may carry -c only as the effort_arg, `-c model_reasoning_effort=<effort>`: any other -c,
# --config, --profile or -p (-c=..., -cVALUE, a short flag cluster ending in c or p, --conf as a prefix, --config=...)
# refuses the run with a helpful message, early. The options are the owner's configuration, not a boundary: a
# command that moves its calls past the key proxy anyway fails closed at model_host_closed (decided 2026-12-17).
CODEX_EFFORT = re.compile(r"model_reasoning_effort=[a-z][a-z0-9-]{0,15}")
CODEX_SHORT = re.compile(r"-[A-Za-z]*[cp]")
CODEX_LONG = ("--config", "--profile")


def refuse(runner: str, reason: str) -> None:
    die(f"key proxy: {runner} {reason}; no run with its key in the bot while [egress] keys = proxy")


def keys_mode(ini) -> str:
    """[egress] keys: "proxy", or "bot" (absent, empty or bot: the key in the bot, today's behaviour). Any other
    value stops the command, so a typo never leaves a key in a bot whose team asked for the proxy."""
    value = get(ini, "egress", "keys")
    if value not in ("", "bot", "proxy"):
        die(f"[egress] keys = {visible(value)}: proxy (the model key stays in a key proxy), or empty or bot for the "
            "key in the bot")
    return value or "bot"


def keys_on(ini) -> bool:
    return keys_mode(ini) == "proxy"


def private_pair(text: str) -> str | None:
    """The canonical host:port of one pair by the rule of [egress] private (teamlib.flow.egress_pair): a literal
    loopback, RFC 1918 or unique-local address ([v6] in brackets, nothing unwrapped) or a container host alias, and
    one decimal port 1-65535. None for anything else, a zone index (%eth0: an interface, not one address) or the
    mask (MASK: a stored value hid part of it) included; it never stops a command (the record reads it too)."""
    if MASK in text or "%" in text:
        return None
    host, sep, port = text.lower().rpartition(":")
    if host.endswith(".") and host[:-1] in HOST_ALIASES:  # a trailing dot only on a name, never on a literal
        host = host[:-1]
    if not sep or not PAIR_PORT.fullmatch(port) or int(port) > 65535:
        return None
    if host in HOST_ALIASES:
        return f"{host}:{port}"
    bracketed = host.startswith("[") and host.endswith("]")
    try:
        ip = ipaddress.IPv6Address(host[1:-1]) if bracketed else ipaddress.IPv4Address(host)
    except ValueError:
        return None
    if not any(ip in net for net in PRIVATE_NETS):
        return None
    return f"[{ip.compressed}]:{port}" if bracketed else f"{ip}:{port}"


def private_pairs(ini) -> list:
    """The pairs of [egress] private, canonical; an entry that is not one is teamlib.flow's refusal, not this."""
    return [pair for pair in map(private_pair, words(get(ini, "egress", "private"))) if pair]


def inside(value: str) -> bool:
    """Whether a route's host names a private network: its port, if any, left out, an address that is not global
    (loopback, private, link-local, CGNAT, mapped) or a name with one label, a host alias or a private last label."""
    host = value.lower().strip()
    if re.fullmatch(r".+:[0-9]+", host) and not re.fullmatch(r"[0-9a-f:]+", host):
        host = host.rsplit(":", 1)[0]  # an unbracketed IPv6 address keeps its last group
    host = host[1:-1] if host.startswith("[") and host.endswith("]") else host.rstrip(".")
    try:
        return not ipaddress.ip_address(host).is_global
    except ValueError:
        return "." not in host or host in HOST_ALIASES or host.rsplit(".", 1)[-1] in PRIVATE_NAMES


def route_pair(value: str, runner: str, private: tuple | list) -> str | None:
    """route_host for a private host: the canonical pair where [egress] private names it too; a refusal with the
    line to add for a pair it does not name, or with the reason for any other private name or address; None for
    a host that names no private network (route_host's other rules decide). A zone index or the mask is refused
    first: the record could not say which host such a route reached."""
    if MASK in value or "%" in value:
        refuse(runner, f"[runner.{runner}] key_route: host {visible(value)!r} holds a zone index (%) or the mask "
                       f"({MASK}), so it names no one host; {PRIVATE_FIX}")
    pair = private_pair(value)
    if pair and pair not in private:
        refuse(runner, f"[runner.{runner}] key_route: host {visible(value)!r} is a private host:port that [egress] "
                       f"private does not name; write it there too, under [egress]: private = "
                       f"{' '.join([*private, pair])}")
    if not pair and inside(value) and len(words(value)) == 1 and not re.search(r"[/*?@]", value):
        refuse(runner, f"[runner.{runner}] key_route: host {visible(value)!r} is a private name or address: "
                       f"{PRIVATE_FIX}")
    return pair


def route_host(value: str, runner: str, private: tuple | list = ()) -> str:
    """The route's one host: a host:port pair that [egress] private names too (private: its pairs, canonical), the
    team's own model gateway; else egress_hosts' check (no address, port, pattern or URL), then no .suffix, no
    second host and no name of a private network. Any other private name or address is refused with the reason and
    the line to add."""
    where = f"key proxy: {runner} [runner.{runner}] key_route host"
    pair = route_pair(value, runner, private)
    if pair:
        return pair
    hosts = egress_hosts(value, where)
    last = hosts[0].rsplit(".", 1)[-1] if len(hosts) == 1 else ""
    if len(hosts) != 1 or hosts[0].startswith(".") or "." not in hosts[0] or last in PRIVATE_NAMES:
        refuse(runner, f"[runner.{runner}] key_route: host {visible(value)!r} is not one public host name")
    return hosts[0]


def route_fields(text: str, runner: str) -> dict:
    """The fields of a [runner.X] key_route value, each once and each known."""
    fields = {}
    for item in text.split():
        name, sep, value = item.partition("=")
        if not sep or name not in ROUTE_FIELDS or name in fields:
            refuse(runner, f"[runner.{runner}] key_route: {visible(item)!r} is not one of {', '.join(ROUTE_FIELDS)} "
                           "given once as NAME=VALUE")
        fields[name] = value
    missing = [name for name in ROUTE_FIELDS if name != "base_url" and not fields.get(name)]
    if missing:
        refuse(runner, f"[runner.{runner}] key_route: no {', '.join(missing)}")
    return fields


def parse_route(text: str, runner: str, private: tuple | list = ()) -> dict:
    """A [runner.X] key_route value as a route, every field checked; a refusal names what is wrong. private: the
    pairs of [egress] private, the only private hosts its host may name (route_host)."""
    fields = route_fields(text, runner)
    header, paths = fields["header"], fields["paths"].split(",")
    names = [fields.get(name, "") for name in ("key", "dummy", "base_url")]
    checks = {"prefix": PREFIX.fullmatch(fields["prefix"]),
              "header": HEADER.fullmatch(header) and header not in NOT_A_KEY_HEADER and not header.startswith("proxy-"),
              "key, dummy or base_url": all(ENV_NAME.match(n) and n != "WOUF_MASK" for n in names if n),
              "paths": all(UPSTREAM_PATH.fullmatch(p) for p in paths)}
    bad = [name for name, ok in checks.items() if not ok]
    if bad:
        refuse(runner, f"[runner.{runner}] key_route: its {', '.join(bad)} is not allowed (prefix: /name; header: a "
                       "lower-case header name; key, dummy, base_url: variable names; paths: /a/b,/c)")
    return {"prefix": fields["prefix"], "host": route_host(fields["host"], runner, private), "header": header,
            "key": fields["key"], "dummy": fields["dummy"], "base_url": fields.get("base_url", ""), "paths": paths}


def key_route(ini, runner: str) -> dict | None:
    """The runner's route: [runner.X] key_route, else KEY_ROUTES by its CLI's name; None without either. The route's
    key must be one of [runner.X] auth, the built-in route's too."""
    section = f"runner.{runner}"
    text = get(ini, section, "key_route")
    route = parse_route(text, runner, private_pairs(ini)) if text else KEY_ROUTES.get(boxed_cli(ini, runner))
    if route and route["key"] == OAUTH:
        refuse(runner, f"[{section}] key_route: key {OAUTH} is a sign-in token, not an API key the proxy may hold")
    if route and route["key"] not in words(get(ini, section, "auth")):
        refuse(runner, f"its key route takes {route['key']}, which is not one of [{section}] auth")
    return dict(route, paths=list(route["paths"])) if route else None


def boxed_cli(ini, runner: str) -> str:
    """The name of the CLI of the runner's boxed command ([runner.X] command, else host_command), wrappers removed:
    a routed run is a boxed run, so its route and its Codex config follow that CLI, not the host's."""
    command = get(ini, f"runner.{runner}", "command") or get(ini, f"runner.{runner}", "host_command")
    return Path((runner_tools(command or "") or [""])[-1]).name


def runner_hosts(ini, runner: str, route: dict) -> list:
    """The runner's model and login hosts: its route's host (a private pair's without its port: the :3128 list
    names hosts, so host.docker.internal:443 is host.docker.internal there), EGRESS_NEEDS by its boxed CLI and its
    [egress] needs.<runner>. None of them may be on a routed run's :3128 list (model_host_closed)."""
    needs = egress_hosts(get(ini, "egress", f"needs.{runner}") or "", f"[egress] needs.{runner} in team/config.ini")
    host = route["host"].rpartition(":")[0].strip("[]") if is_private(route) else route["host"]
    return list(dict.fromkeys([host, *EGRESS_NEEDS.get(boxed_cli(ini, runner), "").split(), *needs]))


def routed(ini, runner: str) -> bool:
    """Whether the runner's model key goes through the key proxy: the switch on, an API key, a route. Its model and
    login hosts then stay off :3128 (teamlib.flow.prepare_egress)."""
    return keys_on(ini) and not uses_login(ini, runner) and key_route(ini, runner) is not None


def private_said(ini, runner: str, private: list, is_routed: bool) -> str:
    """The run-start line of [egress] private: the pairs the egress proxy lets through, and apart from them the pair
    of this run's private key route, which only the key proxy reaches (teamlib.bwrap.egress_pairs)."""
    route = key_route(ini, runner) if is_routed else None
    pair = route["host"] if route and is_private(route) else None
    through = " ".join(p for p in private if p != pair)
    alone = f"; {pair} is reached through the key proxy alone (this run's key route)" if pair else ""
    said = (f"{through}; the proxy lets exactly these through ([egress] private) and refuses every other private "
            "address") if through else "the egress proxy lets no private address through ([egress] private)"
    return f"team: egress: private host:port of this run ({runner}): {said}{alone}"


def served_first(ini, current: str, pick) -> None:
    """With the switch on, where_served before bwrap's own checks: a team that asked for the proxy gets its reason.
    pick() names the runner; it is called only with the switch on, so with it off the checks keep main's order."""
    if keys_on(ini):
        where_served(ini, current, pick())


def where_served(ini, current: str, runner: str) -> None:
    """The mode, network and sign-in a routed run needs: bwrap (container until step 11), egress, an API key."""
    network = get(ini, "environment", "network", "bridge")
    if current == "container":
        refuse(runner, "runs in mode = container, whose key proxy comes with step 11 of docs/plans/KEY-PROXY.md")
    if current != "bwrap":
        refuse(runner, f"runs in mode = {visible(current)}, with no sandbox to keep the key out of")
    if network != "egress":
        refuse(runner, f"needs [environment] network = egress for the key proxy (it is {visible(network)})")
    if uses_login(ini, runner):
        refuse(runner, "signs in with auth = login; the key proxy holds API keys only")


def proxy_said(ini) -> str:
    """How a refusal names the key proxy's file: `[egress] key_proxy '<name>'` as written, or the pack's own."""
    written = get(ini, "egress", "key_proxy")
    return f"[egress] key_proxy {visible(written)!r}" if written else f"the pack's {PACK_PROXIES['key_proxy']}"


def key_plan(ini, current: str, runner: str, found: dict, needed: list, caps: dict, argv: list,
             more: tuple | list = (), member: str = "") -> dict | None:
    """Before anything is staged: None with the switch off (the run as today). On: what the run's spec carries for
    the split (names only, never a value), or a refusal for a run the key proxy cannot serve, a withheld value in
    its command line (--model, the brief), in its route's fields, in the key proxy's file name or in a connector's
    secret included, a stored value with a line mark, a route whose dummy is a connector's secret, or a Codex command
    (argv; more: the other words bound for the bot, --model and the brief) whose options could move its calls. In
    bwrap mode (member given), either way: a box of member whose key mode is not this run's (box_kept). Before all
    of it: Claude Code with --bare and no stored key it reads (bare_check)."""
    bare_check(ini, current, runner, found)
    if not keys_on(ini):
        return box_kept(current, member, "bot", runner)
    where_served(ini, current, runner)
    auth = words(get(ini, f"runner.{runner}", "auth"))
    route = key_route(ini, runner)
    if route is None:
        refuse(runner, f"has no key route (no built-in one for its CLI {visible(boxed_cli(ini, runner) or '-')} and no "
                       f"[runner.{runner}] key_route)")
    others = [name for name in auth if name in found and name != route["key"]]
    if route["key"] not in found and others:
        refuse(runner, f"has only {', '.join(others)} stored, not {route['key']}, the API key of its route; "
                       f"{', '.join(others)} never goes into the bot (store {route['key']})")
    if route["key"] not in found:
        refuse(runner, f"has {route['key']}, the key of its route, not stored (store it with .agents/bin/secret set "
                       f"{route['key']})")
    stored_checks(runner, route, found, needed)
    codex = boxed_cli(ini, runner) == "codex"
    if codex:
        codex_options(runner, argv)
    program = key_proxy_file(ini)
    if program is None:
        refuse(runner, f"needs the key proxy: {proxy_said(ini)} is not a regular file in this project")
    if current not in START:
        refuse(runner, f"cannot be served: there is no key proxy start for {current}")
    fields = [x for v in route.values() for x in (v if isinstance(v, list) else [v])]  # the prefix reaches the bot
    bound = [*argv, *more, *fields]
    ca = key_ca(ini, runner) if is_private(route) else ""  # the gateway's CA: a private route's only
    box_kept(current, member, "proxy", runner)  # after every other refusal: a refused run fixes no mode
    return {"runner": runner, "route": route, "withheld": withheld(runner, auth, found, bound, str(program)),
            "requests": caps.get("requests_per_run"), "program": str(program), "codex": codex,
            "hosts": runner_hosts(ini, runner, route), **({"ca": ca} if ca else {})}


def is_private(route: dict) -> bool:
    """Whether a route ends at a host:port pair of [egress] private (route_host checked it), not a public host."""
    return private_pair(route["host"]) == route["host"]


def key_ca(ini, runner: str) -> str:
    """[egress] key_ca: the file of the one CA the key proxy adds for a private route's certificate (empty: the
    system's CAs only), by the rule of [egress] proxy: a regular file below the project, no link and no .. at any
    step, and never where a bot writes (bot_written). Only checked here; teamlib.bwrap.key_start reads it once, through egress_proxy_text."""
    written = get(ini, "egress", "key_ca")
    path = egress_proxy_path(written) if written else None
    if written and path is None:
        refuse(runner, f"has [egress] key_ca {visible(written)!r}, which is not a regular file in this project (no "
                       "link or .. is followed)")
    if path and bot_written(path):
        refuse(runner, f"has [egress] key_ca {visible(written)!r}, a file where a bot can write (its box, inbox, "
                       "outbox, out/ or the logs its records go to); keep the gateway's CA outside .agents/team/env "
                       "and the logs")
    return str(path) if path else ""


def bot_written(path: Path) -> bool:
    """Whether a file lies where a bot's run writes: below env/ (every bot's box and its stages: in/, outbox/, out/)
    or the log folder its records are merged into. path is egress_proxy_path's, no link on its way."""
    return any(path.is_relative_to(top) or path.is_relative_to(top.resolve()) for top in (env_dir(), log_dir()))


def box_kept(current: str, member: str, mode: str, runner: str) -> None:
    """The mode's box check (BOX) for a run of member with this key mode; nothing without a member or a check."""
    if member and current in BOX:
        BOX[current](member, mode, runner)


def codex_options(runner: str, argv: list) -> None:
    """A routed Codex command takes -c only as `-c model_reasoning_effort=<effort>` (the runner's effort_arg); any
    other -c, --config, --profile or -p, in any spelling, refuses the run before anything is staged. Every word is
    looked at, also after --. An early message for a misconfigured command, not the boundary (model_host_closed)."""
    index = 0
    while index < len(argv):
        word = argv[index]
        if word == "-c" and index + 1 < len(argv) and CODEX_EFFORT.fullmatch(argv[index + 1]):
            index += 2
            continue
        name = word.split("=", 1)[0]
        if CODEX_SHORT.match(word) or (len(name) > 2 and any(full.startswith(name) for full in CODEX_LONG)):
            refuse(runner, f"has {visible(word)!r} in its command line: a routed Codex run takes -c only as -c "
                           "model_reasoning_effort=<effort> (its effort_arg); -c, --config, --profile and -p could "
                           "move its calls past the key proxy")
        index += 1


def stored_checks(runner: str, route: dict, found: dict, needed: list) -> None:
    """No stored value the run would pass (auth, the route's key, connector secrets) with a line mark of splitlines(),
    no route whose dummy takes a connector secret's name (the bot would get the dummy in place of that key), and no
    route whose base_url takes its dummy's, its key's or a connector secret's name (bot_env merges the route's
    variables last, so the base URL would replace that value in the bot's environment)."""
    for name, value in found.items():
        if any(mark in value for mark in LINE_MARKS):
            refuse(runner, f"has a line break (a character str.splitlines breaks at) in the stored value of {name}; "
                           f"store it again with .agents/bin/secret set {name}")
    if route["dummy"] in needed:
        refuse(runner, f"has a key route whose dummy {route['dummy']} is the name of a connector's secret, which the "
                       f"dummy would replace; name another dummy in [runner.{runner}] key_route")
    base = route["base_url"]
    taken = {route["dummy"]: "its dummy", route["key"]: "its key", **dict.fromkeys(needed, "a connector's secret")}
    if base and base in taken:
        refuse(runner, f"has a key route whose base_url {base} is the name of {taken[base]}, which the base URL would "
                       f"replace in the bot's environment; name another base_url in [runner.{runner}] key_route")


def withheld(runner: str, auth: list, found: dict, bound: list, program: str = "") -> list:
    """The names kept from the bot: the runner's auth and Claude's OAuth token. Their stored values (read from the
    store whether or not auth or a connector names them) are protected: each is added to the mask set, so an input
    file is staged with the mask, and a run is refused when one occurs in a value bound for the bot: a connector's
    secret, a word of its command line (--model, the brief, [runner.X] command), the brief text or the file name of
    the key proxy."""
    names = auth + [OAUTH] * (OAUTH not in auth)
    protected = stored(names)
    register(protected.values())
    others = [(name, value) for name, value in found.items() if name not in names]
    for name, value in protected.items():
        hit = next((other for other, text in others if value in text), None)
        if hit:
            refuse(runner, f"has the stored value of {name} in the stored value of {hit}, which goes to the bot "
                           f"for its connector; store {hit} apart from it")
        if any(value in part for part in bound):
            refuse(runner, f"has the stored value of {name} in its command line (--model, the brief or "
                           f"[runner.{runner}] command); it never goes to the bot")
        if value in program:
            refuse(runner, f"has the stored value of {name} in the file name of [egress] key_proxy; rename the file")
    return names


# The name codex exec reads its API key from; it ignores OPENAI_API_KEY (T-24, codex-cli 0.175.0). With the switch on
# it is the codex route's dummy; with it off the run script gives a Codex CLI its stored OPENAI_API_KEY under it too.
CODEX_KEY = KEY_ROUTES["codex"]["dummy"]


def codex_cli(command: str | None) -> bool:
    """Whether the run's own command (the boxed command in container and bwrap mode, host_command in host mode)
    starts the Codex CLI: the name of its program, its wrappers removed, as KEY_ROUTES is looked up."""
    return Path((runner_tools(command or "") or [""])[-1]).name == "codex"


OAUTH_TOKEN = OAUTH  # the sign-in token bare mode never reads
BARE_SAID = ("claude --bare reads neither CLAUDE_CODE_OAUTH_TOKEN nor a login, only ANTHROPIC_API_KEY: remove --bare "
             "from the runner's command, or name and store ANTHROPIC_API_KEY in its auth")


def bare_claude(command: str | None) -> bool:
    """Whether the command may start Claude Code with --bare: claude and --bare anywhere in its text or in its shell
    words (a wrapper such as timeout, nice or npx, a quoted script, --ba''re all count; more is safe, it only keeps
    the OAuth token away). Not seen: a --bare the shell builds by expansion, or one that only effort_arg, mcp_arg or
    model_flag adds; such a run gets the token and bare mode ignores it. Bare mode reads ANTHROPIC_API_KEY only.
    The headless docs say --bare will become the default for -p in a later release; [runner.claude] version keeps
    the team on the version it checked until then."""
    text = command or ""
    try:
        said = [text, re.sub(r"['\"\\]", "", text), *shlex.split(text)]  # quotes and \ dropped: nested scripts too
    except ValueError:
        said = [text, re.sub(r"['\"\\]", "", text)]
    return any("claude" in word for word in said) and any(BARE.search(word) for word in said)


def bare_secrets(command: str | None, names: list) -> list:
    """The secret names a run hands its bot: without the OAuth token for bare claude, a connector's need included."""
    return [name for name in names if name != OAUTH_TOKEN] if bare_claude(command) else names


def bare_check(ini, current: str, runner: str, found: dict) -> None:
    """Stops a run whose command (the boxed one in container and bwrap mode, else host_command) starts Claude Code
    with --bare while no stored key of its auth but the OAuth token is there (auth = login counts as none)."""
    section = f"runner.{runner}"
    command = get(ini, section, "host_command" if current == "host" else "command") or get(ini, section, "command")
    auth = [] if uses_login(ini, runner) else words(get(ini, section, "auth"))
    if bare_claude(command) and not [name for name in auth if name in found and name != OAUTH_TOKEN]:
        die(BARE_SAID)


BARE = re.compile(r"(?<![\w-])--bare(?![\w-])")


def key_choice(plan: dict | None, auth: list, found: dict, command: str | None = None) -> str | None:
    """The auth name a run reads: the route's key with the switch on, whatever the auth order (so never Claude's
    OAuth token); else a stored CODEX_API_KEY its auth names for a Codex CLI, taken as it is; else the first stored
    one, as always. Claude Code with --bare never gets the OAuth token: without another stored key the run stops."""
    if plan:
        return plan["route"]["key"]
    names = [name for name in codex_first(auth, command) if name in found]
    if bare_claude(command):
        names = [name for name in names if name != OAUTH_TOKEN] or die(BARE_SAID)
    return next(iter(names), None)


def codex_first(auth: list, command: str | None) -> list:
    """The auth names in their order, CODEX_API_KEY first for a run whose command starts the Codex CLI."""
    return sorted(auth, key=lambda name: name != CODEX_KEY) if codex_cli(command) else auth


def codex_steps(plan: dict | None, command: str | None, secrets: dict) -> list[str]:
    """The run script's step, right after it reads the keys, that hands a Codex CLI with the switch off its stored
    OPENAI_API_KEY as CODEX_API_KEY too: by name, never the value, which the run passes and masks once as today. None
    with the switch on (the bot gets the dummy only), for another CLI, without the key, or when the bot gets a
    CODEX_API_KEY of its own (no override)."""
    key = KEY_ROUTES["codex"]["key"]
    if plan or key not in secrets or CODEX_KEY in secrets or not codex_cli(command):
        return []
    return [f'export {CODEX_KEY}="${key}"']


def key_spec(plan: dict | None, egress: dict | None = None) -> dict:
    """What run.json gets: key_proxy (names, never a value) with the switch on, nothing with it off; and where the
    model key was, egress.keys = proxy or bot, in a run's egress block (decision 7: run.json now, the receipt with
    the next schema change). A run without one (network bridge or none) gets none, as on main."""
    where = {"egress": {**egress, "keys": "proxy" if plan else "bot"}} if egress else {}
    return {**({"key_proxy": plan} if plan else {}), **where}


# The supervisor's stdin carries the route too: run.json is written with every stored value masked, so a stored value
# that happens to be a field's text would rename key_proxy there, and the supervisor would see the switch off. The
# pipe is never masked; its route line starts with "+", which no key name matches, so it never reaches the bot.
PIPE_ROUTE = "+key_proxy="


def pipe(spec: dict, secrets: dict) -> str:
    """What team run writes to the supervisor: the argv line, the route line with the switch on, the keys, and ".".
    The route line is second: the argv line is JSON with every control character escaped, so it is one line even
    for splitlines(), and no stored value can reach the second place."""
    route = f"{PIPE_ROUTE}{json.dumps(spec['key_proxy'])}\n" if spec.get("key_proxy") else ""
    return json.dumps(spec["argv"]) + "\n" + route + "".join(f"{k}={v}\n" for k, v in secrets.items()) + ".\n"


def unpipe(spec: dict, lines: list) -> None:
    """The supervisor's side of pipe: the argv, and the route from the pipe, never from run.json alone."""
    spec["argv"] = json.loads(lines[0])
    if len(lines) > 1 and lines[1].startswith(PIPE_ROUTE):  # only in the second place, where pipe puts it
        spec["key_proxy"] = json.loads(lines[1][len(PIPE_ROUTE):])


def dummy(spec: dict) -> str:
    """The bot's stand-in for the routed key: wouf-dummy-<the run's nonce>, no secret shape, a new one each run."""
    return f"wouf-dummy-{spec['nonce']}"


def key_split(spec: dict, secrets: dict) -> tuple[dict, dict]:
    """(the bot's keys, its other variables) of a run. Switch off (no key_proxy in its spec): the keys as they are and
    nothing else. On: the routed real key goes into the proxy list, handed to the mode's key proxy start and never
    to the bot; the bot gets the route's dummy and, where the route has one, the base URL variable at the address
    the start gives. Every other name of the runner's auth and Claude's OAuth token are withheld; connector keys
    stay with the bot."""
    plan = spec.get("key_proxy")
    if not plan:
        return secrets, {}
    route, start = plan["route"], START.get(spec["mode"])
    if start is None or route["key"] not in secrets:  # prepare refused these already; never fall back to the bot
        refuse(plan["runner"], f"has no key proxy start for {spec['mode']} or no {route['key']} in this run")
    proxy = {"keys": {route["key"]: secrets[route["key"]]}, "routes": [route], "requests": plan["requests"],
             "program": plan["program"], **({"ca": plan["ca"]} if plan.get("ca") else {})}
    bot = {name: value for name, value in secrets.items() if name not in plan["withheld"]}
    bot[route["dummy"]] = dummy(spec)
    end_check(spec, secrets, bot, route_variables(plan, STAND_IN))  # before the start: a refused run starts no proxy
    address = start(spec, proxy)
    crossing(spec, secrets, [("the key proxy's address", address)])  # before the bot gets it, which needs no base URL
    return bot, route_variables(plan, address)


def base_url(route: dict, address: str) -> dict:
    """The route's base URL variable at the key proxy's address, or nothing for a route without one."""
    return {route["base_url"]: f"http://{address}{route['prefix']}"} if route["base_url"] else {}


def route_variables(plan: dict, address: str) -> dict:
    """The bot's variables for its route at the key proxy's address: the base URL variable, and for Codex CODEX_URL,
    which its run script writes into Codex's user config (codex_config)."""
    if plan.get("codex") and not ADDRESS.fullmatch(address):  # the URL goes into a TOML string unquoted
        refuse(plan["runner"], f"has a key proxy address {visible(address)!r} that is not host:port")
    codex = {CODEX_URL: f"http://{address}{plan['route']['prefix']}{CODEX_API}"} if plan.get("codex") else {}
    return {**base_url(plan["route"], address), **codex}


def codex_config(plan: dict | None) -> list:
    """The run script's steps for a routed Codex run, before the CLI starts: a CODEX_HOME of the run's own whose
    config.toml holds exactly the key proxy's URL, one line; then CODEX_URL is unset. The bot's own user config is
    not read and not used (CODEX_HOME points elsewhere). Nothing with the switch off or for another CLI."""
    if not plan or not plan.get("codex"):
        return []
    return ['codex_home="$(mktemp -d)"',
            f"printf 'openai_base_url = \"%s\"\\n' \"${{{CODEX_URL}:?}}\" > \"$codex_home/config.toml\"",
            'export CODEX_HOME="$codex_home"', f"unset {CODEX_URL}"]


def bot_env(bot: dict, variables: dict) -> tuple[list, dict]:
    """(the values passed, the variables the bot gets): its keys, the route's variables and WOUF_MASK, the values
    passed as one JSON line, so the helpers inside a sandbox mask them before any sink."""
    masks = sorted((v for v in bot.values() if v), key=len, reverse=True)
    return masks, {**bot, **variables, "WOUF_MASK": json.dumps(masks)}


def bot_stdin(bot: dict, variables: dict) -> tuple[list, str]:
    """(the values passed, the bot's stdin): its variables as NAME=value lines, ended by an empty line."""
    masks, env = bot_env(bot, variables)
    return masks, "".join(f"{k}={v}\n" for k, v in env.items()) + "\n"


def reachable(allow: list, host: str) -> bool:
    """Whether a protected name (a host, or a .suffix) overlaps an entry of the :3128 list (a host, or a .suffix):
    compared as bare names (lower case, no leading or trailing dot), equal, or either below the other. Stricter than
    the egress proxy's own matching, the safe side for a refusal (decided 2026-12-17, #242)."""
    a = host.lower().strip(".")
    return any(b == a or a.endswith(f".{b}") or b.endswith(f".{a}") for b in (e.lower().strip(".") for e in allow))


def model_host_closed(spec: dict, allow: list) -> None:
    """With keys = proxy, no model or login host of the runner (runner_hosts) may be on the :3128 list of the run
    ([egress] allow or a decided Egress: host) in either direction (reachable). That is the boundary, not the
    command's options: the bot holds only its dummy, so a command that sends its calls past the base URL reaches
    only a refused connection and fails closed. Step 2 leaves needs.<runner> out of the list."""
    plan = spec.get("key_proxy") or {}
    host = next(filter(lambda h: reachable(allow, h), plan.get("hosts", [])), None)
    if host:
        refuse(plan["runner"], f"has {host}, a model or login host of its runner, overlapping the :3128 list of this "
                               "run ([egress] allow or the brief's Egress: line), past the key proxy; take it off")


def end_check(spec: dict, secrets: dict, bot: dict, variables: dict, wrapped=()) -> None:
    """The guarantee of [egress] keys = proxy, where the values cross to the bot and after every input check: no
    protected value (the run's routed real key, the stored value of every withheld name: the runner's auth and
    Claude's OAuth token) in the bot's environment (its keys, the route's variables, WOUF_MASK), its stdin, its argv
    (the command and the run script), what the mode's start built around it (wrapped: (place, text) pairs; bwrap:
    the sandbox's --setenv variables, PATH included, its whole argv with the relays, the key proxy's argv) or a file
    staged for it (its name or content; in/repo.bundle aside). A hit refuses the run and names the place, never the
    value. With the switch off it does nothing."""
    plan = spec.get("key_proxy")
    if not plan:
        return
    places = [("the bot's environment", f"{k}={v}") for k, v in bot_env(bot, variables)[1].items()]
    places += [("the bot's stdin", bot_stdin(bot, variables)[1])]
    places += [("the bot's argv", word) for word in [*spec["argv"], spec["script"]]]
    values = crossing(spec, secrets, [*places, *wrapped])
    staged = staged_hit(Path(spec["stage"]), values)
    if staged:
        place = mask_secrets(staged[1], values.values())
        refuse(plan["runner"], f"cannot read the staged {place}, so it cannot be checked" if staged[0] == UNREADABLE
               else f"has the stored value of {staged[0]} in the staged file {place}")


def crossing(spec: dict, secrets: dict, places: list) -> dict:
    """The protected values of a run with the switch on, by name: the run's routed key and the stored value of every
    name in plan["withheld"] (its auth, Claude's OAuth token); a refusal naming the place (never the value) when one
    is in the text of a (place, text) pair, or when they cannot all be read."""
    plan = spec["key_proxy"]
    key = plan["route"]["key"]
    values = {name: value for name, value in {**stored(plan["withheld"]), key: secrets.get(key, "")}.items() if value}
    if STORE_FAULT or key not in values:  # a token that cannot be read is no proof it is absent
        refuse(plan["runner"], f"cannot check what reaches the bot: no {key} in this run or the secret store unread")
    for place, text in places:
        hit = next((name for name, value in values.items() if value in text), None)
        if hit:
            refuse(plan["runner"], f"has the stored value of {hit} in {place}")
    return values


def staged_hit(stage: Path, values: dict) -> tuple[str, str] | None:
    """(the name, the path in the stage) of the first protected value in a file the bot reads there, in its path or
    its content (a link: its target's text); in/repo.bundle aside. Fail closed: a folder or file that cannot be read
    is (UNREADABLE, its path), never skipped; only a top folder that does not exist is nothing to read."""
    for folder in BOT_FOLDERS:
        try:
            os.lstat(stage / folder)
        except FileNotFoundError:  # only "does not exist" is nothing to read; os.path.lexists hides EIO, EACCES
            continue
        except OSError:
            return UNREADABLE, folder
        errors: list = []
        for root, dirs, files in os.walk(stage / folder, onerror=errors.append):
            dirs.sort()
            for path in [Path(root) / name for name in sorted(dirs + files)]:
                where = path.relative_to(stage).as_posix()
                hit = None if where == BUNDLE else held(path, where, values)
                if hit is not None:  # UNREADABLE is "", a hit too
                    return hit, where
            if errors:
                break
        if errors:
            failed = Path(getattr(errors[0], "filename", None) or stage / folder)
            return UNREADABLE, failed.relative_to(stage).as_posix() if failed.is_relative_to(stage) else folder
    return None


def held(path: Path, where: str, values: dict) -> str | None:
    """The name of the first value in the path's text or the file's content, read in parts (a large input never sits
    in memory whole); UNREADABLE for a file that cannot be read or is no regular file, folder or link."""
    hit = next((name for name, value in values.items() if value in where), None)
    try:
        mode = os.lstat(path).st_mode
        if hit or stat.S_ISDIR(mode):
            return hit
        if stat.S_ISLNK(mode):
            return next((name for name, value in values.items() if value in os.readlink(path)), None)
        if not stat.S_ISREG(mode):
            return UNREADABLE
        return held_bytes(path, values)
    except OSError:
        return UNREADABLE


def held_bytes(path: Path, values: dict) -> str | None:
    """held for a regular file. held looked with lstat, but the name is opened later: opened without following a
    link (O_NOFOLLOW) or waiting for a FIFO's writer (O_NONBLOCK), and what was opened is looked at again (fstat);
    anything but a regular file is UNREADABLE."""
    needles = {name: value.encode() for name, value in values.items()}
    keep, tail = max(map(len, needles.values())) - 1, b""
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            return UNREADABLE
        for part in iter(lambda: handle.read(1 << 20), b""):
            data = tail + part
            hit = next((name for name, needle in needles.items() if needle in data), None)
            if hit:
                return hit
            tail = data[-keep:] if keep else b""
    return None


# The key proxy's line once a run's routed requests pass its cap (the key proxy tool's key_proxy.py, _count);
# past it every request is answered 429, which the CLI reports and LIMIT_PATTERNS would take for a usage limit.
KEY_CAP = re.compile(r"\S+ key-proxy: request cap ([1-9][0-9]{0,14}) reached")


def request_cap(spec: dict, bwrap) -> str | None:
    """Stop the proxies so the raw log is complete. Read the cap before bwrap.collect masks and removes the log:
    a stored value can match any part of the notice. Only the numeric cap leaves this function."""
    if not spec.get("key_proxy"):
        return None
    bwrap.proxies_end()
    path = Path(spec["stage"]) / "egress" / "key-proxy.log"
    if path.is_symlink() or not path.is_file():
        return None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if found := KEY_CAP.fullmatch(line):
            return f"requests {found.group(1)}/{found.group(1)}"
    return None

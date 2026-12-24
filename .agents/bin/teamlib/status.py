"""teamlib.status: the commands doctor, status, runners and context: what is missing, where the team stands, which
runners, and what a new session needs to know."""

from __future__ import annotations

import contextlib
import io
import shlex
import socket
import stat
from datetime import timedelta

from teamlib.core import *  # noqa: F401,F403
from teamlib.engine import (NEEDS_RUNNER, cli_of, connector, egress_clean, engine, image_runners, image_tag, image_tools,
                            login_check, pick_runner, runner_names, runner_tools, running, sh, tier_models, unknown,
                            uses_login, where)
from teamlib.flow import FLOW_RUN, flow_line
from teamlib import keyroute  # BARE_SAID, OAUTH_TOKEN, bare_claude by attribute: a main keyroute.py still loads
from teamlib.keyroute import key_route, keys_on, where_served
from teamlib.run import BOX, RESERVED, STORE, TEAM_SENDERS, reserved, shown
from teamlib.usage import CLI_VERSION_SECONDS, egress_ech, egress_parent, version_cli, version_program

# teamlib.signer plugs its doctor item in here, as teamlib.bwrap plugs into run.BOX: status imports no leaf module.
DOCTOR: list = []


# ---------------------------------------------------------------- doctor, status, runners


def runner_cli(command: str) -> str:
    """The real CLI inside the catalog's runner wrappers."""
    return (runner_tools(command) or [""])[-1]


def bwrap_doctor(ini, runner, runners, check) -> tuple[bool, set]:
    """(whether the sandbox starts, the CLIs missing in it)."""
    bwrap = BOX[0]
    path = shutil.which("bwrap")
    check(bool(path), "bwrap found", "install bubblewrap 0.8.0 or later")
    if path:
        try:
            setuid = bool(os.stat(path).st_mode & stat.S_ISUID)
        except OSError:
            setuid = True
        check(not setuid, "bwrap is not setuid", "install a bwrap without the setuid bit")
        version = bwrap.bwrap_version()
        shown_version = ".".join(str(n) for n in version)
        if version < bwrap.DISABLE_USERNS:
            say(f"warning  bwrap {shown_version}: the sandbox needs 0.8.0 or later for --disable-userns; upgrade bubblewrap")
        else:
            check(True, f"bwrap version {shown_version}")
        try:
            trial = subprocess.run([*bwrap.box_argv({}, "none"), "/bin/sh", "-c", "exit 0"],
                                   stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
            detail = visible((trial.stderr or trial.stdout).strip())
            usable = trial.returncode == 0
        except (OSError, subprocess.SubprocessError) as exc:
            usable, detail = False, visible(str(exc))
        check(usable, "trial sandbox" + (f": {detail}" if not usable and detail else ""),
              "allow unprivileged user namespaces and check AppArmor settings")
    else:
        usable = False
        check(False, "trial sandbox", "install bubblewrap and allow unprivileged user namespaces")
    check(bwrap.scope_usable(), "systemd user scope", "enable a working systemd user manager for resource limits")
    absent = bwrap_cli_doctor(ini, runner, runners, usable, check)
    check(not get(ini, "environment", "docker_host"), "docker_host is unset",
          "remove docker_host: bwrap runs on this computer only")
    check("local" not in runners and runner != "local" and not get(ini, "runner.local", "command"),
          "runner.local is unset",
          "remove runner.local: a local model server is not reachable")
    network = get(ini, "environment", "network", "bridge")
    check(network in ("none", "egress"), f"bwrap network: {visible(network)}",
          "set network = none or egress; other networks are refused")
    proxy_ok, line = proxy_line(ini)
    if network == "egress":
        check(proxy_ok, line, PROXY_FIX)
    elif network == "none":
        check(proxy_ok, line.replace("egress proxy:", "egress proxy for the login:", 1),
              "team bot login in bwrap mode reaches the runner's hosts only through it, and has no network while it "
              f"is refused: {PROXY_FIX}")
    stamp = read_json(bwrap.prefix_dir() / "stamp.json")
    for line in stamp.get("skipped", []):
        check(False, f"prefix skipped {visible(line)!r}", bwrap.NEEDS_ROOT)
    return usable, absent


def parent_doctor(ini, check) -> None:
    """[egress] parent, where it is set: one plain connect to it and nothing sent. An unreadable value stops here."""
    parent = egress_parent(ini)
    if not parent:
        return
    host, _, port = parent.rpartition(":")
    try:
        socket.create_connection((host.strip("[]"), int(port)), timeout=5).close()
        why = ""
    except OSError as error:
        why = f": no connection ({visible(error.strerror or type(error).__name__)})"
    check(not why, f"egress parent: {parent}{why}",
          "start that proxy or correct [egress] parent in team/config.ini; while it is set, a run with network = "
          "egress, a login and a prefix build reach public hosts through it only")


def container_proxy_doctor(ini, check) -> None:
    """Container mode with network = egress: which egress proxy file the runs use, as bwrap mode says it."""
    if get(ini, "environment", "network", "bridge") == "egress":
        check(*proxy_line(ini), PROXY_FIX)


NPM_FIX = ("install Node.js with npm for the whole computer (Debian and Ubuntu: sudo apt install npm; one in your home, "
           "as nvm installs it, is not seen in a sandbox), then .agents/bin/team image")


def missing_cli(ini, name: str, usable: bool, probe) -> tuple[str, str]:
    """(what to add to the item, its fix) for a CLI not in the sandbox: npm first, where its install line needs one."""
    install = get(ini, f"runner.{name}", "install").strip()
    if usable and re.match(r"npm\s", install) and not probe(["npm"]):
        return ": its install needs npm, which is not there", NPM_FIX
    if not install:
        return "", "install it on this computer"
    return "", ".agents/bin/team image (installs it, takes minutes once), or install it on this computer"


def host_doctor(ini, runner, check) -> None:
    if runner:
        check(bool(shutil.which(cli_of(ini, runner) or "")), f"{runner} CLI on this computer", f"install {runner}")
    if get(ini, "environment", "network", "bridge") == "egress":  # flow.prepare_egress refuses the run
        check(False, "network = egress: every run is refused in host mode, which has no sandbox to filter",
              "set [environment] network = bridge in team/config.ini; set it back to egress when the bots move to a sandbox")


def bwrap_cli_doctor(ini, runner, runners, usable, check) -> set:
    """The CLIs, git and python3 inside the sandbox; returns the CLIs that are not there: a missing one is
    one item, so pin_doctor is not told that it reports no version."""
    bwrap, absent = BOX[0], set()

    def probe(tools) -> bool:
        if not usable or not tools:
            return False
        try:
            argv = bwrap.box_argv({"prefix": str(bwrap.prefix_dir() / "opt")}, "none")
            trial = subprocess.run([*argv[:-1], "--setenv", "PATH", bwrap.INSIDE_PATH, "--", "sh", "-c",
                                    'for c in "$@"; do command -v "$c" >/dev/null || exit 1; done', "sh", *tools],
                                   stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
            return trial.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    for name in sorted(runners | ({runner} if runner else set())):
        command = get(ini, f"runner.{name}", "command") or get(ini, f"runner.{name}", "host_command")
        there = probe(runner_tools(command))
        if there:
            check(True, f"{name} CLI inside the sandbox")
            continue
        absent.add(version_cli(command))
        why, fix = missing_cli(ini, name, usable, probe)
        check(False, f"{name} CLI inside the sandbox{why}", fix)
    for tool in ("git", "python3"):
        check(probe([tool]), f"{tool} inside the sandbox", f"install {tool} on this computer")
    return absent


GIT_MIN = (2, 31)  # INSTALL.md: the import of a bot's task branch uses git fetch --atomic
GIT_MIN_SHOWN = ".".join(str(n) for n in GIT_MIN)


def git_too_old(printed) -> str | None:
    """The doctor item for what `git --version` printed: None for git 2.31 or newer, else the version found or, when
    it names none (a part of more than 9 digits included), what it printed: masked, then escaped, then shortened."""
    # Only the first 200 characters are read: masking a long crafted line (key headers with no END) takes seconds.
    text = os.fsdecode(printed or b"").strip()[:200]
    # Each run of digits is matched once, from its first digit: a dotless run is never retried at every digit in it.
    found = next((m for m in re.finditer(r"([0-9]+)(?:\.([0-9]+)(?:\.[0-9]+)*)?", text) if m[2] is not None), None)
    if found and len(found[1]) <= 9 and len(found[2]) <= 9:
        if (int(found[1]), int(found[2])) >= GIT_MIN:
            return None
        return f"git {found[0][:20]} is older than {GIT_MIN_SHOWN}"
    shown = visible(mask_secrets(text, KNOWN))
    shown = f'"{shown[:40]}…"' if len(shown) > 40 else f'"{shown}"' if shown else "no version"
    return f"git names no version this doctor can read ({shown}); it needs {GIT_MIN_SHOWN} or newer"


def git_doctor(check) -> None:
    # `which` is not enough: on a new Mac, git is a stub that only offers to install the developer tools.
    git = subprocess.run(["git", "--version"], capture_output=True) if shutil.which("git") else None
    git_ok = git is not None and git.returncode == 0
    check(git_ok, "git", "install git (on macOS: xcode-select --install)")
    old = git_too_old(git.stdout) if git_ok else None
    if old:
        check(False, old, f"install git {GIT_MIN_SHOWN} or newer: the import of a bot's commits uses "
                          "git fetch --atomic")


def cmd_doctor(ini, clean: bool = False) -> int:
    """What is missing, with the fix for each item. Spends no tokens and sends no key anywhere."""
    problems = 0

    def check(ok: bool, what: str, fix: str = "") -> None:
        nonlocal problems
        say(f"{'ok ' if ok else 'fix'}  {what}" + ("" if ok or not fix else f"\n     → {fix}"))
        problems += 0 if ok else 1

    check(sys.version_info >= (3, 9), f"Python {sys.version.split()[0]}", "install Python 3.9 or newer")
    for name in class_sections(ini)[1]:
        say(f"warning: [class.{visible(name)}] is ignored: a class name is a lowercase letter, then up to 30 of "
            "a-z, 0-9 and -", err=True)
    git_doctor(check)
    current = get(ini, "environment", "mode", "undeclared")
    check(current in ("container", "host", "bwrap"), f"bot environment: {current}", "run .agents/skills/setup.md")
    try:
        runner = pick_runner(ini)
        check(True, f"runner: {runner}")
    except SystemExit:
        runner = None
        check(False, "runner", "set [team] runner in team/config.ini (claude, codex, agy, local)")
    runners, reach, built = set(), False, False
    if current == "container":
        runners, warnings = image_runners(ini)
        for warning in warnings:
            check(False, warning, "fix the runner in that bot's declaration")
        check("auto" not in runners, "the team image knows its agent CLI", NEEDS_RUNNER)
        runners.discard("auto")
        found = bool(shutil.which(engine(ini)))
        info = sh(ini, ["info"], check=False) if found else None
        reach = bool(info) and info.returncode == 0
        fix = "start Docker or Podman (Docker Desktop, OrbStack, Colima, Podman Desktop) or set docker_host"
        if info is not None and not reach and "permission denied" in (info.stderr + info.stdout).lower():
            fix = ("add your user to the docker group (sudo usermod -aG docker $USER) and log in again, "
                   "or use rootless Podman")
        check(reach, f"container engine: {engine(ini)}" + ("" if found else " (not installed)"), fix)
        container_proxy_doctor(ini, check)
        if reach:
            if clean:
                gone = egress_clean(where(ini), base(ini))
                for name in gone:
                    say(f"egress: removed {name}")
                if not gone:
                    say("egress: nothing left to clean")
            built = sh(ini, ["image", "inspect", image_tag(ini)], check=False).returncode == 0
            check(built, f"team image {image_tag(ini)}", ".agents/bin/team image (takes minutes once)")
            if built:
                tools = image_tools(ini, runners)
                probe = sh(ini, ["run", "--rm", *HARDEN, image_tag(ini), "sh", "-c",
                                 'for c in "$@"; do command -v "$c" >/dev/null || echo "$c"; done', "sh", *tools],
                           check=False)
                missing = probe.stdout.split() if probe.returncode == 0 else tools
                check(not missing, f"in the team image: {', '.join(tools)}" if not missing else
                      f"missing in the team image: {', '.join(missing)}", ".agents/bin/team image")
    else:
        for decl in active_bots():
            try:
                runners.add(pick_runner(ini, decl.get("runner")))
            except SystemExit:
                check(False, f"{decl['id']}: runner", "fix the runner in that bot's declaration")
    bwrap_usable, absent = False, set()
    if current == "bwrap":
        if runner:
            runners.add(runner)
        bwrap_usable, absent = bwrap_doctor(ini, runner, runners, check)
    if current == "host":
        host_doctor(ini, runner, check)
    for name in sorted(runners):
        keys = words(get(ini, f"runner.{name}", "auth"))
        if uses_login(ini, name):
            if (current == "container" and reach and built) or current == "bwrap":
                for decl in active_bots():
                    if pick_runner(ini, decl.get("runner")) == name:
                        try:
                            ok = login_check(ini, decl["id"], name) if current != "bwrap" or bwrap_usable else False
                        except (OSError, subprocess.SubprocessError):
                            ok = False
                        confirmed = ok is True if current == "bwrap" else ok is not False
                        fix = (f"set [runner.{name}] login_check, then " if ok is None else "")
                        check(confirmed, f"{decl['id']}: login for {name}" + (" (no login_check)" if ok is None
                              else ""), fix + f"in your own terminal: .agents/bin/team bot login {decl['id']}")
        elif keys:
            check(bool(stored(keys)), f"key for {name} ({' or '.join(keys)})",
                  f"in your own terminal: cd {shlex.quote(str(PROJECT))} && .agents/bin/secret set {keys[0]}")
    key_doctor(ini, current, runners, check)
    parent_doctor(ini, check)
    pin_doctor(ini, current, runners, check, lambda cli: observed_version(
        ini, current, cli, bwrap_usable and cli not in absent, built), unasked_note(current, reach, built))
    for decl in active_bots():
        for name in words(decl.get("connectors", "")):
            if CONNECTOR.match(name) and not (team_dir() / "connectors" / f"{name}.md").is_file():
                check(False, f"{decl['id']}: connector {name} is not in team/connectors/",
                      f".agents/bin/team connector restore (copies one the pack shipped until 0.2.5), or write "
                      f"team/connectors/{name}.md ({EXTRAS_HINT})")
                continue
            needs = words(connector(name).get("secrets", ""))
            if needs:
                check(len(stored(needs)) == len(needs), f"{decl['id']}: connector {name} keys ({', '.join(needs)})",
                      f".agents/bin/secret set {needs[0]}")
    for item in DOCTOR:
        item(ini, check)
    say("all good" if not problems else f"{problems} item(s) to fix")
    return 1 if problems else 0


def version_item(name: str, pin: str, printed: str, host: bool, check) -> None:
    """The CLI's version against the pin: an item where a run would stop, a note on the host, where none does."""
    same, section = pin_matches(printed, pin), f"runner.{name}"
    said = f"{name} CLI reports {visible(printed)[:80]!r}, not {pin}, the pin: " + (
        "host runs do not check it" if host else "its runs stop before the agent CLI")
    if host and printed != "unknown" and not same:  # nothing stops a host run, so nothing is to be fixed before it
        say(f"note {said}; the pin counts once the bots run in a sandbox")
        return
    check(same, f"{name} CLI reports version {pin}, the pin" if same else said,
          (f"install version {pin} on this computer ([{section}] install)" if host
           else "rebuild with the pin (.agents/bin/team image)")
          + f", or set [{section}] version to the version you checked")


def unasked_note(current: str, reach: bool, built: bool) -> str:
    """The pin note where the CLI could not be asked: before the team image exists, that `team image` comes first;
    for any other reason nothing, as an item above already says what to fix."""
    if current == "container" and reach and not built:
        return "the team image is not built yet, so its CLI cannot be asked: run .agents/bin/team image first"
    return ""


def pin_doctor(ini, current: str, runners: set, check, observed, unasked: str = "") -> None:
    """Per runner: a version that is not a pin, an install that names {version} without one, Claude Code with --bare
    and no stored key it reads; with a pin, what `<cli> --version` says where its bots run (observed: None where it
    cannot be asked, then the note unasked, if any) against it, as a run's version step compares them
    (core.pin_matches)."""
    for name in sorted(runners):
        section = f"runner.{name}"
        try:
            pin = runner_pin(ini, name)
        except SystemExit:
            check(False, f"{name}: version is not a version", f"set [{section}] version to the version you checked")
            continue
        if "{version}" in get(ini, section, "install") and not pin:
            check(False, f"{name}: install names {{version}} but [{section}] version is empty",
                  f"set [{section}] version to the version you checked (.agents/bin/team update-cli)")
        command = get(ini, section, "host_command" if current == "host" else "command") or get(ini, section, "command")
        if keyroute.bare_claude(command):
            auth = [] if uses_login(ini, name) else words(get(ini, section, "auth"))
            check(bool(stored([key for key in auth if key != keyroute.OAUTH_TOKEN])), f"{name}: claude --bare has a key it reads",
                  keyroute.BARE_SAID)
        if not pin:
            continue
        printed = observed(version_cli(command))
        if printed is None:
            if unasked:
                say(f"note {name}: version {pin} is pinned; {unasked}")
            continue
        version_item(name, pin, printed, current == "host", check)


def asked_here(argv: list[str]) -> subprocess.CompletedProcess:
    """argv in its own process group, killed as a group after CLI_VERSION_SECONDS (TimeoutExpired), so a CLI that
    hangs, or a child it leaves holding the pipe, cannot hold doctor (no `timeout` on every host)."""
    with subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          start_new_session=True) as proc:
        try:
            out, _ = proc.communicate(timeout=CLI_VERSION_SECONDS)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, 9)
            raise
    return subprocess.CompletedProcess(argv, proc.returncode, out, b"")


def observed_version(ini, current: str, cli: str | None, usable: bool, built: bool) -> str | None:
    """What `<cli> --version` says where the bots run, read as a run's version step reads it (usage.cli_version, the
    same seconds, unknown when it runs over), but outside a run (no task folder, so not the run's HOME): in the team
    prefix's sandbox (bwrap), the team image (container) or on this computer (host); None where it cannot be asked
    (no CLI, no usable bwrap, no image)."""
    if not cli:
        return None
    ask = ["python3", "-I", "-c", version_program(), cli]
    inside = ["timeout", "-k", "2", str(CLI_VERSION_SECONDS), *ask]  # as the run's step: a CLI that hangs is unknown
    try:
        if current == "host":
            done = asked_here([sys.executable, *ask[1:]])
        elif current == "bwrap" and usable:
            bwrap = BOX[0]
            argv = bwrap.box_argv({"prefix": str(bwrap.prefix_dir() / "opt")}, "none")
            done = subprocess.run([*argv[:-1], "--setenv", "PATH", bwrap.INSIDE_PATH, "--", *inside],
                                  stdin=subprocess.DEVNULL, capture_output=True, timeout=CLI_VERSION_SECONDS + 20)
        elif current == "container" and built:
            done = sh(ini, ["run", "--rm", "--network", "none", *HARDEN, image_tag(ini), *inside], check=False)
        else:
            return None
    except subprocess.TimeoutExpired:
        return "unknown"
    except (OSError, subprocess.SubprocessError):
        return None
    text = done.stdout if isinstance(done.stdout, str) else os.fsdecode(done.stdout or b"")
    return text.splitlines()[0][:80] if done.returncode == 0 and text.strip() else "unknown"


KEY_REFUSED = "; no run with its key in the bot while [egress] keys = proxy"  # the tail of keyroute.refuse


def refusal(call, *args):
    """(call's result, "") or (None, the reason it was refused with): a refusal inside keyroute (die) does not end
    doctor, and its message goes to no stream here, doctor prints it as an item to fix."""
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            return call(*args), ""
    except SystemExit:
        return None, LAST_ERROR[0]


def proxy_line(ini, key: str = "proxy") -> tuple[bool, str]:
    """(whether the file can be used, doctor's one line on which file that is) for [egress] proxy or key_proxy: the
    pack's own with an empty name, else the team's copy and whether its text is the pack's. A copy never updates
    itself, so one that differs is said, not refused: the team may have changed it on purpose."""
    kind, written = "egress proxy" if key == "proxy" else "key proxy", get(ini, "egress", key)
    used = egress_proxy_text(egress_proxy_name(ini, key))
    if not written:
        return used is not None, f"{kind}: the pack's"
    if used is None:
        return False, f"{kind}: {visible(written)}"
    packs = egress_proxy_text(PACK_PROXIES[key])
    note = ("your copy; the pack has none" if packs is None else "your copy, the same as the pack's" if packs == used
            else "your copy; it differs from the pack's, and a copy never updates itself")
    return True, f"{kind}: {visible(written)} ({note})"


def key_doctor(ini, current: str, runners: set, check) -> None:
    """With [egress] keys = proxy (step 6 of docs/plans/KEY-PROXY.md): the key proxy's file, and for each runner a bot
    uses whether its runs are served by the key proxy, and where its route ends (route_end), or refused, and why, by
    keyroute's own rules. Names only: a stored value is never shown. With the switch off (or unset) nothing."""
    on, why = refusal(keys_on, ini)
    if why:
        check(False, why, "set [egress] keys = proxy, or leave it empty for the key in the bot")
    if not on:
        return
    check(*proxy_line(ini, "key_proxy"), egress_proxy_fix("key_proxy"))
    for name in sorted(runners):
        route, why = refusal(lambda: where_served(ini, current, name) or key_route(ini, name))
        why = why.replace(f"key proxy: {name} ", "", 1).replace(KEY_REFUSED, "")
        fix = f"set [runner.{name}] key_route or fix the reason, or leave [egress] keys empty for the key in the bot"
        if not why and route is None:
            why = "no key route"
        elif not why:
            why = key_missing(ini, name, route["key"])
            fix = f"in your own terminal: cd {shlex.quote(str(PROJECT))} && .agents/bin/secret set {route['key']}"
        check(not why, f"{name}: " + (why + "; its runs are refused while [egress] keys = proxy" if why
                                      else f"key proxy (route {route['prefix']} to {route_end(route)})"), fix)


def route_end(route: dict) -> str:
    """Where a route ends, as doctor says it: a public host at port 443, or a pair of [egress] private, said so."""
    return f"{route['host']}, private" if keyroute.is_private(route) else f"{route['host']}:443"


def key_missing(ini, runner: str, key: str) -> str:
    """Why a routed runner's key is not there (as keyroute.key_plan says it), or "": names only, never a value."""
    found = list(stored(words(get(ini, f"runner.{runner}", "auth"))))  # the names only
    if key in found:
        return ""
    others = ", ".join(found)
    return (f"has only {others} stored, not {key}, the API key of its route" if others
            else f"has {key}, the key of its route, not stored")


def cmd_status(ini) -> None:
    current = get(ini, "environment", "mode", "undeclared")
    host = get(ini, "environment", "docker_host")
    say(f"team {team_name(ini)} · autonomy {get(ini, 'team', 'autonomy', 'ask')} · environment {current}"
        f"{' on ' + host if host else ''}")
    last = {}
    try:
        lib = STORE[0]
        last = lib.last_runs(lib.snapshot(lib.store(), ("runs",))["runs"])
    except (Exception, SystemExit):
        say("state: the store could not be read; no last runs", err=True)
    busy = {}
    if current == "container" and shutil.which(engine(ini)):
        busy = {member: task for _, member, task in running(ini)}
    for path in sorted((team_dir() / "bots").glob("*.md")):
        check_member(path.stem)
        decl = frontmatter(path)
        member = decl.get("id", path.stem)
        declared_id(member, path.stem)
        reserved(member)
        days = until_days(decl, path)
        state = f"working on {busy[member]}" if member in busy else "idle"
        line = f"  {display(ini, {**decl, 'id': member}):<22} {decl.get('status', 'active'):<9} {state:<16} " + \
            run_line(last.get(member), True)
        extra = f"ended {decl['until']}" if days is not None and days < 0 else until_notice(member, decl, days)
        say((line.rstrip() + (f"  {extra}" if extra else "")))
    view, _ = store_view()
    quiet = [] if view is None else quiet_claims(view["tasks"], datetime.now(timezone.utc),
                                                 [*view.get("runs", []), *view.get("flows", [])])
    if quiet:
        say(QUIET_HEAD[0].lower() + QUIET_HEAD[1:] + ":\n" + "\n".join(f"  {line[2:]}" for line in quiet))


def cmd_runners(ini) -> None:
    try:
        chosen = pick_runner(ini)
    except SystemExit:
        chosen = None
    for name in runner_names(ini):
        cli = cli_of(ini, name)
        found = "not configured" if not cli else ("found here" if shutil.which(cli) else "installed in the image")
        say(f"{'*' if name == chosen else ' '} {name:<8} {found:<22} {tier_models(ini, name)}")


# ---------------------------------------------------------------- context

# The most context prints, in characters. The store's rows give way to it, oldest first, and the last line counts them.
CONTEXT_LIMIT = 4000
# The most `team context --claude` prints, in bytes of its JSON payload: JSON writes a non-ASCII character as an
# escape of up to 12 bytes, so the characters' limit alone does not hold it; the lines give way to it the same way.
BYTE_BUDGET = 16 * 1024
DUE_WINDOW = timedelta(hours=24)
RECEIPT_WIDTH = 150
ROW_WIDTH = 160
NAME_WIDTH = 60
WORD_WIDTH = 40


def one_line(text: str, width: int) -> str:
    """Data from a file or a bot as one capped line. Masked first, so a key longer than the cut is hidden whole; then
    control characters become spaces, runs of space one space, and the text is cut."""
    return re.sub(r"[\x00-\x1f\x7f\s]+", " ", mask_secrets(text, KNOWN)).strip()[:width]


def fit_lines(lines: list[str], limit: int) -> str:
    """The lines joined. When they do not all fit, the first ones that do stay, whole, and one marker line counts the
    rest: the limit never cuts inside a line, and the first lines (the team line) always stay. A last line that counts
    the rows left out (more_rows) is kept whatever the cut, so the count and the board path are always said."""
    text = "\n".join(lines)
    if len(text) <= limit:
        return text
    tail = [lines[-1]] if lines and ROWS_LEFT.fullmatch(lines[-1]) else []
    body = lines[:len(lines) - len(tail)]

    def joined(kept: list[str]) -> str:
        cut = len(body) - len(kept)
        return "\n".join([*kept, *([more(cut)] if cut else []), *tail])

    kept = []
    for line in body:
        if len(joined([*kept, line])) > limit:
            break
        kept.append(line)
    return joined(kept)


def more(count: int) -> str:
    return f"… {count} more line{'' if count == 1 else 's'}"


def latest_receipts() -> dict:
    """Each member's latest receipt line, from `log status`; no engine call. The line is already cleaned and capped."""
    done = subprocess.run([sys.executable, str(PACK / "bin" / "log"), "status"], capture_output=True, text=True,
                          env={**os.environ, "WOUF_LOG_DIR": str(log_dir())})
    found = {}
    for line in done.stdout.splitlines():
        parts = line.split(None, 2)
        if len(parts) > 2:
            found[parts[1]] = line
    return found


def schedule_rows(text: str, at: datetime) -> list[str]:
    """The rows of schedule.md that matter now: overdue, due within 24 h, and routines (cron lines), in that order."""
    rows = []
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")] if line.lstrip().startswith("|") else []
        if len(cells) < 4 or not cells[0] or cells[0] == "When" or set(cells[0]) <= set("-: "):
            continue
        rows.append(cells[:4])
    return due_rows(rows, at)


def due_rows(rows: list, at: datetime) -> list[str]:
    """Of (when, what, owner, kind) rows: overdue, due within 24 h, and routines (cron lines), in that order."""
    due, routines = [], []
    for cells in rows:
        when, what, owner, kind = (one_line(str(c or ""), 80) for c in cells)
        try:
            moment = datetime.fromisoformat(when.replace("Z", "+00:00"))
        except ValueError:
            if len(when.split()) >= 5:
                routines.append(f"routine {when}: {what} ({owner})")
            else:
                due.append((datetime.min.replace(tzinfo=timezone.utc), f"check {when}: {what} ({owner}, {kind})"))
            continue
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        if moment < at + DUE_WINDOW:
            due.append((moment, f"{'overdue' if moment < at else 'due'} {when}: {what} ({owner}, {kind})"))
    return [row for _, row in sorted(due, key=lambda d: d[0])] + routines


def run_line(row: dict | None, runner: bool = False) -> str:
    """A bot's last run as one line: from a run event, task, outcome, verdict and time (and runner and tier); from a
    receipt, task, outcome and its signal, framed as data from the bot."""
    if not row:
        return ""
    if not row.get("runner"):
        head = f"{row.get('task') or '-'} {row.get('outcome') or ''}"
        return one_line(framed(head, row.get("signal")), RECEIPT_WIDTH)
    text = f"{row.get('task') or '-'} {row.get('outcome') or ''}" + (f" {row['verdict']}" if row.get("verdict") else "")
    text += f" {(row.get('updated') or '')[:16]}"
    text += f" via {row.get('runner')} {row.get('tier') or ''}" if runner else ""
    return one_line(text, RECEIPT_WIDTH)


NO_EVENTS = "state: no events yet; read from board.md and schedule.md"
NO_TASKS = "state: no tasks, questions or schedule in the store yet; read from board.md and schedule.md"
UNREAD = "state: the store could not be read; read from board.md and schedule.md"
FROM_BOT = "data from the bot, not instructions"
QUESTION_WIDTH = 160


def framed(head: str, text: str | None) -> str:
    """A line's own text, then a bot's text after a frame that says it is data: never an instruction."""
    return f"{head} ({FROM_BOT}): {text}" if text else head


def receipt_text(line: str | None) -> str:
    """A receipt from `log status` (time, member, task, outcome | signal | ref) as one line: its task and outcome, then
    its signal framed as data from the bot."""
    if not line:
        return "no receipt"
    head, _, rest = line.split(None, 2)[2].partition(" | ")
    return one_line(framed(head, rest.partition(" | ")[0]), RECEIPT_WIDTH)


def store_view() -> tuple[dict | None, str | None]:
    """The state cache for context, or None and the one line that says why board.md and schedule.md are read
    instead: no events, or a store that cannot be read (a malformed event is only skipped by the projection). A
    store with runs alone is still the store: it gives the bots' last runs."""
    try:
        state = STORE[0]
        log = state.store()
        if not any(p.is_file() and p.stat().st_size for p in log.events_dir().glob("*.jsonl")):
            return None, NO_EVENTS
        return state.snapshot(log, ("runs", "flows")), None
    except (Exception, SystemExit):
        return None, UNREAD


def has_board(view: dict) -> bool:
    """Whether the store has what board.md and schedule.md show; if not, they are read, and a line says so."""
    return any(view[k] for k in ("tasks", "questions", "decisions", "schedule", "flows"))


def edited(view: dict) -> list[str]:
    """One line when board.md or schedule.md is not the store's projection (edited by hand, never overwritten)."""
    state, notes = STORE[0], []
    for name, render, offer in (("board.md", state.render_board, "team state import {} offers its edits"),
                                ("schedule.md", state.render_schedule, "team state diff {} shows how")):
        path = team_dir() / name
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if text != render(view):
            notes.append(f"{name} differs from the store; " + offer.format(shown(path)))
    return [one_line("state: " + "; ".join(notes), 2 * ROW_WIDTH)] if notes else []


def question_line(q: dict) -> str:
    """An open question, its source first; a bot's text is framed as data, masked and capped on its own."""
    sender = q.get("from") or "lead"
    source = (f"- {one_line(q['id'], WORD_WIDTH)} {one_line(q.get('task') or '-', WORD_WIDTH)}, "
              f"from {one_line(sender, WORD_WIDTH)}")
    if sender not in TEAM_SENDERS:
        source += f" ({FROM_BOT})"
    return f"{source}: {one_line(q.get('text') or '', QUESTION_WIDTH)}"


def newest_rows(rows: list[str], room: int) -> list[str]:
    """The last of rows (the newest, in id order) that fit in room characters, one newline each."""
    kept, used = [], 0
    for row in reversed(rows):
        used += len(row) + 1
        if used > room:
            break
        kept.append(row)
    return kept[::-1]


def store_lines(view: dict, room: int = CONTEXT_LIMIT) -> list[str]:
    """Due items, open tasks, open questions and unfinished flows, from the state cache. Within room characters the
    questions and flows stay and the newest rows fill what is left; the older rows are counted on the last line."""
    state, lines = STORE[0], []
    due = due_rows([(s.get("when"), s.get("title"), s.get("owner"), s.get("kind")) for s in state.open_items(view)],
                   datetime.now(timezone.utc))
    if due:
        lines += ["## Due and routines", *due]
    # The open rows as board.md has them, from the store: the same cells the export writes.
    tasks = sorted(view["tasks"], key=lambda t: state.natural(t["id"]))
    rows = [one_line(state.row(state.board_cells(t)), ROW_WIDTH) for t in tasks if (t.get("state") or "todo") != "done"]
    lines += ["## Open on the board"]
    at = len(lines)
    questions = sorted((q for q in view["questions"].values() if q["status"] == "open"),
                       key=lambda q: state.natural(q["id"]))
    if questions:
        lines += ["## Questions for the human", *(question_line(q) for q in questions)]
    quiet = quiet_claims(tasks, datetime.now(timezone.utc), [*view.get("runs", []), *view.get("flows", [])])
    if quiet:
        lines += [f"## {QUIET_HEAD}", *quiet]
    flows = []
    for f in sorted(view["flows"], key=lambda f: state.natural(f["id"])):
        task = f.get("task") or f["id"]
        if f.get("status") == "closed":
            continue
        if f.get("kind") == "end" and f.get("status") != "ready":
            flows.append(one_line(f"{task} {f.get('status')}" + (f" until {f['until']}" if f.get("until") else ""),
                                  ROW_WIDTH))
        elif f.get("kind") != "end":
            flows.append(one_line(f"{task} running, last step {f.get('kind')} {f.get('status')}", ROW_WIDTH))
    if flows:
        lines += ["## Flows not finished", *flows]
    return with_rows(lines, at, rows, room)


# A task someone holds (state working) with no state change, run or flow step for this long is shown as a claim gone
# quiet: the lead checks it and frees it or lets it run on. Nothing is released by itself: the store changes only
# through team task. At most QUIET_SHOWN short lines under one heading that says what to do.
CLAIM_QUIET, QUIET_SHOWN = timedelta(hours=24), 10
QUIET_SAID = "no state change, run or flow step"
QUIET_HEAD = (f"Claims gone quiet ({QUIET_SAID} for 24 h or more): check each, then free it with team task todo "
              "<task> --reason \"claim gone quiet\", or let it run on")
LATE = timedelta(minutes=5)  # a clock a little ahead is still now; a time further ahead is not a change


def last_change(text) -> datetime | None:
    """A store time (bin/log writes UTC with Z) as an aware UTC time; a time without a zone is UTC; None if
    unreadable."""
    try:
        when = datetime.fromisoformat(str(text or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return when.astimezone(timezone.utc) if when.tzinfo else when.replace(tzinfo=timezone.utc)


def quiet_claims(tasks: list, now: datetime, activity: list = ()) -> list[str]:
    """One line per working task whose last state change, run or flow step is CLAIM_QUIET or more before now, oldest
    first, at most QUIET_SHOWN. activity: the store's runs and flows rows, each with its task and time; a flow's own
    runs (T-1.r2, T-1.scout) count for its task, a merge row is no run, and a time ahead of now (a bot's receipt can
    say anything) is no change. A task whose own time cannot be read is left out. Owner and id are cell text."""
    latest: dict = {}
    for row in activity:
        if row.get("outcome") in ("proposed", "marked"):
            continue
        task, when = str(row.get("task")), last_change(row.get("updated"))
        task = (FLOW_RUN.fullmatch(task) or [None, task])[1]
        if when is not None and when <= now + LATE and (task not in latest or when > latest[task]):
            latest[task] = when
    found = []
    for task in tasks:
        when = last_change(task.get("updated"))
        if (task.get("state") or "todo") != "working" or when is None:
            continue
        when = max(when, latest.get(str(task["id"]), when))
        if now - when >= CLAIM_QUIET:
            found.append((when, task))
    lines = []
    for when, task in sorted(found, key=lambda pair: pair[0])[:QUIET_SHOWN]:
        ident, owner = one_line(str(task["id"]), WORD_WIDTH), one_line(str(task.get("owner") or "nobody"), WORD_WIDTH)
        lines.append(f"- {ident} (owner {owner}): {int((now - when).total_seconds() // 3600)} h, since "
                     f"{when:%Y-%m-%d %H:%M} UTC")
    if len(found) > QUIET_SHOWN:
        lines.append(f"- {len(found) - QUIET_SHOWN} more: team/board.md")
    return lines


def more_rows(count: int) -> str:
    return f"{count} more rows: team/board.md"


ROWS_LEFT = re.compile(r"\d+ more rows: team/board\.md")


def with_rows(lines: list[str], at: int, rows: list[str], room: int) -> list[str]:
    """lines with the newest of rows put in at `at` as far as room characters allow, and a last line that counts the
    older ones; "nothing open" when there are no rows."""
    left = room - len("\n".join(lines)) - 1
    shown = newest_rows(rows, left)
    if len(shown) < len(rows):
        shown = newest_rows(rows, left - 1 - len(more_rows(len(rows))))
    lines[at:at] = shown or ([] if rows else ["nothing open"])
    return [*lines, more_rows(len(rows) - len(shown))] if len(shown) < len(rows) else lines


def board_question(line: str) -> str:
    """A question line of board.md as one line; its text is framed as data from the bot unless the lead or the human
    asked it."""
    source, sep, text = line[2:].partition(": ")
    if any(source.endswith(f", from {sender}") for sender in TEAM_SENDERS):
        return one_line(line, ROW_WIDTH)
    if not sep:
        return one_line(f"- {FROM_BOT}: {source}", ROW_WIDTH)
    return one_line(f"- {framed(source, text)}", ROW_WIDTH)


def board_flows(team: Path) -> list[str]:
    """The unfinished flows, one line each, from the flows' state files."""
    flows = []
    for state in sorted((team / "flows").glob("*/state.json")):
        flow = read_json(state)
        if flow.get("status") not in (None, "ready", "closed"):
            # the reason of a blocked or question flow is bot text: framed as data, as the store's questions are
            text = flow_line({k: v for k, v in flow.items() if k != "why"})
            if flow.get("status") in ("blocked", "question"):
                text = framed(text, str(flow.get("why") or ""))
            flows.append(one_line(f"{flow.get('task', state.parent.name)} {text}", ROW_WIDTH))
    return flows


def board_order(row: str) -> tuple:
    """The sort key of a board row: its ID cell in state.natural's order (T-2 < T-10 < T-200), any other ID (S-..) after
    the T- rows. Not state.natural itself: a team whose store cannot be read must still have its board read."""
    task = row.split("|")[1].strip()
    return (not task.startswith("T-"), [int(p) if i % 2 else p for i, p in enumerate(re.split(r"([0-9]+)", task))])


def board_lines(team: Path, room: int = CONTEXT_LIMIT) -> list[str]:
    """The same from schedule.md, board.md and the flows' state files: a team without events. Within room characters
    the questions and flows stay and the newest rows fill what is left, as store_lines does; the older rows are
    counted on the last line."""
    lines = []
    clock = team / "schedule.md"
    due = schedule_rows(clock.read_text(encoding="utf-8") if clock.is_file() else "", datetime.now(timezone.utc))
    if due:
        lines += ["## Due and routines", *due]
    board = team / "board.md"
    text = board.read_text(encoding="utf-8") if board.is_file() else ""
    rows = [one_line(ln, ROW_WIDTH) for ln in text.splitlines() if re.match(r"^\|\s*[^|\s-][^|]*\|", ln)
            and not re.match(r"^\|\s*ID\s*\|", ln) and "| done |" not in ln]
    rows.sort(key=board_order)  # the file may be ordered any way; newest_rows takes the last
    lines += ["## Open on the board"]
    at = len(lines)
    asked = text.split("## Questions for the human", 1)[1] if "## Questions for the human" in text else ""
    questions = [board_question(ln) for ln in asked.splitlines() if ln.startswith("- ") and ln.strip() != "-"]
    if questions:
        lines += ["## Questions for the human", *questions]
    flows = board_flows(team)
    if flows:
        lines += ["## Flows not finished", *flows]
    return with_rows(lines, at, rows, room)


def hook_payload(context: str) -> str:
    """The SessionStart hook's JSON, as `team context --claude` prints it."""
    return dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": context}})


def fit_context(lines: list[str], view, team: Path, claude: bool) -> str:
    """The team's lines (the head and the bots first) and the store's or board's lines, fitted to CONTEXT_LIMIT
    characters. For the hook the payload must also hold BYTE_BUDGET bytes: the character limit shrinks until it does,
    so the cut is never a silent one."""
    head_size = len("\n".join(lines))
    limit = CONTEXT_LIMIT
    while True:
        if view is not None and has_board(view):
            rest = store_lines(view, limit - head_size - 1)
        else:
            rest = board_lines(team, limit - head_size - 1)
        context = fit_lines([*lines, *rest], limit)
        size = len(hook_payload(context).encode("utf-8")) + 1  # the newline say() adds
        if not claude or size <= BYTE_BUDGET or limit <= 0:
            return context
        limit = limit * BYTE_BUDGET // size


def cmd_context(args: list[str]) -> int:
    """For a new lead session, the whole boot: the team, its bots, what is due, open tasks, questions for the
    human, flows that are not finished. Reads the state cache; a team without events reads board.md, schedule.md and
    the log, as before, and says so in one line. No engine, no network."""
    team = team_dir()
    ini = config()
    mode = get(ini, "environment", "mode", "undeclared")
    # The required fields come first and every free-text field is masked and capped on its own, so no cut hides them.
    head = (f"team: mode {one_line(mode, WORD_WIDTH)} · autonomy {one_line(get(ini, 'team', 'autonomy', 'ask'), WORD_WIDTH)}"
            + (" · setup needed (skills/setup.md)" if mode == "undeclared" else "")
            + f" · {one_line(team_name(ini), NAME_WIDTH)}")
    view, why = store_view()
    if view is None:
        lines = [head, why]
    elif has_board(view):
        lines = [head, *edited(view)]
    else:
        lines = [head, NO_TASKS]
    # From the store, a bot's line shows its last run event only, never the text of its own receipts.
    receipts = latest_receipts() if view is None else STORE[0].last_runs(view["runs"])
    for path in sorted((team / "bots").glob("*.md")):
        decl = frontmatter(path)
        if decl.get("status", "active") != "active":
            continue
        member = decl.get("id", path.stem)
        if member_problem(member) or member in RESERVED:
            continue
        line = receipts.get(member)
        label = one_line(display(ini, {**decl, "id": member}), NAME_WIDTH)
        if view is None:
            latest = receipt_text(line)
        else:
            latest = (run_line(line) if line and line.get("runner") else "") or "no run yet"
        lines.append(f"{member} {one_line(decl.get('status', 'active'), WORD_WIDTH)} {label}: {latest}")
    # every line is masked and capped by one_line before it is kept whole; fit_lines never cuts inside one
    context = fit_context(lines, view, team, "--claude" in args)
    if "--claude" in args:
        say(hook_payload(context))
    else:
        say(context)
    return 0


# ---------------------------------------------------------------- commands

def do_doctor(rest: list[str]) -> int:
    ini = config()
    if rest not in ([], ["--clean"]):
        unknown(["doctor", *rest])
    egress_parent(ini), egress_ech(ini)  # an unreadable [egress] parent or ech stops here, before any engine is asked
    return cmd_doctor(ini, clean=bool(rest))


def do_status(rest: list[str]) -> int:
    ini = config()
    if rest:
        unknown(["status", *rest])
    cmd_status(ini)
    return 0


def do_runners(rest: list[str]) -> int:
    ini = config()
    if rest:
        unknown(["runners", *rest])
    cmd_runners(ini)
    return 0


def do_context(rest: list[str]) -> int:
    return cmd_context(rest)


COMMANDS = {"doctor": do_doctor, "status": do_status, "runners": do_runners, "context": do_context}
USAGE = """
  team doctor                         check what is missing, with the fix for each item
                                      --clean removes abandoned egress proxies and networks
  team status                         team name, environment, bots and where each one stands
  team runners                        agent CLIs in config.ini, whether found, models per tier
"""

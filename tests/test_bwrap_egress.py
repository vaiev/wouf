"""mode = bwrap with network = egress (PLAN T-0060, package 6): the bot without a network, the egress proxy on a Unix
socket in a bubblewrap sandbox of its own that shares this computer's network, and the relay on the bot's loopback.

The hand-off of the list and the refusal of bridge need no bubblewrap; the runs are skipped when bwrap_usable() is
false (the bwrap CI job fails on any skip). The project's proxy is a copy of the pack's egress_proxy.py with a fake resolver:
the listed name resolves to a public address that it connects to a test server on this computer's loopback instead."""

from __future__ import annotations

import configparser
import contextlib
import http.server
import io
import ipaddress
import json
import os
import re
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_bwrap_run import REAL, USABLE, bwrap_project  # noqa: E402
from test_team_cli import KEY  # noqa: E402
from support import TIME_FACTOR  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".agents" / "bin"))
from teamlib import bwrap, core, engine  # noqa: E402

PROXY = Path(__file__).resolve().parents[1] / ".agents" / "tools" / "egress_proxy.py"
KEY_PROXY = PROXY.with_name("key_proxy.py")
LISTED, UNLISTED = "listed.example", "unlisted.example"
# A public address, so the proxy lets it through (the fake connects it to the test server); from an integer, so the
# leak scan of tests/test_pack.py finds no literal.
ADDRESS = str(ipaddress.IPv4Address(0x5DB8D70E))
BODY = "listed-host-body-4471"
# Into the proxy before its main: its environment's names on its log, and the fake resolver.
FAKE_RESOLVER = '''
print("proxy-env: " + " ".join(sorted(os.environ)), file=sys.stderr, flush=True)
_init = Proxy.__init__


def _fake_init(self, *args, **kwargs):
    _init(self, *args, **kwargs)
    resolve, connect = self.resolve, self.connect

    def fake_resolve(host, port, *rest):
        if host == {listed!r}:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ({address!r}, port))]
        return resolve(host, port, *rest)

    def fake_connect(family, sockaddr, timeout):
        if sockaddr[0] == {address!r}:
            return connect(socket.AF_INET, ("127.0.0.1", {port}), timeout)
        return connect(family, sockaddr, timeout)

    self.resolve, self.connect = fake_resolve, fake_connect


Proxy.__init__ = _fake_init

'''
# The bot: what it may and may not reach, one line each into out/net.txt; with SLEEP in the brief it works a while.
NET_CLI = r"""#!/bin/sh
env | grep -i '_proxy=' | sort > out/proxy-env.txt
if grep -q SLEEP in/BRIEF.md; then : > /bot/working; sleep 60; fi
mkdir -p /tmp/inside && echo inside-body > /tmp/inside/inside.txt
python3 -m http.server 8765 --bind 127.0.0.1 --directory /tmp/inside >/dev/null 2>&1 &
getent hosts example.org >/dev/null 2>&1 && echo "dns: resolved" >> out/net.txt || echo "dns: failed" >> out/net.txt
python3 - "$(sed -n 's/^Port: //p' in/BRIEF.md)" "$(sed -n 's/^Abstract: //p' in/BRIEF.md)" >> out/net.txt 2>&1 <<'EOF'
import os, socket, sys, time, urllib.request
port, abstract = int(sys.argv[1]), sys.argv[2]
def fetch(url):
    try:
        with urllib.request.urlopen(url, timeout=15) as reply:
            return f"{reply.status} {reply.read().decode()[:60].strip()}"
    except urllib.error.HTTPError as error:
        return f"refused {error.code}"
    except Exception as error:
        return f"failed {type(error).__name__}"
def dial(family, address):
    try:
        with socket.socket(family, socket.SOCK_STREAM) as s:
            s.settimeout(5)
            s.connect(address)
        return "connected"
    except OSError as error:
        return f"failed {type(error).__name__}"
for _ in range(50):
    if dial(socket.AF_INET, ("127.0.0.1", 8765)) == "connected":
        break
    time.sleep(0.1)
print("listed:", fetch("http://listed.example/"))
print("unlisted:", fetch("http://unlisted.example/"))
print("ip-proxy:", fetch("http://192.0.2.10/"))
print("ip-direct:", dial(socket.AF_INET, ("192.0.2.10", 80)))
print("host-loopback:", dial(socket.AF_INET, ("127.0.0.1", port)))
print("abstract:", dial(socket.AF_UNIX, "\0" + abstract))
print("key-host:", fetch(f"http://{os.environ['ALPHA_KEY']}.example/"))
print("inside:", fetch("http://127.0.0.1:8765/inside.txt"))
EOF
echo "WOUF Worker · T-1 · ready-for-review"
"""


class HandOffTest(unittest.TestCase):
    """No bubblewrap needed: in bwrap mode the run's list goes to teamlib.bwrap, and no engine is asked."""

    def setUp(self) -> None:
        self.ini = configparser.ConfigParser()
        self.ini.read_string("[environment]\nnetwork = egress\n")
        chosen = {"allow": ["pypi.org", LISTED], "source": str(PROXY)}
        self.saved = engine.EGRESS[:], bwrap.EGRESS[:], engine.egress_engine_check
        self.asked: list = []
        engine.EGRESS[:] = [lambda *args: dict(chosen)]
        engine.egress_engine_check = self.asked.append

    def tearDown(self) -> None:
        engine.EGRESS[:], bwrap.EGRESS[:], engine.egress_engine_check = self.saved

    def test_bwrap_skips_the_engine_check_and_keeps_the_list_for_its_stage(self) -> None:
        got = engine.egress_prepare(self.ini, {}, {}, "bwrap", "fake")
        self.assertEqual(got["allow"], ["pypi.org", LISTED])
        self.assertEqual(self.asked, [], "no container engine is asked in bwrap mode")
        self.assertEqual(bwrap.EGRESS, [got])

    def test_the_bot_gets_the_relay_on_its_loopback_and_loopback_only_around_it(self) -> None:
        self.assertEqual(bwrap.BOT_PROXY["HTTPS_PROXY"], "http://127.0.0.1:3128")
        self.assertEqual(bwrap.BOT_PROXY["http_proxy"], "http://127.0.0.1:3128")
        self.assertEqual(bwrap.BOT_PROXY["NO_PROXY"], engine.EGRESS_ENV["NO_PROXY"])
        self.assertEqual(bwrap.BOT_PROXY["no_proxy"], "localhost,127.0.0.1,::1")

    def test_a_private_pair_reaches_the_proxy_sandbox_only(self) -> None:
        # T-0132: [egress] private goes to the proxy's sandbox as --private; the bot's loopback variables stay.
        pair = "127.0.0.1:11434"
        engine.EGRESS[:] = [lambda *args: {"allow": ["pypi.org"], "private": [pair], "source": str(PROXY)}]
        got = engine.egress_prepare(self.ini, {}, {}, "bwrap", "fake")
        self.assertEqual(got["private"], [pair])
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "ctl").mkdir()
            staged = bwrap.egress_stage(Path(tmp))
            self.assertEqual(staged["bwrap_egress"], {"allow": ["pypi.org"], "private": [pair]})
            self.assertEqual(staged["egress"]["private"], [pair], "run.json records the pairs as egress.private")
            argv = bwrap.proxy_argv({"stage": tmp, "bwrap_egress": staged["bwrap_egress"]})
        self.assertEqual([argv[i + 1] for i, a in enumerate(argv) if a == "--private"], [pair])
        self.assertEqual([argv[i + 1] for i, a in enumerate(argv) if a == "--allow"], ["pypi.org"])
        self.assertEqual(bwrap.BOT_PROXY["NO_PROXY"], "localhost,127.0.0.1,::1", "the bot's loopback stays")

    def test_without_a_pair_the_proxy_sandbox_gets_no_private_option(self) -> None:
        engine.egress_prepare(self.ini, {}, {}, "bwrap", "fake")  # the chosen list has no private key at all
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "ctl").mkdir()
            staged = bwrap.egress_stage(Path(tmp))
            self.assertEqual(staged["bwrap_egress"]["private"], [])
            self.assertEqual(staged["egress"]["private"], [])
            argv = bwrap.proxy_argv({"stage": tmp, "bwrap_egress": staged["bwrap_egress"]})
        self.assertNotIn("--private", argv)

    def test_the_egress_record_of_a_bwrap_run_is_not_a_container_proxy(self) -> None:
        # run.json's egress in bwrap mode is a record only: ending a failed run asks no engine and needs no names.
        with tempfile.TemporaryDirectory() as tmp:
            engine.egress_end({"mode": "bwrap", "stage": tmp, "egress": {"allow": [], "private": []}}, box=True)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_bridge_stays_refused_and_egress_is_not(self) -> None:
        p = bwrap_project("bridge")
        self.addCleanup(p.close)
        refused = p.team("run", "worker", "T-1", "--brief", str(p.brief), "--dry-run")
        self.assertEqual(refused.returncode, 2, refused.stdout)
        self.assertIn("shares this computer's network and loopback", refused.stderr)
        p.set("network = bridge", "network = egress")
        plan = p.plan("worker", "T-1", "--brief", str(p.brief))
        self.assertEqual(plan["mode"], "bwrap")



class ProxyFileTest(unittest.TestCase):
    """[egress] proxy is read as written, by one rule for a run, the prefix build, a login and doctor: a regular file
    reached without a link, neither the name nor a folder of it below the project (no bubblewrap needed)."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "project"
        (self.root / "tools").mkdir(parents=True)
        (self.root / "tools" / "egress_proxy.py").write_text("# synthetic proxy stand-in\n")
        self.elsewhere = self.root.parent / "elsewhere"
        self.elsewhere.mkdir()
        (self.elsewhere / "egress_proxy.py").write_text("# synthetic proxy stand-in\n")
        self.ini = configparser.ConfigParser()
        self.ini.read_string("[egress]\nproxy = tools/egress_proxy.py\n")
        saved = core.PROJECT
        core.PROJECT = self.root
        self.addCleanup(setattr, core, "PROJECT", saved)

    def name(self, proxy: str) -> None:
        self.ini["egress"]["proxy"] = proxy

    def test_a_regular_file_in_the_project_is_the_proxy_and_unset_is_none(self) -> None:
        here = self.root / "tools" / "egress_proxy.py"
        for proxy in ("tools/egress_proxy.py", "./tools//egress_proxy.py", str(here)):
            with self.subTest(proxy=proxy):
                self.name(proxy)
                self.assertEqual(core.egress_proxy_file(self.ini), here)
        for proxy in ("", ".", "tools", "tools/missing.py"):
            with self.subTest(proxy=proxy):
                self.name(proxy)
                self.assertIsNone(core.egress_proxy_file(self.ini))

    def test_nothing_outside_the_project_is_the_proxy(self) -> None:
        # The setup copies the proxy into this project; a file elsewhere, also through .. or an alias, is refused.
        (self.root.parent / "alias").symlink_to(self.root)
        alias = self.root.parent / "alias" / "tools" / "egress_proxy.py"
        for proxy in (str(self.elsewhere / "egress_proxy.py"), "../elsewhere/egress_proxy.py",
                      "tools/../../elsewhere/egress_proxy.py", str(alias), f"/{self.root}/tools/egress_proxy.py",
                      f"{self.elsewhere}/../{self.root.name}/tools/egress_proxy.py"):
            with self.subTest(proxy=proxy):
                self.name(proxy)
                self.assertIsNone(core.egress_proxy_file(self.ini))

    def test_no_link_is_followed_on_the_way(self) -> None:
        (self.root / "tools" / "linked.py").symlink_to(self.elsewhere / "egress_proxy.py")
        (self.root / "linked").symlink_to(self.elsewhere)
        (self.root / "itself").symlink_to(self.root)
        (self.root / "tools" / "loop").symlink_to(self.root / "tools" / "loop")
        (self.root.parent / "out").symlink_to(self.root / "linked")
        for proxy in ("tools/linked.py", "linked/egress_proxy.py", "itself/tools/egress_proxy.py",
                      str(self.root / "linked" / "egress_proxy.py"), "linked/../tools/egress_proxy.py",
                      "tools/loop/egress_proxy.py", str(self.root.parent / "out" / "egress_proxy.py")):
            with self.subTest(proxy=proxy):
                self.name(proxy)
                self.assertIsNone(core.egress_proxy_file(self.ini))

    def test_the_prefix_build_gets_no_network_through_a_linked_proxy(self) -> None:
        (self.root / "tools" / "linked.py").symlink_to(self.elsewhere / "egress_proxy.py")
        self.name("tools/linked.py")
        with tempfile.TemporaryDirectory() as stage:
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertIsNone(bwrap.build_proxy(self.ini, [], Path(stage)))
            self.assertFalse((Path(stage) / "ctl" / bwrap.PROGRAM).exists(), "no proxy program staged")
        self.assertIn("[egress] proxy tools/linked.py is not a regular file", err.getvalue())


class Upstream(http.server.ThreadingHTTPServer):
    """The listed host: a server on this computer's loopback, which only the proxy's sandbox can reach."""

    def __init__(self) -> None:
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                data = BODY.encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args) -> None:
                pass

        super().__init__(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()


def mounts(mountinfo: Path) -> list[tuple[str, str, str]]:
    """(device, root, mount point) of each mount in a /proc/<pid>/mountinfo, the kernel's octal escapes undone."""
    found = []
    for record in mountinfo.read_bytes().split(b"\n"):  # only LF ends a record: the kernel escapes it, not U+2028
        if not record:
            continue
        line = record.decode("utf-8", errors="surrogateescape")
        fields = [re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), f) for f in line.split(" ")[2:5]]
        found.append((fields[0], fields[1], fields[2]))
    return found


def ctl_source(path: str) -> tuple[str, str]:
    """(device, root) a bind mount of `path` shows in mountinfo, from the mount that holds it here (the last of the
    longest mount points over it): the same whether `path` still exists or not."""
    path = os.path.realpath(path)
    device, root, longest = "", "", ""
    for dev, mount_root, point in mounts(Path("/proc/self/mountinfo")):
        if (path == point or path.startswith(point.rstrip("/") + "/")) and len(point) >= len(longest):
            device, root, longest = dev, mount_root, point
    return device, os.path.normpath(os.path.join(root, os.path.relpath(path, longest)))


def cmdline_shown(proc: subprocess.Popen, argv: list[str], wait: float) -> str:
    """Poll /proc/<pid>/cmdline until it holds `argv`: "" once it does, else why not (the process ended, or `wait`
    seconds went by). Popen returns before the kernel set the child's argv, so it can be empty right after it."""
    want = b"".join(os.fsencode(arg) + b"\0" for arg in argv)
    deadline = time.monotonic() + wait
    seen = b""
    while proc.poll() is None and time.monotonic() < deadline:
        with contextlib.suppress(OSError):
            seen = Path(f"/proc/{proc.pid}/cmdline").read_bytes()
        if seen == want:
            return ""
        time.sleep(0.01)
    return (f"stand-in {proc.pid} never showed its command line {want!r} in /proc within {wait:g} s "
            f"(exit code {proc.poll()}, last seen {seen!r})")


class EgressProject:
    """A project with network = egress, the faked proxy, a listed upstream and the bwrap recorder."""

    def setUp(self) -> None:
        self.upstream = Upstream()
        self.addCleanup(self.upstream.server_close)
        self.addCleanup(self.upstream.shutdown)
        # An abstract socket of this computer: a bot in its own network namespace must not reach it.
        self.abstract_name = f"wouf-test-{uuid.uuid4().hex}"
        self.abstract = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.abstract.bind("\0" + self.abstract_name)
        self.abstract.listen(1)
        self.addCleanup(self.abstract.close)
        self.p = bwrap_project("egress")
        self.addCleanup(self.p.close)
        self.p.store_secret("ALPHA_KEY", KEY)
        proxy = self.p.root / "tools" / "egress_proxy.py"
        proxy.parent.mkdir()
        source = PROXY.read_text(encoding="utf-8")
        main = '\nif __name__ == "__main__":'
        self.assertEqual(source.count(main), 1)
        patch = FAKE_RESOLVER.format(listed=LISTED, address=ADDRESS, port=self.upstream.server_address[1])
        proxy.write_text(source.replace(main, "\n" + patch + main))
        with self.p.config.open("a") as handle:
            handle.write(f"\n[egress]\nproxy = tools/egress_proxy.py\nallow = {LISTED}\n")
        self.env = self.p.root / ".agents" / "team" / "env"
        (self.env / "worker" / "box").mkdir(parents=True)
        (self.env / "worker" / "box" / "fake-cli.sh").write_text(NET_CLI)
        self.stage = self.env / "worker" / "tasks" / "T-1"
        self.sock = self.stage / "ctl" / "egress.sock"
        self.calls = Path(self.p.tmp.name) / "bwrap-calls"
        recorder = self.p.bin / "bwrap"
        recorder.write_text(f"#!{sys.executable}\nimport json, os, sys\n"
                            f"with open({str(self.calls)!r}, 'a') as f:\n"
                            "    f.write(json.dumps({'argv': sys.argv[1:], 'env': dict(os.environ)}) + '\\n')\n"
                            f"os.execv({REAL!r}, [{REAL!r}, *sys.argv[1:]])\n")
        recorder.chmod(0o755)

    def brief(self, extra: str = "") -> Path:
        path = self.p.root / "brief-egress.md"
        path.write_text(f"Objective: reach the network\nPort: {self.upstream.server_address[1]}\n"
                        f"Abstract: {self.abstract_name}\n{extra}")
        return path

    def short(self) -> None:
        self.p.set("timeout_minutes = 30", "timeout_minutes = 0.05")

    def proxies(self) -> list[int]:
        """The processes that still run the proxy of this stage: its sandbox's command line names its ctl/; the
        proxy's names its socket inside, the same path in every bot's sandbox, so it counts only when its /run/wouf
        is this stage's ctl/ (mounts_ctl), whatever its parent is now, a leaked one included; another bot's proxy has
        its own ctl/ there. ctl/ may be gone: a login removes its stage when it ends (T-9b)."""
        found = []
        for entry in Path("/proc").iterdir():
            try:
                cmdline = (entry / "cmdline").read_bytes()
                ours = (str(self.sock.parent).encode() + b"\0/run/wouf\0" in cmdline
                        or b"--unix\0/run/wouf/egress.sock\0" in cmdline and self.mounts_ctl(entry))
            except OSError:
                continue
            if entry.name.isdigit() and ours:
                found.append(int(entry.name))
        return found

    def mounts_ctl(self, entry: Path) -> bool:
        """Whether /run/wouf of the process `entry` is this stage's ctl/: the same directory (device and inode)
        while ctl/ exists; else, or when ctl/ was made anew, its /run/wouf mount in /proc/<pid>/mountinfo has the
        device and the root (the place in that file system) that ctl/ has here, with `//deleted` once removed."""
        with contextlib.suppress(FileNotFoundError):
            if os.path.samestat(os.stat(entry / "root" / "run" / "wouf"), os.stat(self.sock.parent)):
                return True
        device, root = ctl_source(str(self.sock.parent))
        return any(mount[:2] in ((device, root), (device, root + "//deleted")) and mount[2] == "/run/wouf"
                   for mount in mounts(entry / "mountinfo"))

    def assert_nothing_left(self, wait: float = 5 * TIME_FACTOR) -> None:
        """No proxy process and no socket of this stage remain, waiting up to `wait` seconds for a proxy that is
        still exiting (a loaded host is slow to reap it); a leaked proxy never exits, so any wait still catches it."""
        deadline = time.monotonic() + wait
        while (self.proxies() or os.path.lexists(self.sock)) and time.monotonic() < deadline:
            time.sleep(0.2)
        self.assertEqual(self.proxies(), [], "no proxy process remains")
        self.assertFalse(os.path.lexists(self.sock), "no socket remains")

    def recorded(self) -> tuple[list[dict], list[dict]]:
        """The recorded bwrap calls: the proxy's (it shares the network) and the bot's."""
        calls = [json.loads(line) for line in self.calls.read_text().splitlines()]
        return ([c for c in calls if "--share-net" in c["argv"]], [c for c in calls if "/bot" in c["argv"]])


class ForeignProxyTest(EgressProject, unittest.TestCase):
    """No bubblewrap needed: proxies() counts this stage's processes only, not another bot's proxy on this computer
    (its command line holds the same socket path inside, T-9)."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.sock = Path(tmp.name) / "tasks" / "T-1" / "ctl" / "egress.sock"
        self.sock.parent.mkdir(parents=True)

    def start(self, *args: str) -> int:
        """A harmless process of this test with `args` on its command line, stopped at the end whatever happens.
        Returns once /proc/<pid>/cmdline holds them: Popen returns when the child's exec began, before the kernel
        set its argv, so right after it the command line may still be empty (seen under load) and proxies() miss it."""
        argv = [sys.executable, "-c", "import time; time.sleep(60)", *args]
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        problem = cmdline_shown(proc, argv, 10 * TIME_FACTOR)
        if problem:
            self.fail(problem)
        return proc.pid

    def test_another_bots_proxy_is_not_this_stages(self) -> None:
        self.start("--unix", "/run/wouf/egress.sock")
        own = self.start("--bind", str(self.sock.parent), "/run/wouf")
        self.assertEqual(self.proxies(), [own], "only the sandbox naming this stage's ctl/ counts")

    def test_a_stage_whose_ctl_is_gone_lists_without_raising_and_no_foreign_proxy(self) -> None:
        self.sock.parent.rmdir()  # a login removes its stage when it ends (T-9b)
        self.start("--unix", "/run/wouf/egress.sock")
        self.assertEqual(self.proxies(), [], "nothing of this stage runs, another bot's proxy is not this stage's")
        own = self.start("--bind", str(self.sock.parent), "/run/wouf")
        self.assertEqual(self.proxies(), [own], "the sandbox naming this stage's ctl/ still counts")

    def test_a_proxy_whose_run_wouf_is_this_stages_removed_ctl_still_counts(self) -> None:
        device, root = ctl_source(str(self.sock.parent))
        self.sock.parent.rmdir()
        self.assertEqual(ctl_source(str(self.sock.parent)), (device, root), "the same once ctl/ is gone")
        entry = Path(tempfile.mkdtemp(dir=self.sock.parent.parent))  # a stand-in /proc/<pid>, no root/ in it
        other = os.path.join(os.path.dirname(os.path.dirname(root)), "T-2", "ctl")
        for source, ours in (((device, root + "//deleted"), True), ((device, root), True),
                             ((device, other + "//deleted"), False), (("0:0", root + "//deleted"), False)):
            line = f"1 2 {source[0]} {source[1].replace(' ', chr(92) + '040')} /run/wouf rw - tmpfs tmpfs rw\n"
            (entry / "mountinfo").write_text(f"9 1 {device} / /proc rw - proc proc rw\n" + line)
            self.assertIs(self.mounts_ctl(entry), ours, line)

    def test_a_mount_root_with_a_unicode_line_separator_is_one_record(self) -> None:
        device, root = ctl_source(str(self.sock.parent))
        self.sock.parent.rmdir()
        entry = Path(tempfile.mkdtemp(dir=self.sock.parent.parent))  # a stand-in /proc/<pid>
        odd = "/x\u2028y\x85z\x0bw\x1cv\ru"  # mountinfo escapes only space, tab, LF and backslash
        (entry / "mountinfo").write_bytes(f"7 1 {device} {odd} /odd rw - tmpfs tmpfs rw\n"
                                          f"8 1 {device} {root}//deleted /run/wouf rw - tmpfs tmpfs rw\n".encode())
        want = [(device, odd, "/odd"), (device, root + "//deleted", "/run/wouf")]
        self.assertEqual(mounts(entry / "mountinfo"), want, "one record per LF, nothing else splits one")
        self.assertIs(self.mounts_ctl(entry), True, "a record split on U+2028 must not raise or hide the mount")


@unittest.skipUnless(USABLE, "bwrap is not installed or cannot start a sandbox here (user namespaces)")
class BwrapEgressTest(EgressProject, unittest.TestCase):
    """Real runs in bubblewrap with network = egress, through bin/team."""

    def test_the_bot_reaches_its_list_through_the_proxy_and_nothing_else(self) -> None:
        result = self.p.team("run", "worker", "T-1", "--brief", str(self.brief()))
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        net = dict(line.split(": ", 1) for line in (self.stage / "out" / "net.txt").read_text().splitlines()
                   if ": " in line)
        self.assertEqual(net.get("listed"), f"200 {BODY}", net)
        self.assertEqual(net.get("unlisted"), "refused 403", net)
        self.assertEqual(net.get("ip-proxy"), "refused 403", net)
        self.assertEqual(net.get("key-host"), "refused 403", net)
        for unreachable in ("ip-direct", "host-loopback", "abstract"):
            self.assertTrue(net.get(unreachable, "").startswith("failed"), (unreachable, net))
        self.assertEqual(net.get("dns"), "failed", net)
        self.assertEqual(net.get("inside"), "200 inside-body", "loopback in the sandbox is reached directly")
        seen = (self.stage / "out" / "proxy-env.txt").read_text()
        for name in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
            self.assertIn(f"{name}=http://127.0.0.1:3128\n", seen)
        for name in ("NO_PROXY", "no_proxy"):
            self.assertIn(f"{name}=localhost,127.0.0.1,::1\n", seen)
        # The proxy's log comes back masked: the host the bot built from its key shows as ***.
        log = (self.stage / "egress.log").read_text()
        self.assertIn(f"host={LISTED} port=80 result=allowed", log)
        self.assertIn(f"host={UNLISTED} port=80 result=refused reason=not-allowed", log)
        self.assertIn("host=***.example", log)
        self.assertNotIn(KEY, log + result.stdout + result.stderr)
        self.assertFalse((self.stage / "egress" / "proxy.log").exists(), "the raw log is removed")
        self.assertEqual(json.loads((self.stage / "run.json").read_text())["egress"]["private"], [])
        self.assert_nothing_left()

    def test_a_private_pair_is_in_run_json_and_reaches_the_proxy(self) -> None:
        # T-0132: run.json holds [egress] private under egress.private in bwrap mode as in container mode.
        pairs = ["127.0.0.1:11434", "[::1]:8080"]
        with self.p.config.open("a") as handle:
            handle.write(f"private = {', '.join(pairs)}\n")
        result = self.p.team("run", "worker", "T-1", "--brief", str(self.brief()))
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn(f"private host:port of this run (fake): {' '.join(pairs)}", result.stderr)
        spec = json.loads((self.stage / "run.json").read_text())
        self.assertEqual(spec["egress"]["private"], pairs)
        self.assertEqual(spec["bwrap_egress"]["private"], pairs)
        argv = self.recorded()[0][0]["argv"]
        self.assertEqual([argv[i + 1] for i, a in enumerate(argv) if a == "--private"], pairs)
        self.assert_nothing_left()

    def test_the_proxy_gets_no_key_and_only_the_network(self) -> None:
        result = self.p.team("run", "worker", "T-1", "--brief", str(self.brief()))
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        proxies, bots = self.recorded()
        self.assertEqual((len(proxies), len(bots)), (1, 1), self.calls.read_text())
        argv, env = proxies[0]["argv"], proxies[0]["env"]
        self.assertNotIn(KEY, json.dumps(proxies))
        self.assertEqual([k for k in env if k != "LC_CTYPE"], [])  # LC_CTYPE: the recorder's Python
        self.assertIn("--clearenv", argv)
        self.assertNotIn("--share-net", bots[0]["argv"])
        unix = argv.index("--unix")
        self.assertEqual(argv[unix + 1], "/run/wouf/egress.sock", "the socket's path inside, not the host's")
        binds = [(argv[i], argv[i + 1], argv[i + 2]) for i in range(len(argv) - 2)
                 if argv[i] in ("--bind", "--ro-bind")]
        ctl = str(self.sock.parent)
        self.assertEqual([b for b in binds if b[0] == "--bind"], [("--bind", ctl, "/run/wouf")],
                         "only the socket's folder is writable")
        self.assertIn(("--ro-bind", f"{ctl}/egress_proxy.py", "/run/wouf/egress_proxy.py"), binds)
        if os.path.isdir("/usr") and not os.path.islink("/usr"):
            self.assertIn(("--ro-bind", "/usr", "/usr"), binds)
        # Inside, what the proxy itself saw: no key, no WOUF_MASK; its PATH and what sh and Python set themselves.
        names = [line.split(": ", 1)[1].split() for line in (self.stage / "egress.log").read_text().splitlines()
                 if line.startswith("proxy-env: ")]
        self.assertEqual(len(names), 1, names)
        self.assertIn("PATH", names[0])
        self.assertEqual(sorted(set(names[0]) - {"PATH", "PWD", "OLDPWD", "SHLVL", "_", "LC_CTYPE"}), [])

    def test_a_timeout_leaves_no_proxy_and_no_socket(self) -> None:
        self.short()
        result = self.p.team("run", "worker", "T-1", "--brief", str(self.brief("SLEEP\n")))
        self.assertEqual(result.returncode, 124, result.stderr + result.stdout)
        self.assertIn("proxy-env: ", (self.stage / "egress.log").read_text())
        self.assert_nothing_left()

    def test_a_killed_supervisor_leaves_no_proxy_and_no_socket(self) -> None:
        result = self.p.team("run", "worker", "T-1", "--brief", str(self.brief("SLEEP\n")), "--detach")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and not (self.env / "worker" / "box" / "working").exists():
            time.sleep(0.2)  # until the bot works, behind its running proxy
        self.assertTrue(os.path.lexists(self.sock) and self.proxies(), "the proxy runs while the bot works")
        pid = json.loads((self.stage / "result.json").read_text())["pid"]
        os.kill(pid, signal.SIGKILL)
        self.assert_nothing_left(wait=30)


@unittest.skipUnless(USABLE, "bwrap is not installed or cannot start a sandbox here (user namespaces)")
class LongStagePathTest(EgressProject, unittest.TestCase):
    """A TMPDIR of 120 characters: the stage's socket path is longer than AF_UNIX allows (108 bytes), and the
    proxy still listens, since it binds its socket at /run/wouf/egress.sock in its sandbox."""

    def setUp(self) -> None:
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        long = Path(base.name) / ("d" * (120 - len(base.name) - 1))
        long.mkdir()
        self.assertEqual(len(str(long)), 120)
        saved, tempfile.tempdir = tempfile.tempdir, str(long)
        try:
            super().setUp()
        finally:
            tempfile.tempdir = saved

    def test_an_egress_run_and_a_prefix_build_work_with_a_long_stage_path(self) -> None:
        self.assertGreater(len(str(self.sock)), 108)
        result = self.p.team("run", "worker", "T-1", "--brief", str(self.brief()))
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        net = (self.stage / "out" / "net.txt").read_text()
        self.assertIn(f"listed: 200 {BODY}\n", net)
        self.assertIn("unlisted: refused 403\n", net)
        self.assert_nothing_left()
        build = self.env / "_prefix" / "build" / "ctl" / "egress.sock"
        self.assertGreater(len(str(build)), 108)
        (self.p.root / ".agents" / "team" / "provision.sh").write_text(
            "python3 -c \"import urllib.request; open('/opt/wouf/listed.txt', 'w').write("
            "urllib.request.urlopen('http://listed.example/', timeout=15).read().decode())\"\n")
        built = self.p.team("image")
        self.assertEqual(built.returncode, 0, built.stderr + built.stdout)
        self.assertEqual((self.env / "_prefix" / "opt" / "listed.txt").read_text(), BODY)
        self.assertFalse(os.path.lexists(build), "no socket remains")


# A runner signed in with auth = login: the login reaches the network only through the egress proxy, and of it only
# the runner's own hosts ([egress] needs.<runner>), never [egress] allow (T-4: a device login had no network at all).
NET_LOGIN = """#!/bin/sh
mkdir -p "$HOME/.fake" && echo signed-in > "$HOME/.fake/auth.json"
python3 - > /bot/login-net.txt 2>&1 <<'EOF'
import os, urllib.request
def fetch(url):
    try:
        with urllib.request.urlopen(url, timeout=15) as reply:
            return f"{reply.status} {reply.read().decode()[:60].strip()}"
    except urllib.error.HTTPError as error:
        return f"refused {error.code}"
    except Exception as error:
        return f"failed {type(error).__name__}"
print("listed:", fetch("http://listed.example/"))
print("allow-only:", fetch("http://allowonly.example/"))
print("unlisted:", fetch("http://unlisted.example/"))
print("proxy:", os.environ.get("HTTPS_PROXY", "none"))
EOF
"""
NET_LOGIN_RUNNER = ("light =\nauth = login\nlogin = sh /bot/fake-login.sh\n"
                    "login_check = test -s \"$HOME/.fake/auth.json\"\n")


@unittest.skipUnless(USABLE, "bwrap is not installed or cannot start a sandbox here (user namespaces)")
class BwrapLoginEgressTest(EgressProject, unittest.TestCase):
    """team bot login in bwrap mode: the person's interactive login, its network the proxy's alone."""

    def setUp(self) -> None:
        super().setUp()
        self.p.set("light =\nauth = ALPHA_KEY\n", NET_LOGIN_RUNNER)
        self.p.set(f"allow = {LISTED}\n", f"allow = allowonly.example\nneeds.fake = {LISTED}\n")
        (self.env / "worker" / "box" / "fake-login.sh").write_text(NET_LOGIN)

    def login(self) -> tuple[subprocess.CompletedProcess, str]:
        """team bot login worker on a terminal of its own, as a person runs it; (result, what the terminal showed)."""
        master, slave = os.openpty()
        try:
            done = subprocess.run([sys.executable, str(self.p.root / ".agents" / "bin" / "team"), "bot", "login",
                                   "worker"], env=self.p.env, cwd=self.p.root, stdin=slave, stdout=slave,
                                  stderr=subprocess.PIPE, text=True, timeout=300)
        finally:
            os.close(slave)
        shown = b""
        try:
            while True:
                chunk = os.read(master, 4096)
                if not chunk:
                    break
                shown += chunk
        except OSError:
            pass
        os.close(master)
        return done, shown.decode(errors="replace")

    def net(self) -> dict:
        text = (self.env / "worker" / "box" / "login-net.txt").read_text()
        return dict(line.split(": ", 1) for line in text.splitlines() if ": " in line)

    def test_the_login_reaches_the_runners_hosts_through_the_proxy_and_nothing_else(self) -> None:
        done, shown = self.login()
        self.assertEqual(done.returncode, 0, done.stderr + shown)
        self.assertIn("login done", shown)
        self.assertIn(f"the login of worker reaches: {LISTED}", done.stderr)
        net = self.net()
        self.assertEqual(net.get("listed"), f"200 {BODY}", net)
        self.assertEqual(net.get("allow-only"), "refused 403", "[egress] allow is the runs' list, not the login's")
        self.assertEqual(net.get("unlisted"), "refused 403", net)
        self.assertEqual(net.get("proxy"), "http://127.0.0.1:3128", net)
        log = (self.env / "worker" / "logs" / "login-egress.log").read_text()
        self.assertIn(f"host={LISTED} port=80 result=allowed", log)
        self.assertIn("host=allowonly.example port=80 result=refused reason=not-allowed", log)
        proxies, boxes = self.recorded()
        self.assertEqual(len(proxies), 1, proxies)
        self.assertEqual(len(boxes), 2, "the login and its check")
        for call in boxes:
            self.assertNotIn("--share-net", call["argv"], "the box never shares this computer's network")
        login, check = boxes
        at = login["argv"].index("/run/wouf")
        self.assertEqual(login["argv"][at - 2], "--ro-bind", "ctl/ read-only")
        self.assertNotIn("/run/wouf", check["argv"], "the check has no network")
        self.sock = Path(login["argv"][at - 1]) / "egress.sock"  # the login's own stage, a temporary folder
        self.assert_nothing_left()
        self.assertFalse(self.sock.parent.exists(), "the login's stage is removed")

    def test_a_proxy_named_as_a_link_gives_the_login_no_network(self) -> None:
        tools = self.p.root / "tools"
        (tools / "egress_proxy.py").rename(tools / "real_proxy.py")
        (tools / "egress_proxy.py").symlink_to("real_proxy.py")
        done, shown = self.login()
        self.assertEqual(done.returncode, 0, done.stderr + shown)
        self.assertIn("[egress] proxy tools/egress_proxy.py is not a regular file", done.stderr)
        self.assertTrue(self.net().get("listed", "").startswith("failed"), self.net())
        proxies, _ = self.recorded()
        self.assertEqual(proxies, [], "no proxy started")

    def test_without_the_proxy_the_login_has_no_network_and_says_so(self) -> None:
        # An empty name is the pack's own file since T-60; a login is without a proxy only where the file is refused.
        self.p.set("proxy = tools/egress_proxy.py\n", "proxy = tools/none.py\n")
        done, shown = self.login()
        self.assertEqual(done.returncode, 0, done.stderr + shown)
        self.assertIn("[egress] proxy tools/none.py is not a regular file in this project: the login of worker has "
                      "no network", done.stderr)
        net = self.net()
        self.assertTrue(net.get("listed", "").startswith("failed"), net)
        self.assertEqual(net.get("proxy"), "none", net)
        _, boxes = self.recorded()
        self.assertTrue(all("--share-net" not in call["argv"] for call in boxes))



# ---------------------------------------------------------------- [egress] keys = proxy (KEY-PROXY.md step 4)

OPENSSL = shutil.which("openssl")
# The routed model key: stored as ALPHA_KEY, an obvious dummy; the bot must only ever see wouf-dummy-<nonce>.
ROUTED = "dummy-routed-model-key-6619"
MODEL_HOST, MODEL_BODY = "api.model.example", "upstream-model-body-5531"
# Into the project's copy of key_proxy.py before its main, never passed by team: step 1's test seam. The route's
# host becomes the local TLS upstream, a --private pair allows exactly it, and --ca-file names the test CA, which the
# copy carries as text and writes into its own sandbox's private /tmp. It also says, from inside, which variables it
# has (names only, from /proc/self/environ) and what its stdin is.
KEY_SEAM = """
with open("/proc/self/environ", "rb") as _handle:
    _names = sorted(_entry.split(b"=", 1)[0].decode() for _entry in _handle.read().split(b"\\0") if _entry)
print("key-proxy-environ: " + " ".join(_names), file=sys.stderr, flush=True)
print("key-proxy-stdin: " + os.readlink("/proc/self/fd/0").split(":", 1)[0], file=sys.stderr, flush=True)
_ca_file = "/tmp/wouf-test-ca.pem"
with open(_ca_file, "w", encoding="ascii") as _handle:
    _handle.write({ca!r})
sys.argv = [_arg.replace("={host},", "={upstream},") for _arg in sys.argv]
sys.argv += ["--private", {upstream!r}, "--ca-file", _ca_file]

"""
# Into the project's copy of key_proxy.py after KEY_SEAM (T-27): a wedged key proxy, which once it listens ignores
# the EOF of its stdin and TERM, so that only a kill from outside ends it.
WEDGE = """
def wait_for_eof(stream):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    threading.Event().wait()

"""
# The bot: what it got and what its model calls answer, one line each into out/net.txt; with SLEEP in the brief it
# waits first. Its key variable is the route's dummy (ALPHA_KEY), its base URL MODEL_BASE_URL.
KEY_CLI = r"""#!/bin/sh
env | grep -i '_proxy=' | sort > out/proxy-env.txt
case "$ALPHA_KEY" in wouf-dummy-*) k=dummy ;; "") k=none ;; *) k=other ;; esac
echo "key: $k" >> out/net.txt
echo "base: ${MODEL_BASE_URL:-none}" >> out/net.txt
s=none; if [ -S /run/wouf/key.sock ]; then s=$(stat -c %a /run/wouf/key.sock); fi
echo "sock: $s" >> out/net.txt
if grep -q SLEEP in/BRIEF.md; then : > /bot/working; sleep 60; fi
python3 - "$(sed -n 's/^Prefix: //p' in/BRIEF.md)" >> out/net.txt 2>&1 <<'EOF'
import os, sys, urllib.error, urllib.request
def call(url, data=b'{"model": "test"}'):
    headers = {"content-type": "application/json", "x-api-key": os.environ.get("ALPHA_KEY", "")}
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as reply:
            return f"{reply.status} {reply.read().decode()[:60].strip()}"
    except urllib.error.HTTPError as error:
        return f"refused {error.code}"
    except Exception as error:
        return f"failed {type(error).__name__}"
base = os.environ.get("MODEL_BASE_URL") or "http://127.0.0.1:8080" + sys.argv[1]
print("model:", call(base + "/v1/messages"))
print("again:", call(base + "/v1/messages"))
print("direct:", call("http://api.model.example/v1/messages", None))  # a GET: :3128 takes no POST
EOF
echo "WOUF Worker · T-1 · ready-for-review"
"""
# Main's start of the egress proxy and its relay, as they were before step 4: with the switch off they stay so.
MAIN_LIFELINE = ('exec 3<&0\npython3 -I "$0" "$@" </dev/null 3<&- & p=$!\n'
                 '( cat <&3 >/dev/null; kill -TERM "$p" 2>/dev/null ) &\nexec 3<&-\nwait "$p"\n')
MAIN_RELAY = ("python3 -I /run/wouf/egress_proxy.py --relay /run/wouf/egress.sock --bind 127.0.0.1 --port 3128 "
              "</dev/null >/dev/null 2>&1 &\n"
              "i=0; while [ $i -lt 100 ] && ! grep -q ':0C38 00000000:0000 0A' /proc/net/tcp; "
              "do i=$((i+1)); sleep 0.1; done\n")
# Runs a routed run as team run and its supervisor do, in this one process, and makes it abort after the key proxy
# started: "refusal" with an egress proxy copy that never listens, "error" with the bot's sandbox failing to start.
# It writes what happened, then holds the supervisor's process until its stdin ends: what the abort left is looked at
# while that process lives, so its end (which closes every pipe) does not stand in for the clean-up.
ABORT_DRIVER = r"""
import io, json, os, subprocess, sys
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
team_file, out, case, *args = sys.argv[1:]
loader = SourceFileLoader("team_cli", team_file)
team = module_from_spec(spec_from_loader("team_cli", loader))
loader.exec_module(team)
team.registry()
core, run, keyroute, bwrap = (sys.modules["teamlib." + name] for name in ("core", "run", "keyroute", "bwrap"))
real = subprocess.Popen


class Popen(real):
    def __init__(self, argv, *rest, **kwargs):
        if case == "error" and "/bot" in argv and len(bwrap.PROXY) >= 2:  # both proxies run: the bot's start fails
            raise OSError("the bot's sandbox did not start (a test)")
        super().__init__(argv, *rest, **kwargs)


subprocess.Popen = Popen
core.register_stored()
result = {}
try:
    spec, secrets = run.prepare(core.config(), run.parse_run(args))
    sys.stdin = io.StringIO(keyroute.pipe(spec, secrets))
    result["code"] = run.supervise(spec["member"], spec["task"])
except SystemExit as stop:
    result["exit"] = stop.code
except Exception as error:
    result["error"] = type(error).__name__
with open(out + ".part", "w") as handle:
    json.dump(result, handle)
os.replace(out + ".part", out)
sys.__stdin__.read()
"""


def tls_files(folder: Path) -> tuple[Path, Path, Path]:
    """(CA, leaf certificate, leaf key) made with the openssl CLI: the leaf for 127.0.0.1, signed by the CA."""
    def openssl(*args: str) -> None:
        subprocess.run([OPENSSL, *args], cwd=folder, check=True, capture_output=True, timeout=60)
    curve = ("-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes")
    openssl("req", "-x509", *curve, "-keyout", "ca.key", "-out", "ca.pem", "-days", "2", "-subj",
            "/CN=key proxy test CA", "-addext", "basicConstraints=critical,CA:TRUE",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    (folder / "leaf.ext").write_text("subjectAltName=IP:127.0.0.1\nbasicConstraints=critical,CA:FALSE\n"
                                     "keyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\n")
    openssl("req", "-new", *curve, "-keyout", "leaf.key", "-out", "leaf.csr", "-subj", "/CN=127.0.0.1")
    openssl("x509", "-req", "-in", "leaf.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-set_serial", "7", "-days", "2",
            "-extfile", "leaf.ext", "-out", "leaf.pem")
    return folder / "ca.pem", folder / "leaf.pem", folder / "leaf.key"


class ModelUpstream(http.server.ThreadingHTTPServer):
    """The route's model API: TLS on this computer's loopback with the test CA's leaf, which only the key proxy's
    sandbox can reach. It records each request's path, its x-api-key and any Authorization."""

    def __init__(self, leaf: Path, key: Path) -> None:
        self.requests: list[dict] = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.server.requests.append({"path": self.path, "key": self.headers.get("x-api-key"),
                                             "authorization": self.headers.get("authorization")})
                data = MODEL_BODY.encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args) -> None:
                pass

        super().__init__(("127.0.0.1", 0), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(leaf), str(key))
        self.socket = context.wrap_socket(self.socket, server_side=True)
        threading.Thread(target=self.serve_forever, daemon=True).start()


@unittest.skipUnless(USABLE and OPENSSL, "bwrap cannot start a sandbox here, or no openssl CLI for the test CA")
class BwrapKeyProxyTest(EgressProject, unittest.TestCase):
    """[egress] keys = proxy in bwrap mode, through bin/team: the routed key only in a second proxy sandbox running
    the project's key_proxy.py (its keys on stdin, its socket ctl/key.sock), the bot with the dummy and a relay on
    127.0.0.1:8080; with the switch off, main's run."""

    def setUp(self) -> None:
        super().setUp()
        tls = Path(tempfile.mkdtemp(prefix="key-proxy-tls-"))
        self.addCleanup(shutil.rmtree, tls, True)
        ca, leaf, key = tls_files(tls)
        self.model = ModelUpstream(leaf, key)
        self.addCleanup(self.model.server_close)
        self.addCleanup(self.model.shutdown)
        upstream = f"127.0.0.1:{self.model.server_address[1]}"
        # Unique to this test: the key proxy's command line names it, so its processes are told from other runs'.
        self.prefix = f"/model-{uuid.uuid4().hex[:12]}"
        source = KEY_PROXY.read_text(encoding="utf-8")
        main = '\nif __name__ == "__main__":'
        self.assertEqual(source.count(main), 1)
        seam = KEY_SEAM.format(ca=ca.read_text(), host=MODEL_HOST, upstream=upstream)
        (self.p.root / "tools" / "key_proxy.py").write_text(source.replace(main, "\n" + seam + main))
        self.p.store_secret("ALPHA_KEY", ROUTED)
        route = (f"prefix={self.prefix} host={MODEL_HOST} header=x-api-key key=ALPHA_KEY dummy=ALPHA_KEY "
                 "base_url=MODEL_BASE_URL paths=/v1/messages")
        self.p.set("[runner.fake]\n", f"[runner.fake]\nkey_route = {route}\n")
        with self.p.config.open("a") as handle:
            handle.write("key_proxy = tools/key_proxy.py\nkeys = proxy\n")
        (self.env / "worker" / "box" / "fake-cli.sh").write_text(KEY_CLI)
        (self.env / "worker" / "box-mode").write_text("proxy\n")  # a box made by hand: born with the switch on
        self.key_sock = self.stage / "ctl" / "key.sock"

    def brief(self, extra: str = "") -> Path:
        return super().brief(f"Prefix: {self.prefix}\n{extra}")

    def net(self) -> dict:
        return dict(line.split(": ", 1) for line in (self.stage / "out" / "net.txt").read_text().splitlines()
                    if ": " in line)

    def key_proxies(self) -> list[int]:
        """The processes of this test's key proxy: its sandbox names this stage's ctl/, the key proxy inside names
        this test's route prefix, a leaked one included."""
        found = []
        for entry in Path("/proc").iterdir():
            try:
                cmdline = (entry / "cmdline").read_bytes()
            except OSError:
                continue
            ours = (str(self.sock.parent).encode() + b"\0/run/wouf\0" in cmdline
                    or f"{self.prefix}={MODEL_HOST},".encode() in cmdline)
            if entry.name.isdigit() and b"/run/wouf/key_proxy.py\0" in cmdline and ours:
                found.append(int(entry.name))
        return found

    def assert_no_key_left(self, wait: float = 5 * TIME_FACTOR) -> None:
        """No key proxy process and no key.sock remain (waiting up to `wait` seconds), nor the egress proxy."""
        deadline = time.monotonic() + wait
        while (self.key_proxies() or os.path.lexists(self.key_sock)) and time.monotonic() < deadline:
            time.sleep(0.2)
        self.assertEqual(self.key_proxies(), [], "no key proxy process remains")
        self.assertFalse(os.path.lexists(self.key_sock), "no key.sock remains")
        self.assert_nothing_left(wait)

    def sandboxes(self) -> tuple[list[dict], list[dict], list[dict]]:
        """The recorded bwrap calls: the key proxy's, the egress proxy's and the bot's."""
        proxies, bots = self.recorded() if self.calls.exists() else ([], [])
        keys = [c for c in proxies if "/run/wouf/key_proxy.py" in c["argv"]]
        return keys, [c for c in proxies if c not in keys], bots

    def detached_working(self) -> int:
        """A run with SLEEP started detached, once its bot works: the supervisor's pid."""
        result = self.p.team("run", "worker", "T-1", "--brief", str(self.brief("SLEEP\n")), "--detach")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        deadline = time.monotonic() + 60 * TIME_FACTOR
        while time.monotonic() < deadline and not (self.env / "worker" / "box" / "working").exists():
            time.sleep(0.2)
        self.assertTrue((self.env / "worker" / "box" / "working").exists(), "the bot works")
        return json.loads((self.stage / "result.json").read_text())["pid"]

    def test_the_bot_reaches_the_model_route_with_a_dummy_and_the_upstream_sees_the_real_key(self) -> None:
        result = self.p.team("run", "worker", "T-1", "--brief", str(self.brief()))
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        net = self.net()
        self.assertEqual(net.get("key"), "dummy", net)
        self.assertEqual(net.get("base"), f"http://127.0.0.1:8080{self.prefix}", net)
        self.assertEqual(net.get("model"), f"200 {MODEL_BODY}", net)
        self.assertEqual(net.get("direct"), "refused 403", "the model host is not on :3128")
        self.assertEqual(self.model.requests, [{"path": "/v1/messages", "key": ROUTED, "authorization": None}] * 2)
        log = (self.stage / "key-proxy.log").read_text()
        self.assertIn("key-proxy: listening on unix:/run/wouf/key.sock, 1 routes, 1 private pairs, 1 added CA", log)
        self.assertFalse((self.stage / "egress" / "key-proxy.log").exists(), "the raw log is removed")
        keys, proxies, bots = self.sandboxes()
        self.assertEqual((len(keys), len(proxies), len(bots)), (1, 1, 1))
        argv = keys[0]["argv"]
        route = f"{self.prefix}={MODEL_HOST},x-api-key,ALPHA_KEY,/v1/messages"
        self.assertEqual(argv[argv.index("--key-unix"):], ["--key-unix", "/run/wouf/key.sock", "--route", route])
        self.assertNotIn("--private", argv, "team passes no test seam")
        self.assertNotIn("--ca-file", argv, "team passes no test seam")
        seen = [result.stdout, result.stderr, log, json.dumps(self.sandboxes()),
                *((self.stage / name).read_text() for name in ("egress.log", "run.json", "output.log")),
                *(path.read_text() for path in (self.stage / "out").rglob("*") if path.is_file())]
        self.assertFalse([text for text in seen if ROUTED in text], "the routed key nowhere the bot or a log has it")
        self.assert_no_key_left()

    def test_the_key_proxy_sandbox_has_the_key_on_stdin_and_no_variable(self) -> None:
        pid = self.detached_working()
        running = self.key_proxies()
        self.assertTrue(running, "the key proxy runs while the bot works")
        read = 0
        for process in running:
            try:
                environ = Path(f"/proc/{process}/environ").read_bytes()
            except OSError:  # the key proxy makes itself not dumpable: its own report below covers it
                continue
            read += 1
            self.assertNotIn(b"ALPHA_KEY", environ)
            self.assertNotIn(ROUTED.encode(), environ)
        self.assertGreater(read, 0, "the key proxy's sandbox was looked at from outside")
        raw = (self.stage / "egress" / "key-proxy.log").read_text()
        self.assertIn("key-proxy-stdin: pipe\n", raw, "its stdin is the supervisor's pipe")
        names = [line.split(": ", 1)[1].split() for line in raw.splitlines() if line.startswith("key-proxy-environ:")]
        self.assertEqual(len(names), 1, raw)
        self.assertIn("PATH", names[0])
        self.assertEqual(sorted(set(names[0]) - {"PATH", "PWD", "OLDPWD", "SHLVL", "_", "LC_CTYPE"}), [])
        keys, _, _ = self.sandboxes()
        self.assertEqual([k for k in keys[0]["env"] if k != "LC_CTYPE"], [], "bwrap is started with no variable")
        self.assertIn("--clearenv", keys[0]["argv"])
        self.assertNotIn(ROUTED, json.dumps(keys) + raw)
        os.kill(pid, signal.SIGKILL)
        self.assert_no_key_left(wait=30)

    def test_key_sock_is_0600_and_gone_after_the_run(self) -> None:
        result = self.p.team("run", "worker", "T-1", "--brief", str(self.brief()))
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(self.net().get("sock"), "600", "a socket of mode 0600 while the bot runs")
        self.assertFalse(os.path.lexists(self.key_sock))
        self.assert_no_key_left()

    def test_a_timeout_and_a_killed_supervisor_leave_no_proxy_holding_a_key(self) -> None:
        with self.subTest(end="timeout"):
            self.short()
            result = self.p.team("run", "worker", "T-1", "--brief", str(self.brief("SLEEP\n")))
            self.assertEqual(result.returncode, 124, result.stderr + result.stdout)
            self.assertIn("key-proxy: listening", (self.stage / "key-proxy.log").read_text())
            self.assert_no_key_left()
            self.p.set("timeout_minutes = 0.05", "timeout_minutes = 30")
        with self.subTest(end="killed supervisor"):
            (self.env / "worker" / "box" / "working").unlink(missing_ok=True)
            pid = self.detached_working()
            self.assertTrue(self.key_proxies() and os.path.lexists(self.key_sock), "the key proxy runs")
            os.kill(pid, signal.SIGKILL)
            self.assert_no_key_left(wait=30)

    def test_the_request_cap_reaches_the_key_proxy(self) -> None:
        with self.p.config.open("a") as handle:
            handle.write("\n[budget]\nrequests_per_run = 1\n")
        result = self.p.team("run", "worker", "T-1", "--brief", str(self.brief()))
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        argv = self.sandboxes()[0][0]["argv"]
        self.assertEqual(argv[argv.index("--max-requests"):][:2], ["--max-requests", "1"])
        net = self.net()
        self.assertEqual((net.get("model"), net.get("again")), (f"200 {MODEL_BODY}", "refused 429"), net)
        self.assertEqual(len(self.model.requests), 1, "the second request never reached the upstream")
        self.assertIn("key-proxy: request cap 1 reached", (self.stage / "key-proxy.log").read_text())
        self.assert_no_key_left()

    def test_the_login_proxy_is_unchanged(self) -> None:
        # team bot login with the switch on: BwrapLoginEgressTest's login, the egress proxy alone, no key proxy.
        self.p.set("light =\nauth = ALPHA_KEY\n", NET_LOGIN_RUNNER)
        self.p.set(f"allow = {LISTED}\n", f"allow = allowonly.example\nneeds.fake = {LISTED}\n")
        (self.env / "worker" / "box" / "fake-login.sh").write_text(NET_LOGIN)
        (self.env / "worker" / "box-mode").write_text("bot\n")  # a sign-in is a bot's: never on a proxy box (#247)
        done, shown = BwrapLoginEgressTest.login(self)
        self.assertEqual(done.returncode, 0, done.stderr + shown)
        self.assertIn("login done", shown)
        self.assertEqual(BwrapLoginEgressTest.net(self).get("listed"), f"200 {BODY}")
        proxies, boxes = self.recorded()
        self.assertEqual(len(proxies), 1, proxies)
        argv = proxies[0]["argv"]
        self.assertEqual(argv[argv.index("--"):argv.index("--unix")],
                         ["--", "sh", "-c", MAIN_LIFELINE, "/run/wouf/egress_proxy.py"])
        self.assertNotIn("key_proxy", json.dumps(proxies + boxes))
        self.assertEqual(self.key_proxies(), [])

    def test_no_proxy_names_the_key_proxy_address(self) -> None:
        # Claude Code sends an http:// base URL through HTTP_PROXY unless NO_PROXY names its host (T-24).
        result = self.p.team("run", "worker", "T-1", "--brief", str(self.brief()))
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        seen = dict(line.split("=", 1) for line in (self.stage / "out" / "proxy-env.txt").read_text().splitlines())
        for name in ("NO_PROXY", "no_proxy"):
            hosts = seen[name].split(",")
            self.assertIn("127.0.0.1", hosts, name)
            self.assertEqual([h for h in "localhost,127.0.0.1,::1".split(",") if h not in hosts], [], "today's stay")
        for name in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
            self.assertEqual(seen[name], "http://127.0.0.1:3128", name)
        self.assertEqual(self.net().get("model"), f"200 {MODEL_BODY}", "the base URL went to the relay, not :3128")
        self.assertNotIn("host=127.0.0.1 ", (self.stage / "egress.log").read_text())
        self.assert_no_key_left()

    def test_with_the_switch_off_a_bwrap_egress_run_is_unchanged(self) -> None:
        self.p.set("keys = proxy\n", "keys = bot\n")
        (self.env / "worker" / "box-mode").write_text("bot\n")  # a box of runs with the key in the bot (#247)
        result = self.p.team("run", "worker", "T-1", "--brief", str(self.brief()))
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        keys, proxies, bots = self.sandboxes()
        self.assertEqual((len(keys), len(proxies), len(bots)), (0, 1, 1))
        argv = proxies[0]["argv"]
        self.assertEqual(argv[argv.index("--"):], ["--", "sh", "-c", MAIN_LIFELINE, "/run/wouf/egress_proxy.py",
                                                   "--unix", "/run/wouf/egress.sock", "--allow", LISTED])
        self.assertEqual([k for k in proxies[0]["env"] if k != "LC_CTYPE"], [])
        bot = bots[0]["argv"]
        variables = [(bot[i + 1], bot[i + 2]) for i in range(len(bot) - 2) if bot[i] == "--setenv"]
        main = [(name, value.replace("//proxy:", "//127.0.0.1:")) for name, value in engine.EGRESS_ENV.items()]
        self.assertEqual(variables, [("PATH", "/opt/wouf/bin:/usr/local/bin:/usr/bin:/bin"), *main])
        script = bot[bot.index("-c") + 1]
        self.assertTrue(script.startswith(MAIN_RELAY), "one relay first, main's")
        self.assertNotIn("key.sock", script)
        self.assertNotIn("8080", script)
        self.assertEqual(sorted(path.name for path in (self.stage / "ctl").iterdir()), ["egress_proxy.py"])
        self.assertFalse((self.stage / "key-proxy.log").exists())
        net = self.net()
        self.assertEqual((net.get("key"), net.get("base"), net.get("sock")), ("other", "none", "none"),
                         "the key in the bot, as today")
        self.assertTrue(net.get("model", "").startswith("failed"), net)
        self.assertEqual(self.model.requests, [])
        self.assert_no_key_left()

    def test_a_wedged_key_proxy_is_ended_through_its_sandbox(self) -> None:
        # proxies_end closes the stdin of each proxy and waits; one still there after PROXY_END seconds is killed.
        # Killing bwrap's process group alone leaves the sandbox, in a session of its own, running (T-27).
        source = (self.p.root / "tools" / "key_proxy.py").read_text(encoding="utf-8")
        main = '\nif __name__ == "__main__":'
        (self.stage / "ctl").mkdir(parents=True)
        (self.stage / "egress").mkdir()
        (self.stage / "ctl" / "key_proxy.py").write_text(source.replace(main, "\n" + WEDGE + main))
        route = {"prefix": self.prefix, "host": MODEL_HOST, "header": "x-api-key", "key": "ALPHA_KEY",
                 "paths": ["/v1/messages"]}
        spec = {"stage": str(self.stage), "bwrap_egress": {"allow": [LISTED]}}
        self.addCleanup(self.kill_leaked)
        with mock.patch.object(bwrap, "KEY_PROXY", [{"keys": {"ALPHA_KEY": ROUTED}, "routes": [route]}]), \
                mock.patch.object(bwrap, "PROXY", []), mock.patch.object(bwrap, "PROXY_END", 1, create=True):
            bwrap.proxy_up(spec, bwrap.KEY_PROGRAM, f"ALPHA_KEY={ROUTED}\n\n")
            self.assertTrue(self.key_proxies() and os.path.lexists(self.key_sock), "the wedged key proxy listens")
            started = time.monotonic()
            bwrap.proxy_down(spec)  # proxies_end, then the sockets removed and the log kept, masked
            took = time.monotonic() - started
            self.assertEqual(bwrap.PROXY, [])
        self.assert_no_key_left()
        self.assertLess(took, 10, "ended after PROXY_END, not main's 10 s")
        self.assertNotIn(ROUTED, (self.stage / "key-proxy.log").read_text())

    def kill_leaked(self) -> None:
        """A key proxy of this test that is still there, killed, so that a failing run leaves none behind."""
        for process in self.key_proxies():
            with contextlib.suppress(OSError):
                os.kill(process, signal.SIGKILL)

    def aborted(self, case: str) -> dict:
        """A routed run aborted after the key proxy's start (ABORT_DRIVER), looked at while its supervisor's
        process still lives: no key proxy and no key.sock are left. Returns the driver's result."""
        self.calls.unlink(missing_ok=True)
        out = Path(self.p.tmp.name) / f"abort-{case}.json"
        team = str(self.p.root / ".agents" / "bin" / "team")
        driver = subprocess.Popen([sys.executable, "-c", ABORT_DRIVER, team, str(out), case, "worker", "T-1",
                                   "--brief", str(self.brief())], env=self.p.env, cwd=self.p.root, text=True,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(driver.wait)
        self.addCleanup(driver.kill)
        deadline = time.monotonic() + 120 * TIME_FACTOR
        while not out.exists() and driver.poll() is None and time.monotonic() < deadline:
            time.sleep(0.2)
        self.assertTrue(out.exists(), driver.poll())
        result = json.loads(out.read_text())
        self.assertIsNone(driver.poll(), "the supervisor's process still lives")
        self.assertEqual(len(self.sandboxes()[0]), 1, "the key proxy had started")
        self.assert_no_key_left()
        state = json.loads((self.stage / "result.json").read_text())
        self.assertEqual(state["state"], "failed", state)
        _, err = driver.communicate("", timeout=60)
        self.assertNotIn(ROUTED, err + json.dumps(state))
        return result

    def test_a_refusal_after_the_key_proxy_start_stops_the_proxy(self) -> None:
        with self.subTest(abort="refusal"):  # the egress proxy, started after the key proxy, never listens
            proxy = self.p.root / "tools" / "egress_proxy.py"
            kept = proxy.read_text()
            proxy.write_text("import sys\nsys.exit('this egress proxy never listens (a test)')\n")
            try:
                result = self.aborted("refusal")
            finally:
                proxy.write_text(kept)
            self.assertEqual(result.get("exit"), 2, result)
            error = json.loads((self.stage / "result.json").read_text())["error"]
            self.assertIn("the egress proxy did not start", error)
            self.assertEqual(self.sandboxes()[2], [], "no bot started")
        with self.subTest(abort="error"):  # the bot's sandbox fails to start once both proxies run
            result = self.aborted("error")
            self.assertEqual(result.get("error"), "OSError", result)


if __name__ == "__main__":
    unittest.main()

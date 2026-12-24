"""Step 8 of docs/plans/KEY-PROXY.md: the leak audit in bwrap mode. One marker key, routed through the key proxy in
a real bwrap run, has no sink outside the key proxy process: not in the project (the bot's storage, output.log,
run.json, result.json, both proxy logs, the team's logs), not in the bwrap sandboxes' argv while they run (read from
/proc/<pid>/cmdline) and not in an archived bot after team bot reset. A key committed into the task's repository is
the human's own leak, which the end check of step 2 leaves to this audit: the audit names it. And the decision of
2026-12-17: a box a run used with [egress] keys = bot (a CLI may have kept its real key there) refuses a routed run
until team bot reset; nothing in the box is scanned for key shapes. Every bwrap run had the key in the bot before the
switch, so the refusal is the default: a routed run is served only on a new box or one marked beside it as made with
the switch on, and any run with its key in the bot takes that mark away.

The runs need bubblewrap and are skipped without it, as tests/test_bwrap_egress.py's are (the bwrap CI job fails on
any skip); they run EgressProject's project with the local TLS upstream of step 1's test seam. The audit's own test,
the mark and the refusal of a dry run need no bubblewrap."""

from __future__ import annotations

import contextlib
import fcntl
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
import zlib
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_bwrap_egress as egress  # noqa: E402  (a module: its test classes are not collected here)
from test_bwrap_run import USABLE, bwrap_project  # noqa: E402
from support import TIME_FACTOR, isolate_wouf_env  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".agents" / "bin"))
from teamlib import bwrap, core  # noqa: E402

# The one marker key: an obvious dummy, stored as the route's real key (ALPHA_KEY).
MARKER = "dummy-leak-audit-marker-key-4821"
# Beside the box, where no sandbox binds anything: the mark of a box made with [egress] keys = proxy, which only
# routed runs used since.
MODE = "box-mode"  # a box's key mode, beside it (teamlib.bwrap.BOX_MODE)
PLAN = {"runner": "fake"}  # what bwrap.stage reads of a routed run's key plan
ROUTE = ("prefix={prefix} host=" + egress.MODEL_HOST + " header=x-api-key key=ALPHA_KEY dummy=ALPHA_KEY "
         "base_url=MODEL_BASE_URL paths=/v1/messages")
# The bot: what a CLI may do with its key variable. It keeps it in its home (as a CLI keeps a login or a key), tries
# the team prefix, prints it and writes it into out/, then calls its model twice. With WAIT in the brief it first
# waits for /bot/go, which the test writes into the box once it has read every command line.
LEAK_CLI = r"""#!/bin/sh
: > /bot/working
if grep -q WAIT in/BRIEF.md; then i=0; while [ ! -e /bot/go ] && [ $i -lt 1200 ]; do i=$((i+1)); sleep 0.1; done; fi
case "$ALPHA_KEY" in wouf-dummy-*) k=dummy ;; "") k=none ;; *) k=other ;; esac
echo "key: $k" >> out/net.txt
mkdir -p /bot/home && printf '%s\n' "$ALPHA_KEY" > /bot/home/.cli-key
(printf '%s\n' "$ALPHA_KEY" > /opt/wouf/kept-key) 2>/dev/null && w=written || w=refused
echo "prefix: $w" >> out/net.txt
printf 'said: %s end\n' "$ALPHA_KEY"
printf '%s\n' "$ALPHA_KEY" > out/said.txt
python3 - "$(sed -n 's/^Prefix: //p' in/BRIEF.md)" >> out/net.txt 2>&1 <<'EOF'
import os, sys, urllib.error, urllib.request
def call(url):
    headers = {"content-type": "application/json", "x-api-key": os.environ.get("ALPHA_KEY", "")}
    request = urllib.request.Request(url, data=b'{"model": "test"}', headers=headers)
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
EOF
echo "WOUF Worker · T-1 · ready-for-review"
"""


def setUpModule() -> None:
    isolate_wouf_env()


# ---------------------------------------------------------------- the audit

def pack_objects(pack: bytes):
    """The inflated data of each object of a git pack (a .pack file, or the pack of a bundle): its header, for a
    delta its base (an offset, or a SHA-1 object id), then one zlib stream. A delta's inserted bytes are its own."""
    count, at = int.from_bytes(pack[8:12], "big"), 12
    for _ in range(count):
        byte = pack[at]
        kind, at = (byte >> 4) & 7, at + 1
        while byte & 0x80:
            byte, at = pack[at], at + 1
        if kind == 6:  # OFS_DELTA
            while pack[at] & 0x80:
                at += 1
            at += 1
        elif kind == 7:  # REF_DELTA
            at += 20
        stream = zlib.decompressobj()
        yield stream.decompress(pack[at:])
        at = len(pack) - len(stream.unused_data)


def inflated(data: bytes) -> list[bytes]:
    """What git keeps compressed in a file: each object of a pack or a bundle, or a loose object; else nothing."""
    start = data.find(b"\n\n") + 2 if data.startswith(b"# v") and b" git bundle\n" in data[:20] else 0
    if data[start:start + 4] == b"PACK":
        try:
            return list(pack_objects(data[start:]))
        except (IndexError, zlib.error):
            return [b"<a pack that does not read: " + data[start:] + b">"]
    try:
        return [zlib.decompress(data)]
    except zlib.error:
        return []


def audit(top: Path, value: str = MARKER) -> list[str]:
    """Every place at or below `top` that holds `value`, by its path relative to `top` ("." for top itself): a name,
    a link's target, a regular file's bytes or what git keeps compressed in it (inflated). No link is followed, a
    FIFO or socket is not opened, and a folder or file that cannot be read is named "unreadable: <path>"."""
    needle, found = value.encode(), []

    def look(path: Path) -> None:
        where = path.relative_to(top).as_posix()
        mode = os.lstat(path).st_mode
        if needle in os.fsencode(where):
            found.append(where)
        elif stat.S_ISLNK(mode):
            if needle in os.fsencode(os.readlink(path)):
                found.append(where)
        elif stat.S_ISREG(mode):
            data = path.read_bytes()
            if needle in data or any(needle in part for part in inflated(data)):
                found.append(where)

    paths = [top]
    if top.is_dir() and not top.is_symlink():
        for folder, dirs, files in os.walk(top, onerror=lambda error: found.append(f"unreadable: {error.filename}")):
            paths += [Path(folder) / name for name in sorted(dirs + files)]
    for path in paths:
        try:
            look(path)
        except OSError:
            found.append(f"unreadable: {path}")
    return found


class AuditTest(unittest.TestCase):
    """No bubblewrap needed: the audit finds the marker as text, in a name, a link and git's compressed objects."""

    def setUp(self) -> None:
        if not shutil.which("git"):
            self.skipTest("needs git")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name)

    def git(self, at: Path, *args: str) -> None:
        subprocess.run(["git", "-C", str(at), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        *args], check=True, capture_output=True)

    def test_the_audit_names_the_marker_in_text_names_links_and_git_objects(self) -> None:
        (self.top / "clean.txt").write_text("nothing here\n")
        (self.top / "log.txt").write_text(f"said: {MARKER} end\n")
        (self.top / f"file-{MARKER}").write_text("x")
        (self.top / "link").symlink_to(f"/nowhere/{MARKER}")
        repo = self.top / "repo"
        repo.mkdir()
        self.git(repo, "init", "-q")
        (repo / "start.txt").write_text("start\n")
        self.git(repo, "add", "start.txt")
        self.git(repo, "commit", "-q", "-m", "start")
        (repo / "leak.txt").write_text(f"{MARKER}\n")
        self.git(repo, "add", "leak.txt")
        self.git(repo, "commit", "-q", "-m", "a key committed by mistake")
        (repo / "leak.txt").unlink()
        self.git(repo, "commit", "-q", "-am", "the key removed, still in the history")
        self.git(repo, "bundle", "create", str(self.top / "full.bundle"), "HEAD")
        self.git(repo, "bundle", "create", str(self.top / "thin.bundle"), "HEAD~2..HEAD")
        named = audit(self.top)
        for place in ("log.txt", f"file-{MARKER}", "link", "full.bundle", "thin.bundle"):
            self.assertIn(place, named)
        self.assertNotIn("clean.txt", named)
        self.assertTrue([n for n in named if n.startswith("repo/.git/objects/")], "a loose object, inflated")
        self.git(repo, "gc", "-q", "--prune=now")
        packs = [n for n in audit(repo) if n.endswith(".pack")]
        self.assertEqual(len(packs), 1, audit(repo))
        self.git(repo, "tag", "before", "HEAD~2")
        self.git(repo, "bundle", "create", str(self.top / "clean.bundle"), "before")
        self.assertEqual(audit(self.top / "clean.bundle"), [], "a bundle of the history before the key")

    def test_a_folder_that_cannot_be_read_is_named(self) -> None:
        if os.geteuid() == 0:
            self.skipTest("root reads any folder")
        shut = self.top / "shut"
        shut.mkdir()
        (shut / "inside.txt").write_text("x")
        shut.chmod(0)
        self.addCleanup(shut.chmod, 0o700)
        self.assertEqual(audit(self.top), [f"unreadable: {shut}"])


# ---------------------------------------------------------------- the mark of a box used with keys = bot

def routed_project(keys: str = "proxy"):
    """A bwrap project with network = egress and the route of ALPHA_KEY (the marker) to the key proxy."""
    p = bwrap_project("egress")
    p.store_secret("ALPHA_KEY", MARKER)
    tools = p.root / "tools"
    tools.mkdir()
    shutil.copyfile(egress.PROXY, tools / "egress_proxy.py")
    shutil.copyfile(egress.KEY_PROXY, tools / "key_proxy.py")
    p.set("[runner.fake]\n", f"[runner.fake]\nkey_route = {ROUTE.format(prefix='/model')}\n")
    with p.config.open("a") as handle:
        handle.write(f"\n[egress]\nproxy = tools/egress_proxy.py\nallow = {egress.LISTED}\n"
                     f"key_proxy = tools/key_proxy.py\nkeys = {keys}\n")
    return p


class BoxModeTest(unittest.TestCase):
    """No bubblewrap needed. Claude's decision on #247 (2026-12-17): one key mode per box for its whole life. Two runs
    of one member with different key modes cannot share a box; changing the mode needs team bot reset. The mode lives
    beside the box (env/<member>/box-mode), outside every sandbox's binds; it is fixed when the box is born, and a
    run that loses that race reads the winner's; every run of either kind compares it with its own key plan before
    it stages anything; a box without one counts as bot; team bot reset archives box and mode together."""

    def setUp(self) -> None:
        self.p = routed_project()
        self.addCleanup(self.p.close)
        self.member = self.p.root / ".agents" / "team" / "env" / "worker"
        self.mode = self.member / MODE

    def staged(self, plan: dict | None) -> None:
        """bwrap.stage of a run of worker whose keys come by plan (None: the key in the bot), in this process."""
        stage = self.member / "tasks" / "T-1"
        stage.mkdir(parents=True, exist_ok=True)
        with mock.patch.dict(os.environ, {"WOUF_TEAM_DIR": str(self.p.root / ".agents" / "team")}), \
                contextlib.redirect_stderr(io.StringIO()):
            bwrap.stage("worker", [], stage, plan)

    def dry(self) -> subprocess.CompletedProcess:
        return self.p.team("run", "worker", "T-1", "--brief", str(self.p.brief), "--dry-run")

    def switch(self, keys: str) -> None:
        self.p.set("keys = proxy\n" if keys == "bot" else "keys = bot\n", f"keys = {keys}\n")

    def assert_refused(self, run: subprocess.CompletedProcess, found: str) -> None:
        self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
        self.assertIn(f"its box has key mode {found}", run.stderr)
        self.assertIn("team bot reset worker", run.stderr)
        self.assertFalse(MARKER in run.stdout + run.stderr, "a value in the refusal")
        self.assertEqual(run.stdout, "", "no plan of a refused run")

    def test_a_new_box_is_born_with_the_key_mode_of_its_runs_plan_beside_it(self) -> None:
        self.staged(PLAN)
        self.assertEqual(self.mode.read_text(), "proxy\n", "beside the box, outside what the bot can write")
        self.assertFalse(os.path.lexists(self.member / "box" / MODE))
        self.assertEqual(self.dry().returncode, 0, "a run of the box's own mode is served")
        self.staged(PLAN)
        self.assertEqual(self.mode.read_text(), "proxy\n")
        shutil.rmtree(self.member)
        self.staged(None)  # planned with the key in the bot; the configuration still says keys = proxy
        self.assertEqual(self.mode.read_text(), "bot\n", "the run's key plan decides, not the configuration")

    def test_a_run_of_the_other_key_mode_is_refused_before_it_stages_until_reset(self) -> None:
        self.staged(PLAN)
        self.switch("bot")
        self.assert_refused(self.dry(), "proxy")  # a run with its key in the bot on a proxy box
        with self.assertRaises(SystemExit):
            self.staged(None)
        self.assertEqual(self.mode.read_text(), "proxy\n", "the mode never changes without a reset")
        reset = self.p.team("bot", "reset", "worker")
        self.assertEqual(reset.returncode, 0, reset.stderr)
        archived = list((self.member.parent / "_archive").glob("worker-*"))
        self.assertEqual([(a / MODE).read_text() for a in archived], ["proxy\n"], "box and mode archived together")
        self.assertTrue((archived[0] / "box").is_dir())
        self.assertEqual(self.mode.read_text(), "bot\n", "the reset with the switch off: a new box, mode bot")
        self.assertEqual(self.dry().returncode, 0)
        self.switch("proxy")
        self.assert_refused(self.dry(), "bot")

    def test_a_box_without_a_mode_counts_as_bot(self) -> None:
        (self.member / "box").mkdir(parents=True)  # a box from before this change
        self.assert_refused(self.dry(), "bot")
        self.switch("bot")
        self.assertEqual(self.dry().returncode, 0, "with its key in the bot, as before")
        self.staged(None)
        self.assertEqual(self.mode.read_text(), "bot\n", "written down where the run makes the box")
        self.switch("proxy")
        self.assert_refused(self.dry(), "bot")

    def test_a_mode_that_is_a_link_a_folder_or_no_key_mode_refuses(self) -> None:
        self.staged(PLAN)
        other = self.member.parent / "elsewhere"
        other.write_text("proxy\n")
        for make in (lambda: self.mode.symlink_to(other), lambda: self.mode.mkdir(),
                     lambda: self.mode.write_text("all\n")):
            with self.subTest(kind=make):
                if self.mode.is_dir() and not self.mode.is_symlink():
                    self.mode.rmdir()
                else:
                    self.mode.unlink()
                make()
                self.assert_refused(self.dry(), "unreadable")

    def test_a_run_that_loses_the_birth_race_reads_the_winners_mode(self) -> None:
        # Two runs of worker with different key modes and no box yet: whichever puts its mode in place first wins,
        # the other reads that mode and is refused before it makes or uses the box.
        real, raced = os.link, []

        def first(*args, **kwargs):
            if not raced:
                raced.append(True)
                with mock.patch.dict(os.environ, {"WOUF_TEAM_DIR": str(self.p.root / ".agents" / "team")}):
                    bwrap.box_settle("worker", "bot")  # the other run, with its key in the bot, wins
            return real(*args, **kwargs)

        with mock.patch.object(bwrap.os, "link", first), self.assertRaises(SystemExit):
            self.staged(PLAN)
        self.assertEqual(raced, [True])
        self.assertEqual(self.mode.read_text(), "bot\n", "the winner's mode stays")
        self.assertFalse(os.path.lexists(self.member / "box"), "the loser made no box")
        self.assertEqual(sorted(p.name for p in self.member.iterdir() if p.name.startswith(".")), [],
                         "no temporary mode file left")


class ResetLaunchTest(unittest.TestCase):
    """No bubblewrap needed. Claude's decision on round 4 of #247 (2026-12-17): reset and launch are serialized per
    member, one boundary. A run holds the member's lock (fcntl, so a crash frees it) from the moment it resolves the
    box until its sandbox's process group is registered; team bot reset and team bot remove take the same lock and
    then stop the member's runs as before, and refuse while a process group of the member is still there. Codex's
    reproduction: a bot run checked its box and has a running result but no process group yet; a reset with the
    switch on gave the member a new proxy box, and the pending launch's writable bind resolved to it."""

    def setUp(self) -> None:
        self.p = routed_project()
        self.addCleanup(self.p.close)
        self.team_dir = self.p.root / ".agents" / "team"
        self.member = self.team_dir / "env" / "worker"
        self.mode = self.member / MODE
        env = mock.patch.dict(os.environ, {"WOUF_TEAM_DIR": str(self.team_dir)})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(bwrap.box_unlock, "worker")

    def staged(self, plan: dict | None) -> None:
        stage = self.member / "tasks" / "T-1"
        stage.mkdir(parents=True, exist_ok=True)
        with contextlib.redirect_stderr(io.StringIO()):
            bwrap.stage("worker", [], stage, plan)

    def reset(self) -> subprocess.Popen:
        return subprocess.Popen([sys.executable, str(self.p.root / ".agents" / "bin" / "team"), "bot", "reset",
                                 "worker"], env=self.p.env, cwd=self.p.tmp.name, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)

    def test_a_reset_waits_for_a_run_between_its_box_check_and_its_launch(self) -> None:
        self.staged(None)  # a bot run's box, mode bot
        bwrap.box_kept("worker", "bot", "fake")  # what key_plan does: the run resolves the box
        stage = self.member / "tasks" / "T-1"
        (stage / "ctl").mkdir(exist_ok=True)
        reset = self.reset()
        self.addCleanup(lambda: reset.poll() is None and reset.kill())
        time.sleep(1.5 * TIME_FACTOR)
        self.assertIsNone(reset.poll(), "the reset waits for the pending launch")
        self.assertEqual(self.mode.read_text(), "bot\n", "no new box while a run is between check and launch")
        self.assertFalse((self.team_dir / "env" / "_archive").exists())
        # The launch: its process group registered (a sandbox that ends when told to stop), then the lock let go.
        sandbox = subprocess.Popen(["sh", "-c", "while [ ! -e ctl/stopped ]; do sleep 0.1; done"], cwd=stage,
                                   start_new_session=True)
        self.addCleanup(lambda: sandbox.poll() is None and sandbox.kill())
        reaped = threading.Thread(target=sandbox.wait)  # as the supervisor reaps its sandbox
        reaped.start()
        core.write_json(stage / "result.json", {"state": "running", "pid": sandbox.pid, "group": sandbox.pid})
        bwrap.box_unlock("worker")
        out, err = reset.communicate(timeout=60 * TIME_FACTOR)
        self.assertEqual(reset.returncode, 0, out + err)
        reaped.join(10)
        self.assertEqual(sandbox.returncode, 0, "the reset stopped the launched run first")
        self.assertEqual(self.mode.read_text(), "proxy\n", "then the new box, with the switch on")

    def test_the_launch_checks_the_box_again_under_the_lock(self) -> None:
        # A run whose caller died before the supervisor took the lock over: a reset in between gave the member a
        # proxy box; the bot run's launch is refused, not bound to it.
        self.staged(PLAN)
        said = io.StringIO()
        with contextlib.redirect_stderr(said), self.assertRaises(SystemExit):
            bwrap.launch({"member": "worker", "runner": "fake", "mode": "bwrap"})  # no key_proxy: the key in the bot
        self.assertIn("its box has key mode proxy", said.getvalue())

    def test_a_login_on_a_proxy_box_is_refused_and_create_names_the_runner(self) -> None:
        self.staged(PLAN)
        login = self.p.team("bot", "login", "worker")
        self.assertNotEqual(login.returncode, 0)
        self.assertIn("its box has key mode proxy, this run bot", login.stderr, "a sign-in never on a proxy box")
        self.p.set("keys = proxy\n", "keys = bot\n")
        create = self.p.team("bot", "create", "worker")
        self.assertNotEqual(create.returncode, 0)
        self.assertIn("fake on worker: its box has key mode proxy", create.stderr, "the runner, not -")


class LoginLockTest(ResetLaunchTest):
    """No bubblewrap needed. Follow-up of #247 (both reviewers, round 5): team bot login (in_box) takes the shared
    per-member lock like a run, from its box check until its sandbox ends (a login has no process group a reset
    could stop), so a reset cannot give the member a new box under it; it never lets go of a lock it did not take."""

    def lock_free(self) -> bool:
        """Whether a reset could take worker's lock now (exclusive, without waiting)."""
        fd = os.open(self.team_dir / "env" / ".locks" / "worker", os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False
        finally:
            os.close(fd)

    def started(self, seen: list):
        test = self

        class Sandbox:  # the bwrap process in_box starts, stood in for
            def __init__(self, args, **kwargs):
                self.args, self.returncode = args, 0
                seen.append(test.lock_free())

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def communicate(self, input=None, timeout=None):
                return None, None

            def poll(self):
                return 0

            def wait(self, timeout=None):
                return 0

            def kill(self):
                pass
        return Sandbox

    def test_a_login_holds_the_member_lock_while_its_sandbox_runs(self) -> None:
        self.staged(None)  # a bot box
        bwrap.box_lock("worker")
        bwrap.box_unlock("worker")  # the lock file is there, no one holds it
        seen = []
        with mock.patch.object(bwrap.subprocess, "Popen", self.started(seen)), \
                mock.patch.object(bwrap, "bwrap_version", return_value=(0, 9, 0)):
            done = bwrap.in_box("worker", "true", mode="bot")
        self.assertEqual(done.returncode, 0)
        self.assertEqual(seen, [False], "a reset cannot take the lock while the login's sandbox runs")
        self.assertTrue(self.lock_free(), "the login lets go once its sandbox ends")

    def test_a_login_keeps_a_lock_its_caller_holds(self) -> None:
        self.staged(None)
        bwrap.box_lock("worker")  # a caller (a run's process) holds it already
        with mock.patch.object(bwrap.subprocess, "Popen", self.started([])), \
                mock.patch.object(bwrap, "bwrap_version", return_value=(0, 9, 0)):
            bwrap.in_box("worker", "true")
        self.assertFalse(self.lock_free(), "in_box never lets go of a lock it did not take")


class GuideTest(unittest.TestCase):
    """The guide says what main has: the key proxy exists behind [egress] keys = proxy, off by default, bwrap mode
    only; container mode is a later wave (T-36)."""

    def test_the_guide_no_longer_says_there_is_no_key_proxy(self) -> None:
        root = Path(__file__).resolve().parent.parent
        pages = ("site/docs-limits.html", "site/docs-sources.html")  # one site page per guide part (#258)
        for name in ("docs/guide/limits.md", "docs/guide/SOURCES.md", *pages):
            text = (root / name).read_text(encoding="utf-8")
            self.assertNotIn("no key proxy yet", text, name)
            self.assertIn("keys = proxy", text, name)


# ---------------------------------------------------------------- real runs in bubblewrap

def cmdlines() -> dict[int, bytes]:
    """The command line of every process of this computer that can be read, by pid."""
    found = {}
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            with contextlib.suppress(OSError):
                found[int(entry.name)] = (entry / "cmdline").read_bytes()
    return found


@unittest.skipUnless(USABLE and egress.OPENSSL, "bwrap cannot start a sandbox here, or no openssl CLI for the test CA")
class KeyProxyLeakTest(egress.EgressProject, unittest.TestCase):
    """[egress] keys = proxy in bwrap mode with the marker as the routed key, through bin/team, as
    BwrapKeyProxyTest runs it: the project's key_proxy.py with step 1's test seam and the local TLS upstream."""

    def setUp(self) -> None:
        super().setUp()
        tls = Path(tempfile.mkdtemp(prefix="key-proxy-tls-"))
        self.addCleanup(shutil.rmtree, tls, True)
        ca, leaf, key = egress.tls_files(tls)
        self.ca_text = ca.read_text()  # the test CA, for a route that names it in [egress] key_ca
        self.model = egress.ModelUpstream(leaf, key)
        self.addCleanup(self.model.server_close)
        self.addCleanup(self.model.shutdown)
        upstream = f"127.0.0.1:{self.model.server_address[1]}"
        self.prefix = f"/model-{uuid.uuid4().hex[:12]}"
        source = egress.KEY_PROXY.read_text(encoding="utf-8")
        main = '\nif __name__ == "__main__":'
        self.assertEqual(source.count(main), 1)
        seam = egress.KEY_SEAM.format(ca=ca.read_text(), host=egress.MODEL_HOST, upstream=upstream)
        (self.p.root / "tools" / "key_proxy.py").write_text(source.replace(main, "\n" + seam + main))
        self.p.store_secret("ALPHA_KEY", MARKER)
        self.p.set("[runner.fake]\n", f"[runner.fake]\nkey_route = {ROUTE.format(prefix=self.prefix)}\n")
        with self.p.config.open("a") as handle:
            handle.write("key_proxy = tools/key_proxy.py\nkeys = proxy\n")
        self.box = self.env / "worker" / "box"
        shutil.rmtree(self.env / "worker")  # EgressProject's box, made by hand: a new one, made with the switch on
        with mock.patch.dict(os.environ, {"WOUF_TEAM_DIR": str(self.env.parent)}):
            bwrap.make_box("worker", "proxy")
        (self.box / "fake-cli.sh").write_text(LEAK_CLI)
        self.key_sock = self.stage / "ctl" / "key.sock"

    net = egress.BwrapKeyProxyTest.net
    key_proxies = egress.BwrapKeyProxyTest.key_proxies
    sandboxes = egress.BwrapKeyProxyTest.sandboxes
    assert_no_key_left = egress.BwrapKeyProxyTest.assert_no_key_left

    def brief(self, extra: str = "") -> Path:
        return super().brief(f"Prefix: {self.prefix}\n{extra}")

    def run_bot(self, extra: str = "", *more: str) -> subprocess.CompletedProcess:
        return self.p.team("run", "worker", "T-1", "--brief", str(self.brief(extra)), *more)

    def ended(self, wait: float) -> None:
        """A detached run ended: its result is no longer running and its supervisor's process is gone (its last
        log and event writes follow the result)."""
        deadline = time.monotonic() + wait
        result = self.stage / "result.json"
        state: dict = {}
        while time.monotonic() < deadline:
            with contextlib.suppress(OSError, ValueError):
                state = json.loads(result.read_text())
            if state.get("state") not in (None, "running"):
                break
            time.sleep(0.2)
        self.assertNotIn(state.get("state"), (None, "running"), state)
        while time.monotonic() < deadline:
            try:
                os.kill(state["pid"], 0)
                if Path(f"/proc/{state['pid']}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z":
                    return
            except (ProcessLookupError, FileNotFoundError):
                return
            time.sleep(0.2)
        self.fail("the supervisor did not end")

    def running_sandboxes(self, seen: dict[int, bytes]) -> dict[str, list[int]]:
        """The bwrap sandboxes of this run in `seen`, by kind: the key proxy's and the egress proxy's (they share the
        network and bind this stage's ctl/) and the bot's (its box as /bot)."""
        ctl = os.fsencode(str(self.stage / "ctl")) + b"\0/run/wouf\0"
        kinds: dict[str, list[int]] = {"key proxy": [], "egress proxy": [], "bot": []}
        for pid, line in seen.items():
            if not line.startswith(os.fsencode(egress.REAL or "bwrap") + b"\0"):
                continue
            if ctl in line and b"\0--share-net\0" in line:
                kinds["key proxy" if b"\0/run/wouf/key_proxy.py\0" in line else "egress proxy"].append(pid)
            elif os.fsencode(str(self.box)) + b"\0/bot\0" in line:
                kinds["bot"].append(pid)
        return kinds

    def before_reset(self) -> None:
        """A hook for a subclass's checks of the run's stage and sandboxes: they run before team bot reset archives them."""

    def test_one_marker_key_has_no_sink_outside_the_key_proxy(self) -> None:
        started = self.run_bot("WAIT\n", "--detach")
        self.assertEqual(started.returncode, 0, started.stderr + started.stdout)
        deadline = time.monotonic() + 60 * TIME_FACTOR
        while time.monotonic() < deadline and not (self.box / "working").exists():
            time.sleep(0.2)
        self.assertTrue((self.box / "working").exists(), "the bot works, behind both proxies")
        seen = cmdlines()  # while every sandbox runs: the bot waits for /bot/go
        kinds = self.running_sandboxes(seen)
        self.assertTrue(all(kinds.values()), kinds)
        self.assertEqual([pid for pid, line in seen.items() if MARKER.encode() in line], [],
                         "no command line of this computer holds the marker, the three sandboxes' included")
        (self.box / "go").write_text("")
        self.ended(120 * TIME_FACTOR)
        self.assertEqual(self.net().get("model"), f"200 {egress.MODEL_BODY}", self.net())
        self.assertEqual([r["key"] for r in self.model.requests], [MARKER, MARKER], "the marker was the key in use")
        for sink in ("output.log", "run.json", "result.json", "egress.log", "key-proxy.log"):
            self.assertTrue((self.stage / sink).is_file(), sink)
        self.assertTrue((self.box / "home" / ".cli-key").read_text().startswith("wouf-dummy-"))
        self.assertEqual(audit(self.p.root), [], "the project: the box, the stage, the team's logs and events")
        self.assertEqual(audit(self.calls), [], "the recorded argv and environment of each bwrap")
        self.assertNotIn(MARKER, started.stdout + started.stderr)
        self.assert_no_key_left()
        self.before_reset()  # while the stage and the sandboxes' argv are still there
        reset = self.p.team("bot", "reset", "worker")
        self.assertEqual(reset.returncode, 0, reset.stderr)
        archived = list((self.env / "_archive").glob("worker-*/box/home/.cli-key"))
        self.assertEqual(len(archived), 1, "the archived bot holds its box")
        self.assertEqual(audit(self.p.root), [], "nor the archived bot")
        self.assertNotIn(MARKER, reset.stdout + reset.stderr)

    def test_a_bot_printing_its_dummy_key_is_harmless_and_masked(self) -> None:
        result = self.run_bot()
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        dummy = (self.box / "home" / ".cli-key").read_text().strip()
        self.assertTrue(dummy.startswith("wouf-dummy-") and dummy != MARKER, "the bot held the dummy only")
        self.assertEqual(self.net().get("key"), "dummy")
        self.assertEqual(self.net().get("model"), f"200 {egress.MODEL_BODY}", "the dummy works through the proxy")
        self.assertEqual([r["key"] for r in self.model.requests], [MARKER, MARKER], "the upstream got the real key")
        output = (self.stage / "output.log").read_text()
        self.assertIn(f"said: {core.MASK} end", output, "the printed dummy is masked, the rest of its line kept")
        for text in (output, result.stdout, result.stderr, (self.stage / "result.json").read_text()):
            self.assertNotIn(dummy, text)
            self.assertNotIn(MARKER, text)
        # No key shape takes the dummy: only its value masks it, so a line holding it is not masked whole.
        self.assertEqual(core.mask_secrets(f"said: {dummy} end"), f"said: {dummy} end")
        # A dummy kept in the box is the run's own: the next run gets another one.
        again = self.run_bot()
        self.assertEqual(again.returncode, 0, again.stderr + again.stdout)
        self.assertNotEqual((self.box / "home" / ".cli-key").read_text().strip(), dummy)
        self.assertEqual(audit(self.p.root), [])
        self.assert_no_key_left()

    def test_a_marker_key_committed_into_the_repository_is_named_by_the_audit(self) -> None:
        # Decided 2026-12-15 (PR #240): the end check of step 2 leaves in/repo.bundle out; this audit finds it.
        (self.p.root / "leak.txt").write_text(f"{MARKER}\n")
        self.p.git("add", "leak.txt")
        self.p.git("commit", "-q", "-m", "a key committed by mistake")
        result = self.run_bot("", "--repo")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertIn("in/repo.bundle", audit(self.stage), "the bundle the bot gets holds the committed key")
        self.assertIn("tasks/T-1/repo/leak.txt", audit(self.box), "and so does its checkout in the box")
        self.assertEqual([r["key"] for r in self.model.requests], [MARKER, MARKER])
        for sink in ("output.log", "run.json", "result.json", "egress.log", "key-proxy.log"):
            self.assertEqual(audit(self.stage / sink), [], sink)
        self.assert_no_key_left()

    def test_a_routed_run_on_a_box_used_with_keys_bot_is_refused_until_reset(self) -> None:
        mode = self.env / "worker" / MODE
        self.assertEqual(mode.read_text(), "proxy\n", "the box was born with the switch on")
        self.p.set("keys = proxy\n", "keys = bot\n")
        refused = self.run_bot()  # a run with its key in the bot on the proxy's box
        self.assertEqual(refused.returncode, 2, refused.stderr + refused.stdout)
        self.assertIn("team bot reset worker", refused.stderr)
        self.assertEqual(self.sandboxes(), ([], [], []), "refused before any sandbox starts")
        reset = self.p.team("bot", "reset", "worker")
        self.assertEqual(reset.returncode, 0, reset.stderr)
        self.assertEqual(mode.read_text(), "bot\n", "a new box for the key in the bot")
        (self.box / "fake-cli.sh").write_text(LEAK_CLI)
        before = self.run_bot()
        self.assertEqual(before.returncode, 0, before.stderr + before.stdout)
        self.assertEqual(self.net().get("key"), "other", "with keys = bot the real key is in the bot")
        self.assertEqual((self.box / "home" / ".cli-key").read_text(), f"{MARKER}\n", "and its CLI kept it")
        self.assertEqual(self.net().get("prefix"), "refused", "the team prefix is read-only for the bot")
        prefix = self.env / "_prefix"  # bound read-only at /opt/wouf when there is one
        self.assertEqual(audit(prefix) if prefix.exists() else [], [], "nor did it reach the team prefix")
        self.p.set("keys = bot\n", "keys = proxy\n")
        self.calls.unlink(missing_ok=True)
        (self.stage / "out" / "net.txt").unlink()
        refused = self.run_bot()
        self.assertEqual(refused.returncode, 2, refused.stderr + refused.stdout)
        self.assertIn("team bot reset worker", refused.stderr)
        self.assertFalse(MARKER in refused.stdout + refused.stderr, "a value in the refusal")
        self.assertEqual(self.sandboxes(), ([], [], []), "refused before any sandbox starts")
        self.assertEqual(self.key_proxies(), [])
        self.assertFalse((self.stage / "out" / "net.txt").exists(), "no bot ran")
        reset = self.p.team("bot", "reset", "worker")
        self.assertEqual(reset.returncode, 0, reset.stderr)
        self.assertEqual(mode.read_text(), "proxy\n", "the reset with the switch on: a new box, mode proxy")
        self.assertFalse((self.box / "home" / ".cli-key").exists(), "the key the CLI kept went with the old box")
        (self.box / "fake-cli.sh").write_text(LEAK_CLI)  # the reset box is empty
        served = self.run_bot()
        self.assertEqual(served.returncode, 0, served.stderr + served.stdout)
        self.assertEqual((self.net().get("key"), self.net().get("model")), ("dummy", f"200 {egress.MODEL_BODY}"))
        again = self.run_bot()
        self.assertEqual(again.returncode, 0, "a box used only with the switch on is served again: " + again.stderr)
        self.assert_no_key_left()


class PrivateRouteLeakTest(KeyProxyLeakTest):
    """Every test above for a key route to a model gateway on the team's own network (T-71): the route's host is the
    upstream's host:port pair, written in [egress] private too, and the gateway's token is the route's key (the
    marker). The pack's own key_proxy.py runs, without step 1's test seam: team passes it the pair (--private) and
    the test CA ([egress] key_ca, --ca-file), and the leaf names 127.0.0.1, the route's host."""

    def setUp(self) -> None:
        super().setUp()
        (self.p.root / "tools" / "key_proxy.py").write_text(egress.KEY_PROXY.read_text(encoding="utf-8"))
        pair = f"127.0.0.1:{self.model.server_address[1]}"
        ca = self.p.root / "tools" / "gateway-ca.pem"
        ca.write_text(self.ca_text)
        self.p.set(f"host={egress.MODEL_HOST} ", f"host={pair} ")
        with self.p.config.open("a") as handle:  # [egress] is the config's last section
            handle.write(f"private = {pair}\nkey_ca = tools/gateway-ca.pem\n")
        self.pair = pair

    def test_one_marker_key_has_no_sink_outside_the_key_proxy(self) -> None:
        super().test_one_marker_key_has_no_sink_outside_the_key_proxy()  # the checks below run before its reset

    def before_reset(self) -> None:
        super().before_reset()
        spec = json.loads((self.stage / "run.json").read_text())
        self.assertEqual((spec["key_proxy"]["route"]["host"], spec["egress"]["private"]), (self.pair, []))
        keys, proxies, _ = self.sandboxes()
        self.assertIn(self.pair, keys[0]["argv"], "the key proxy got the pair")
        self.assertNotIn(self.pair, proxies[0]["argv"], "the egress proxy did not")


if __name__ == "__main__":
    unittest.main()

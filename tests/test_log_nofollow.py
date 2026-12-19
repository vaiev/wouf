"""The lead's log writes below the team folder (T-15): the login's proxy log (env/<id>/logs/login-egress.log,
bwrap.login) and the run logs (<log_dir>/<member>.jsonl, run.merge_text and merge_log) are reached from a trusted
root one folder at a time, never following a link (O_NOFOLLOW) and never waiting on a FIFO (O_NONBLOCK), as
core.egress_proxy_text reads the proxy (T-13). A link at the file or at a folder on its way is neither read nor
written through; a FIFO there is refused without hanging; a regular file is written as before, masked. No bubblewrap
needed.

bin/log's own files (T-39): the events lock, ORIGIN, the origin's event file, the state lock and the search cache.
A link at one of them stops the command with one line naming it, and the link's target is not created, changed or
read."""

from __future__ import annotations

import contextlib
import io
import os
import json
import signal
import sqlite3
import subprocess
import sys
import tempfile
import types
import unittest
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".agents" / "bin"))
from teamlib import bwrap, core, run  # noqa: E402

LOG = "time=1 host=listed.example port=443 result=allowed\n"
LOG_BIN = Path(__file__).resolve().parents[1] / ".agents" / "bin" / "log"
SECRET = "synthetic-stored-value-0123456789"
UNCHANGED = "the target, untouched\n"


def through_link(path) -> bool:
    """True when the path, or a folder on its way, is a link (looked up with lstat only)."""
    if isinstance(path, int):
        return False
    parts = Path(os.fsdecode(path)).parts
    return any(Path(*parts[:i + 1]).is_symlink() for i in range(1, len(parts)))


class Terminal(io.StringIO):
    """stdout as a person's terminal: what login checks before it starts."""

    def isatty(self) -> bool:
        return True


@contextlib.contextmanager
def no_hang(seconds: int = 10):
    """Fails the test (instead of hanging it) when the block waits on a FIFO."""
    def expired(*_):
        raise AssertionError("the write waited on a FIFO")
    previous = signal.signal(signal.SIGALRM, expired)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)


@contextlib.contextmanager
def opens_recorded():
    """Every open by path (os.open, io.open, open) is recorded, to find one that went through a link."""
    seen: list = []
    real_os_open, real_io_open = os.open, io.open

    def os_open(path, *args, **kwargs):
        seen.append(path)
        return real_os_open(path, *args, **kwargs)

    def io_open(path, *args, **kwargs):
        seen.append(path)
        return real_io_open(path, *args, **kwargs)

    with mock.patch("os.open", os_open), mock.patch("io.open", io_open), mock.patch("builtins.open", io_open):
        yield seen


class Team(unittest.TestCase):
    """A team folder of its own (WOUF_TEAM_DIR) with env/worker/logs, and a folder elsewhere for the links."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        top = Path(tmp.name).resolve()
        self.team, self.elsewhere = top / "team", top / "elsewhere"
        self.logs = self.team / "env" / "worker" / "logs"
        self.logs.mkdir(parents=True)
        (self.elsewhere / "logs").mkdir(parents=True)
        patcher = mock.patch.dict(os.environ, {"WOUF_TEAM_DIR": str(self.team)})
        patcher.start()
        self.addCleanup(patcher.stop)
        known = list(core.KNOWN)
        self.addCleanup(core.KNOWN.__setitem__, slice(None), known)
        core.register([SECRET])

    def elsewhere_files(self) -> dict:
        return {str(p.relative_to(self.elsewhere)): p.read_text() for p in sorted(self.elsewhere.rglob("*"))
                if p.is_file()}

    def link_cases(self, name: str) -> dict:
        """Each way a link stands in: at the file (to a file elsewhere, and dangling), at logs/, env/<id>/, env/."""
        def at_file() -> None:
            (self.elsewhere / name).write_text(UNCHANGED)
            (self.logs / name).symlink_to(self.elsewhere / name)

        def dangling() -> None:
            (self.logs / name).symlink_to(self.elsewhere / "appears.txt")

        def at_logs() -> None:
            self.logs.rmdir()
            self.logs.symlink_to(self.elsewhere / "logs")

        def at_member() -> None:
            self.logs.rmdir()
            self.logs.parent.rmdir()
            self.logs.parent.symlink_to(self.elsewhere)

        def at_env() -> None:
            (self.elsewhere / "env" / "worker" / "logs").mkdir(parents=True)
            self.logs.rmdir()
            self.logs.parent.rmdir()
            self.logs.parent.parent.rmdir()
            self.logs.parent.parent.symlink_to(self.elsewhere / "env")

        return {"file": at_file, "dangling file": dangling, "logs folder": at_logs, "env/<id> folder": at_member,
                "env folder": at_env}

    def assert_not_followed(self, before: dict, seen: list) -> None:
        self.assertEqual(self.elsewhere_files(), before, "a file elsewhere was written or appeared through the link")
        self.assertEqual([p for p in seen if through_link(p)], [], "a file was opened through the link")


class LoginEgressLogTest(Team):
    """bwrap.login: the proxy's log is put at env/<id>/logs/login-egress.log, replaced, never through a link."""

    def login(self, log: str = LOG) -> tuple[str, str]:
        """bwrap.login with the sandbox, the proxy and the check stood in for; (stdout, stderr)."""
        def proxy_down(spec, masks=()) -> None:
            Path(spec["stage"], "egress.log").write_text(log)

        ini = types.SimpleNamespace()
        out, err = Terminal(), io.StringIO()
        with mock.patch.object(sys, "stdin", Terminal()), \
                mock.patch.object(bwrap.engine, "pick_runner", return_value="fake"), \
                mock.patch.object(bwrap.engine, "uses_login", return_value=True), \
                mock.patch.object(bwrap.engine, "login_check", return_value=True), \
                mock.patch.object(bwrap, "get", return_value="true"), \
                mock.patch.object(bwrap, "bwrap_usable", return_value=True), \
                mock.patch.object(bwrap, "login_proxy", return_value={"allow": []}), \
                mock.patch.object(bwrap, "proxy_up"), \
                mock.patch.object(bwrap, "proxy_down", proxy_down), \
                mock.patch.object(bwrap, "in_box", return_value=subprocess.CompletedProcess([], 0)), \
                mock.patch.object(bwrap, "box_check"), \
                mock.patch.object(bwrap, "lead_log"), \
                mock.patch.object(bwrap, "display", return_value="Worker"), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), no_hang():
            bwrap.login(ini, "worker", {"runner": "fake"}, [])
        return out.getvalue(), err.getvalue()

    def test_a_link_at_the_log_or_at_a_folder_on_its_way_is_not_followed(self) -> None:
        for kind, plant in self.link_cases("login-egress.log").items():
            with self.subTest(link=kind):
                self.setUp()
                plant()
                before = self.elsewhere_files()
                with opens_recorded() as seen:
                    _, err = self.login()
                self.assert_not_followed(before, seen)
                said = [line for line in err.splitlines() if "login-egress.log" in line]
                self.assertEqual(len(said), 1, f"one line on stderr names the log not written: {err!r}")
                self.assertTrue(said[0].isprintable(), said)

    def test_a_fifo_at_the_log_is_refused_without_hanging(self) -> None:
        os.mkfifo(self.logs / "login-egress.log")
        _, err = self.login()
        self.assertIn("login-egress.log", err)
        self.assertTrue(Path(self.logs / "login-egress.log").is_fifo())

    def test_unchanged_a_regular_log_is_replaced_and_masked(self) -> None:
        (self.logs / "login-egress.log").write_text("an older login's log, a much longer one than the new log\n")
        out, err = self.login(LOG + f"key={SECRET}\n")
        self.assertEqual((self.logs / "login-egress.log").read_text(), LOG + "key=***\n")
        self.assertNotIn("login-egress.log", err)
        self.assertIn("login done", out)

    def test_unchanged_a_missing_log_is_created(self) -> None:
        self.login()
        self.assertEqual((self.logs / "login-egress.log").read_text(), LOG)
        self.assertEqual((self.logs / "login-egress.log").stat().st_mode & 0o777, 0o644 & ~self.umask())

    @staticmethod
    def umask() -> int:
        mask = os.umask(0)
        os.umask(mask)
        return mask


class LoginSetupTest(Team):
    """bwrap.login's own setup, in_box and make_box as they are (only the bwrap process stood in for): a link at
    env or env/<id> to a folder elsewhere makes no folder and no file there (review of T-15.r3)."""

    def real_login(self) -> str:
        """bwrap.login with the real in_box and make_box, the bwrap process and the proxy stood in for; stderr."""
        def proxy_down(spec, masks=()) -> None:
            Path(spec["stage"], "egress.log").write_text(LOG)

        err = io.StringIO()
        with mock.patch.object(sys, "stdin", Terminal()), \
                mock.patch.object(bwrap.engine, "pick_runner", return_value="fake"), \
                mock.patch.object(bwrap.engine, "uses_login", return_value=True), \
                mock.patch.object(bwrap.engine, "login_check", return_value=True), \
                mock.patch.object(bwrap, "get", return_value="true"), \
                mock.patch.object(bwrap, "bwrap_usable", return_value=True), \
                mock.patch.object(bwrap, "bwrap_version", return_value=(0, 8, 0)), \
                mock.patch.object(bwrap, "login_proxy", return_value={"allow": []}), \
                mock.patch.object(bwrap, "proxy_up"), mock.patch.object(bwrap, "proxy_down", proxy_down), \
                mock.patch.object(bwrap.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)), \
                mock.patch.object(bwrap, "lead_log"), mock.patch.object(bwrap, "display", return_value="Worker"), \
                contextlib.redirect_stdout(Terminal()), contextlib.redirect_stderr(err), no_hang():
            with contextlib.suppress(SystemExit):
                bwrap.login(types.SimpleNamespace(), "worker", {"runner": "fake"}, [])
        return err.getvalue()

    def elsewhere_tree(self) -> list:
        return sorted(str(p.relative_to(self.elsewhere)) for p in self.elsewhere.rglob("*"))

    def test_a_link_at_env_or_at_env_id_makes_nothing_elsewhere(self) -> None:
        for kind in ("env", "env/<id>"):
            with self.subTest(link=kind):
                self.setUp()
                self.logs.rmdir()
                self.logs.parent.rmdir()
                at = self.logs.parent if kind == "env/<id>" else self.logs.parent.parent
                if kind == "env":
                    at.rmdir()
                target = self.elsewhere / "planted"
                target.mkdir()
                at.symlink_to(target)
                before = self.elsewhere_tree()
                err = self.real_login()
                self.assertEqual(self.elsewhere_tree(), before, "a folder or a file appeared through the link")
                self.assertTrue(all(line.isprintable() for line in err.splitlines()), err)

    def test_unchanged_the_box_and_the_log_are_made_in_place(self) -> None:
        self.logs.rmdir()
        self.logs.parent.rmdir()
        self.real_login()
        box = self.logs.parent / "box"
        self.assertTrue(box.is_dir() and not box.is_symlink())
        self.assertEqual(box.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.logs / "login-egress.log").read_text(), LOG)


class RunLogMergeTest(Team):
    """run.merge_text and merge_log: the bot's receipt lines appended to <log_dir>/<member>.jsonl, never through a
    link, neither read nor written."""

    LINES = '{"outcome": "done", "n": 1}\n{"outcome": "done", "n": 2}\n'

    def merge(self, text: str | None = None, src: bool = False) -> str:
        """merge_text (or merge_log from a file) into env/worker/logs/worker.jsonl; what stderr got."""
        text = self.LINES if text is None else text
        err = io.StringIO()
        dst = self.logs / "worker.jsonl"
        with contextlib.redirect_stderr(err), no_hang():
            if src:
                source = self.team.parent / "receipts.jsonl"
                source.write_text(text)
                run.merge_log(source, dst, [SECRET])
            else:
                run.merge_text(text, dst, [SECRET])
        return err.getvalue()

    def test_a_link_at_the_log_or_at_a_folder_on_its_way_is_neither_read_nor_appended_through(self) -> None:
        for kind, plant in self.link_cases("worker.jsonl").items():
            for src in (False, True):
                with self.subTest(link=kind, merge_log=src):
                    self.setUp()
                    plant()
                    before = self.elsewhere_files()
                    with opens_recorded() as seen:
                        err = self.merge(src=src)
                    self.assert_not_followed(before, seen)
                    self.assertTrue(all(line.isprintable() for line in err.splitlines()), err)

    def test_a_link_to_a_log_elsewhere_is_not_read_for_its_lines(self) -> None:
        (self.elsewhere / "worker.jsonl").write_text(self.LINES)
        (self.logs / "worker.jsonl").symlink_to(self.elsewhere / "worker.jsonl")
        reads: list = []
        real = Path.read_text

        def read_text(path, *args, **kwargs):
            reads.append(path)
            return real(path, *args, **kwargs)

        with mock.patch.object(Path, "read_text", read_text), opens_recorded() as seen:
            self.merge()
        self.assertEqual([p for p in [*reads, *seen] if through_link(p) or Path(str(p)).is_symlink()], [])
        self.assertEqual((self.elsewhere / "worker.jsonl").read_text(), self.LINES)

    def test_a_fifo_at_the_log_is_refused_without_hanging(self) -> None:
        os.mkfifo(self.logs / "worker.jsonl")
        self.merge()
        self.assertTrue(Path(self.logs / "worker.jsonl").is_fifo())

    def test_unchanged_new_lines_are_appended_deduplicated_and_masked(self) -> None:
        (self.logs / "worker.jsonl").write_text('{"outcome": "done", "n": 1}\n')
        err = self.merge(self.LINES + f'{{"outcome": "done", "key": "{SECRET}"}}\n\n')
        self.assertEqual((self.logs / "worker.jsonl").read_text(),
                         self.LINES + '{"outcome": "done", "key": "***"}\n')
        self.assertEqual(err, "")
        self.merge(src=True)
        self.assertEqual((self.logs / "worker.jsonl").read_text().count('"n": 2'), 1, "no line twice")

    def test_unchanged_a_missing_log_and_its_folder_are_created(self) -> None:
        self.logs.rmdir()
        self.merge()
        self.assertEqual((self.logs / "worker.jsonl").read_text(), self.LINES)
        self.assertFalse(self.logs.is_symlink())

    def test_nothing_new_writes_nothing(self) -> None:
        (self.logs / "worker.jsonl").write_text(self.LINES)
        self.merge()
        self.assertEqual((self.logs / "worker.jsonl").read_text(), self.LINES)


class LogOwnFilesTest(unittest.TestCase):
    """bin/log run as a command on a team folder of its own: a link planted at one of its five own files (to a file
    elsewhere, and dangling) is refused with one line that names the file, no traceback, and the target untouched."""

    ORIGIN = "0123456789ab"
    EVENT = ("event", "add", "task.created", "--actor", "lead", "--task", "T-1", "--data", '{"title": "Example"}')

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        top = Path(tmp.name).resolve()
        self.team, self.elsewhere = top / "team", top / "elsewhere"
        for folder in (self.team / "events", self.team / "logs", self.team / "env", self.elsewhere, top / "store"):
            folder.mkdir(parents=True)
        (self.team / "logs" / "worker.jsonl").write_text(json.dumps(
            {"t": "2026-12-17T09:00:00+00:00", "who": "worker", "task": "T-1", "outcome": "done",
             "signal": "invoice migration", "ref": "", "cost": ""}) + "\n")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("WOUF_")}
        self.env.update(WOUF_TEAM_DIR=str(self.team), WOUF_SECRET_DIR=str(top / "store"), WOUF_SECRET_BACKEND="file",
                        WOUF_MASK="[]")
        self.top = top

    def log(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(LOG_BIN), *args], env=self.env, cwd=self.top, capture_output=True,
                              text=True, timeout=60)

    def cases(self) -> dict:
        """name -> (the file, what the target holds, the command, what is there before)."""
        events = self.team / "events"

        def own_lock() -> None:
            (events / ".lock").touch()

        def origin() -> None:
            own_lock()
            (events / "ORIGIN").write_text(self.ORIGIN + "\n")

        return {
            "events/.lock": (events / ".lock", UNCHANGED, self.EVENT, lambda: None),
            # A valid origin elsewhere: read through the link, it would name the event file.
            "events/ORIGIN": (events / "ORIGIN", "aaaaaaaaaaaa\n", self.EVENT, own_lock),
            "events/<origin>.jsonl": (events / f"{self.ORIGIN}.jsonl", UNCHANGED, self.EVENT, origin),
            "state.sqlite.lock": (self.team / "env" / "state.sqlite.lock", UNCHANGED, ("state", "check"), lambda: None),
            ".index.sqlite": (self.team / "logs" / ".index.sqlite", UNCHANGED, ("find", "invoice"), lambda: None),
        }

    def elsewhere_files(self) -> dict:
        return {p.name: p.read_bytes() for p in self.elsewhere.iterdir()}

    def test_a_link_at_one_of_logs_own_files_is_refused_and_its_target_untouched(self) -> None:
        for name in self.cases():
            for dangling in (False, True):
                with self.subTest(file=name, dangling=dangling):
                    self.setUp()
                    at, content, command, before = self.cases()[name]
                    before()
                    target = self.elsewhere / ("appears" if dangling else "target")
                    if not dangling:
                        target.write_text(content)
                    at.symlink_to(target)
                    files, events = self.elsewhere_files(), sorted(os.listdir(self.team / "events"))
                    done = self.log(*command)
                    self.assertNotEqual(done.returncode, 0, done.stdout)
                    self.assertNotIn("Traceback", done.stderr)
                    said = done.stderr.splitlines()
                    self.assertEqual(len(said), 1, done.stderr)
                    self.assertIn(at.name, said[0])
                    self.assertIn("link", said[0])
                    self.assertEqual(self.elsewhere_files(), files, "the target was created or changed")
                    self.assertTrue(at.is_symlink())
                    self.assertEqual(sorted(os.listdir(self.team / "events")), events, "an event file appeared")

    def read_cases(self) -> dict:
        """A member log or an event file that log reads, as a link (to a file elsewhere, and dangling): the commands
        that read it, and what the target holds (a receipt or an event that would be accepted read through it)."""
        receipt = json.dumps({"t": "2026-12-17T10:00:00+00:00", "who": "other", "task": "T-2", "outcome": "done",
                              "signal": "external receipt", "ref": "", "cost": ""}) + "\n"
        origin = "bbbbbbbbbbbb"
        event = json.dumps({"v": 1, "id": f"{origin}-1", "seq": 1, "t": "2026-12-17T10:00:00Z", "origin": origin,
                            "actor": "lead", "kind": "task.created", "task": "T-2", "data": {"title": "External"},
                            "scope": "local"}, separators=(",", ":")) + "\n"
        return {
            "logs/other.jsonl": (self.team / "logs" / "other.jsonl", receipt,
                                 [("find", "external"), ("state", "check")]),
            "events/<origin>.jsonl": (self.team / "events" / f"{origin}.jsonl", event,
                                      [("event", "check"), ("state", "check")]),
        }

    def test_a_link_at_a_member_log_or_event_file_is_not_read(self) -> None:
        for name, (_, _, commands) in self.read_cases().items():
            for command in commands:
                for dangling in (False, True):
                    with self.subTest(file=name, command=command, dangling=dangling):
                        self.setUp()
                        at, content, _ = self.read_cases()[name]
                        target = self.elsewhere / ("appears" if dangling else "target")
                        if not dangling:
                            target.write_text(content)
                        at.symlink_to(target)
                        files = self.elsewhere_files()
                        done = self.log(*command)
                        self.assertNotEqual(done.returncode, 0, done.stdout)
                        self.assertNotIn("Traceback", done.stderr)
                        said = done.stderr.splitlines()
                        self.assertEqual(len(said), 1, done.stderr)
                        self.assertIn(at.name, said[0])
                        self.assertIn("link", said[0])
                        self.assertNotIn("external", done.stdout.lower())
                        self.assertEqual(self.elsewhere_files(), files, "the target was created or changed")

    def test_unchanged_a_regular_member_log_or_event_file_is_read(self) -> None:
        for name, (_, _, commands) in self.read_cases().items():
            for command in commands:
                with self.subTest(file=name, command=command):
                    self.setUp()
                    at, content, _ = self.read_cases()[name]
                    at.write_text(content)
                    done = self.log(*command)
                    self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                    if command[0] == "find":
                        self.assertIn("external receipt", done.stdout)

    def test_unchanged_regular_files_are_used(self) -> None:
        for _ in range(2):
            done = self.log(*self.EVENT)
            self.assertEqual(done.returncode, 0, done.stderr)
        origin = (self.team / "events" / "ORIGIN").read_text().strip()
        self.assertEqual(len((self.team / "events" / f"{origin}.jsonl").read_text().splitlines()), 2)
        self.assertEqual(json.loads(done.stdout)["seq"], 2)
        self.assertEqual(self.log("state", "check").returncode, 0)
        for _ in range(2):
            found = self.log("find", "invoice")
            self.assertEqual(found.returncode, 0, found.stderr)
            self.assertIn("invoice migration", found.stdout)


class SqliteSwapTest(unittest.TestCase):
    """Codex, round 2 of T-39: own_open checked the file and closed its descriptor, then SQLite opened the path by
    name; a link swapped in between let both caches (state.sqlite, .index.sqlite) open the link's target. SQLite
    now opens without creating (mode=rw), and the file it opened must still be the checked one: a swap stops the
    command with one line, the target neither created nor changed, and the connection is closed."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        (self.top / "team").mkdir()
        (self.top / "elsewhere").mkdir()
        loader = SourceFileLoader("wouf_log_swap", str(LOG_BIN))
        self.log = module_from_spec(spec_from_loader(loader.name, loader))
        loader.exec_module(self.log)
        self.opened = []

    def target(self, name: str, dangling: bool) -> Path:
        target = self.top / "elsewhere" / f"{name.strip('.')}-{'appears' if dangling else 'target'}.sqlite"
        if not dangling:
            db = sqlite3.connect(target)
            db.execute("CREATE TABLE probe (secret TEXT)")
            db.execute("INSERT INTO probe VALUES ('from the target')")
            db.commit()
            db.close()
        return target

    def swapping(self, path: Path, target: Path):
        real = sqlite3.connect

        def connect(*args, **kwargs):  # the moment between the check and SQLite's open
            path.unlink()
            path.symlink_to(target)
            db = real(*args, **kwargs)
            self.opened.append(db)
            return db
        return connect

    def test_a_link_swapped_in_before_sqlite_opens_is_refused(self) -> None:
        for name, connect in (("state.sqlite", "state_connect"), (".index.sqlite", "index_connect")):
            for dangling in (False, True):
                with self.subTest(file=name, dangling=dangling):
                    path = self.top / "team" / name
                    path.unlink(missing_ok=True)
                    target = self.target(name, dangling)
                    before = target.read_bytes() if not dangling else None
                    err = io.StringIO()
                    with mock.patch.object(self.log.sqlite3, "connect", self.swapping(path, target)), \
                            contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
                        getattr(self.log, connect)(path)
                    said = err.getvalue().splitlines()
                    self.assertEqual(len(said), 1, err.getvalue())
                    self.assertIn(name, said[0])
                    self.assertIn("link", said[0])
                    self.assertNotIn("Traceback", err.getvalue())
                    if dangling:
                        self.assertFalse(target.exists(), "SQLite created the link's target")
                    else:
                        self.assertEqual(target.read_bytes(), before, "the target was changed")
                    for db in self.opened:  # a connection SQLite made is closed again
                        with self.assertRaises(sqlite3.ProgrammingError):
                            db.execute("SELECT 1")
                    self.opened.clear()

    def test_unchanged_both_caches_open_a_regular_file(self) -> None:
        for name, connect in (("state.sqlite", "state_connect"), (".index.sqlite", "index_connect")):
            with self.subTest(file=name):
                db = getattr(self.log, connect)(self.top / "team" / name)
                db.execute("CREATE TABLE IF NOT EXISTS t (x)")
                db.close()
                self.assertTrue((self.top / "team" / name).is_file())


if __name__ == "__main__":
    unittest.main()

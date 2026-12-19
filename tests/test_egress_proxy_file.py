"""core.egress_proxy_file (T-10): [egress] proxy is walked step by step without following a link, not even for
metadata, and a name the file system cannot look up is a refusal like any other (None), never an error that ends a
run, the prefix build, a login or doctor. core.egress_proxy_text (T-13): the text is read through the very path that
was checked, so a link swapped in for the file, or for a folder on its way, after the check is never followed, by the
readers that copy or run the program either (the bwrap stage, a login, the prefix build, container mode's proxy).
No bubblewrap needed."""

from __future__ import annotations

import configparser
import contextlib
import io
import os
import stat
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / ".agents" / "bin"))
from teamlib import bwrap, core, engine  # noqa: E402

CHECKED, OTHER = "# the checked proxy stand-in\n", "# another program, not the checked one\n"


def through_link(path) -> bool:
    """True when the path, or a folder on its way, is a link (looked up with lstat only)."""
    parts = Path(os.fsdecode(path)).parts
    return any(Path(*parts[:i + 1]).is_symlink() for i in range(1, len(parts)))


class EgressProxyFileTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "project"
        (self.root / "tools").mkdir(parents=True)
        (self.root / "tools" / "egress_proxy.py").write_text("# synthetic proxy stand-in\n")
        self.elsewhere = self.root.parent / "elsewhere"
        self.elsewhere.mkdir()
        (self.elsewhere / "egress_proxy.py").write_text("# synthetic proxy stand-in\n")
        (self.root / "tools" / "linked.py").symlink_to(self.elsewhere / "egress_proxy.py")
        (self.root / "linked").symlink_to(self.elsewhere)
        self.ini = configparser.ConfigParser()
        saved = core.PROJECT
        core.PROJECT = self.root
        self.addCleanup(setattr, core, "PROJECT", saved)

    def proxy(self, name: str):
        self.ini.read_dict({"egress": {"proxy": name}})
        return core.egress_proxy_file(self.ini)

    def test_a_link_at_the_file_or_at_a_folder_on_the_way_is_refused_without_being_followed(self) -> None:
        for name in ("tools/linked.py", "linked/egress_proxy.py", str(self.root / "linked" / "egress_proxy.py")):
            with self.subTest(proxy=name):
                real_stat = os.stat
                with mock.patch("os.stat", wraps=real_stat) as following:
                    self.assertIsNone(self.proxy(name))
                followed = [call.args[0] for call in following.call_args_list
                            if call.kwargs.get("follow_symlinks", True) and through_link(call.args[0])]
                self.assertEqual(followed, [], "a lookup followed a link")

    def test_a_name_too_long_for_the_file_system_is_a_refusal(self) -> None:
        # ENAMETOOLONG: one part over NAME_MAX, and a whole name over PATH_MAX.
        for name in ("tools/" + "a" * 300, "a" * 300, "/".join(["a"] * 2500), str(self.root / ("b/" * 2500))):
            with self.subTest(length=len(name)):
                self.assertIsNone(self.proxy(name))

    def test_any_lookup_error_is_a_refusal(self) -> None:
        with mock.patch("os.lstat", side_effect=PermissionError(13, "denied")), \
                mock.patch("os.stat", side_effect=PermissionError(13, "denied")):
            self.assertIsNone(self.proxy("tools/egress_proxy.py"))

    def test_unchanged_a_regular_file_below_the_project_is_the_proxy(self) -> None:
        here = self.root / "tools" / "egress_proxy.py"
        for name in ("tools/egress_proxy.py", "./tools//egress_proxy.py", str(here)):
            with self.subTest(proxy=name):
                self.assertEqual(self.proxy(name), here)

    def test_unchanged_everything_else_is_none(self) -> None:
        for name in ("", ".", "..", "../elsewhere/egress_proxy.py", "tools/../tools/egress_proxy.py",
                     str(self.elsewhere / "egress_proxy.py"), "tools/missing.py", "tools",
                     "tools/egress_proxy.py/x"):
            with self.subTest(proxy=name):
                self.assertIsNone(self.proxy(name))


class SwapBetweenCheckAndReadTest(unittest.TestCase):
    """After the check, tools/egress_proxy.py becomes a link to another file, or tools/ a link to another folder:
    what a reader gets is the checked file's text, or nothing (a refusal), never the other program."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "project"
        (self.root / "tools").mkdir(parents=True)
        (self.root / "tools" / "egress_proxy.py").write_text(CHECKED)
        self.elsewhere = self.root.parent / "elsewhere"
        self.elsewhere.mkdir()
        (self.elsewhere / "egress_proxy.py").write_text(OTHER)
        self.stage = Path(tmp.name).resolve() / "stage"
        (self.stage / "ctl").mkdir(parents=True)
        self.ini = configparser.ConfigParser()
        self.ini.read_dict({"egress": {"proxy": "tools/egress_proxy.py", "needs.fake": "api.example"}})
        saved = core.PROJECT, bwrap.EGRESS[:]
        core.PROJECT = self.root
        self.addCleanup(lambda: (setattr(core, "PROJECT", saved[0]), bwrap.EGRESS.__setitem__(slice(None), saved[1])))

    def swap(self, kind: str) -> None:
        tools = self.root / "tools"
        if kind == "file":
            (tools / "swap").symlink_to(self.elsewhere / "egress_proxy.py")
            os.replace(tools / "swap", tools / "egress_proxy.py")
        else:
            tools.rename(self.root / "tools.checked")
            tools.symlink_to(self.elsewhere)

    @contextlib.contextmanager
    def swapped_after_check(self, kind: str):
        """The swap, once, at the first of: the check returning, a reader's own second check (is_file) returning,
        or the first os.open, so it falls between the check and the read whatever the reader does in between."""
        done: list = []

        def swap() -> None:
            if not done:
                done.append(kind)
                self.swap(kind)

        real_check, real_is_file, real_open = core.egress_proxy_file, Path.is_file, os.open

        def check(ini):
            found = real_check(ini)
            swap()
            return found

        def is_file(path) -> bool:
            found = real_is_file(path)
            swap()
            return found

        def opening(*args, **kwargs):
            swap()
            return real_open(*args, **kwargs)

        with mock.patch.object(core, "egress_proxy_file", check), \
                mock.patch.object(bwrap, "egress_proxy_file", check, create=True), \
                mock.patch.object(Path, "is_file", is_file), mock.patch("os.open", opening), \
                contextlib.redirect_stderr(io.StringIO()):
            yield done

    def staged(self) -> str | None:
        program = self.stage / "ctl" / bwrap.PROGRAM
        return program.read_text() if program.exists() else None

    def assert_checked_or_refused(self, got, done: list) -> None:
        self.assertTrue(done, "the swap happened")
        self.assertIn(got, (CHECKED, None), "the reader got another program than the checked one")

    def test_the_helper_reads_the_checked_file_or_refuses_whenever_the_swap_comes(self) -> None:
        real_open, real_fstat = os.open, os.fstat
        for kind in ("file", "folder"):
            for when in range(1, 6):  # before the k-th os.open; past the last one: once the file is open
                with self.subTest(kind=kind, before_open=when):
                    self.setUp()
                    calls: list = []

                    def opening(*args, **kwargs):
                        calls.append(args[0])
                        if len(calls) == when and not swapped:  # once: fstat may have swapped already
                            swapped.append(self.swap(kind))
                        fd = real_open(*args, **kwargs)
                        opened.append(fd)
                        return fd

                    def fstat(fd):
                        if len(calls) < when and not swapped:
                            swapped.append(self.swap(kind))
                        return real_fstat(fd)

                    opened: list = []
                    swapped: list = []
                    with mock.patch("os.open", opening), mock.patch("os.fstat", fstat):
                        got = core.egress_proxy_text("tools/egress_proxy.py")
                    self.assertIn(got, (CHECKED, None))
                    # The opens: the project's folder, tools, the file. A swap before the swapped step's own open
                    # is refused; after it, the text comes through the descriptors already open.
                    if when <= {"folder": 2, "file": 3}[kind]:
                        self.assertIsNone(got, "a link swapped in on the way is refused")
                    else:
                        self.assertTrue(swapped or len(calls) >= when, "the swap happened")
                        self.assertEqual(got, CHECKED)
                    for fd in opened:
                        with self.assertRaises(OSError, msg="every descriptor is closed"):
                            real_fstat(fd)

    def test_the_bwrap_stage_copies_the_checked_file_or_refuses(self) -> None:
        for kind in ("file", "folder"):
            for check_inside in (False, True):  # the swap right after the run's check, or after the stage's own
                with self.subTest(kind=kind, swap_after_the_runs_check=check_inside):
                    self.setUp()
                    if not check_inside:
                        source = core.egress_proxy_file(self.ini)
                    with self.swapped_after_check(kind) as done:
                        if check_inside:
                            source = core.egress_proxy_file(self.ini)
                        bwrap.EGRESS[:] = [{"allow": [], "private": [], "source": str(source)}]
                        with contextlib.suppress(SystemExit):
                            bwrap.egress_stage(self.stage)
                    self.assert_checked_or_refused(self.staged(), done)

    def test_a_login_and_the_prefix_build_copy_the_checked_file_or_go_without_network(self) -> None:
        readers = {"login": lambda: bwrap.login_proxy(self.ini, "worker", "fake", self.stage),
                   "prefix build": lambda: bwrap.build_proxy(self.ini, [], self.stage)}
        for kind in ("file", "folder"):
            for name, reader in readers.items():
                with self.subTest(kind=kind, reader=name):
                    self.setUp()
                    with self.swapped_after_check(kind) as done:
                        lists = reader()
                    self.assert_checked_or_refused(self.staged(), done)
                    self.assertEqual(lists is None, self.staged() is None, "network only with the checked proxy")

    def test_container_mode_runs_the_checked_file_or_refuses(self) -> None:
        for kind in ("file", "folder"):
            with self.subTest(kind=kind):
                self.setUp()
                source = core.egress_proxy_file(self.ini)
                spec = {"where": {}, "run_labels": [], "image": "team-image", "container": "n",
                        "egress": {"in": "n-in", "out": "n-out", "proxy": "n-proxy", "allow": [],
                                   "source": str(source)}}
                created: list = []

                def sh(at, args, check=True):
                    if args[0] == "create":
                        created.append(args[args.index("-c") + 1])
                    return types.SimpleNamespace(returncode=0, stdout=engine.EGRESS_READY, stderr="")

                with mock.patch.object(engine, "sh", sh), mock.patch.object(engine, "egress_end"), \
                        self.swapped_after_check(kind) as done, contextlib.suppress(SystemExit):
                    engine.egress_up(spec)
                self.assert_checked_or_refused(created[0] if created else None, done)


class EgressProxyTextTest(EgressProxyFileTest):
    """core.egress_proxy_text keeps egress_proxy_file's outcomes: the checked file's text, else None."""

    def proxy(self, name: str):
        self.ini.read_dict({"egress": {"proxy": name}})
        found = core.egress_proxy_file(self.ini)
        text = core.egress_proxy_text(name)
        self.assertEqual(text, None if found is None else found.read_text())
        return found

    def test_any_lookup_error_is_a_refusal(self) -> None:
        with mock.patch("os.lstat", side_effect=PermissionError(13, "denied")), \
                mock.patch("os.stat", side_effect=PermissionError(13, "denied")), \
                mock.patch("os.open", side_effect=PermissionError(13, "denied")):
            self.assertIsNone(self.proxy("tools/egress_proxy.py"))

    def test_a_nul_in_the_name_is_a_refusal(self) -> None:
        self.assertIsNone(self.proxy("tools/egress\0proxy.py"))

    def test_a_fifo_is_refused_without_hanging(self) -> None:
        os.mkfifo(self.root / "tools" / "fifo")
        got: list = []
        reader = threading.Thread(target=lambda: got.append(core.egress_proxy_text("tools/fifo")), daemon=True)
        reader.start()
        reader.join(10)
        self.assertFalse(reader.is_alive(), "the read of a FIFO hung")
        self.assertEqual(got, [None])
        self.assertTrue(stat.S_ISFIFO(os.lstat(self.root / "tools" / "fifo").st_mode))

    def test_the_entry_is_checked_before_it_is_opened_for_reading(self) -> None:
        # A device driver may block in open despite O_NONBLOCK; the stand-in is a FIFO whose open ignores O_NONBLOCK.
        fifo, real_open, got = self.root / "tools" / "fifo", os.open, []
        os.mkfifo(fifo)

        def blocking(path, flags, *args, **kwargs):
            return real_open(path, flags & ~os.O_NONBLOCK, *args, **kwargs)

        reader = threading.Thread(target=lambda: got.append(core.egress_proxy_text("tools/fifo")), daemon=True)
        with mock.patch("os.open", blocking):
            reader.start()
            reader.join(10)
        hung = reader.is_alive()
        if hung:  # let the open return, so the thread ends
            os.close(real_open(fifo, os.O_WRONLY | os.O_NONBLOCK))
            reader.join(10)
        self.assertFalse(hung, "the helper opened the entry for reading before it checked its type")
        self.assertEqual(got, [None])

    def test_the_entry_read_is_the_one_checked(self) -> None:
        # Once the entry is checked a FIFO (a device's stand-in) takes its name: the read is the checked file's.
        name, real_fstat, swapped = self.root / "tools" / "egress_proxy.py", os.fstat, []

        def fstat(fd):
            found = real_fstat(fd)
            if stat.S_ISREG(found.st_mode) and not swapped:
                swapped.append(name.rename(self.root / "tools" / "checked.py"))
                os.mkfifo(name)
            return found

        got: list = []
        reader = threading.Thread(target=lambda: got.append(core.egress_proxy_text("tools/egress_proxy.py")),
                                  daemon=True)
        with mock.patch("os.fstat", fstat):
            reader.start()
            reader.join(10)
        self.assertFalse(reader.is_alive(), "the read hung on the entry swapped in")
        self.assertTrue(swapped)
        self.assertIn(got, (["# synthetic proxy stand-in\n"], [None]))

    def test_a_read_error_is_a_refusal(self) -> None:
        with mock.patch("os.read", side_effect=OSError(5, "I/O error")):
            self.assertIsNone(core.egress_proxy_text("tools/egress_proxy.py"))
        with mock.patch("os.open", side_effect=PermissionError(13, "denied")):
            self.assertIsNone(core.egress_proxy_text("tools/egress_proxy.py"))

    def test_without_dir_fd_the_name_is_checked_then_read(self) -> None:
        # The documented fallback (a platform whose os.open takes no dir_fd): today's check, then a read by name.
        with mock.patch.object(os, "supports_dir_fd", set()):
            self.assertEqual(core.egress_proxy_text("tools/egress_proxy.py"), "# synthetic proxy stand-in\n")
            self.assertIsNone(core.egress_proxy_text("tools/linked.py"))
            self.assertIsNone(core.egress_proxy_text("tools/egress\0proxy.py"))


class WithoutOPathOrProcTest(EgressProxyFileTest):
    """The fallback where O_PATH or /proc/self/fd is missing (macOS, the BSDs): lstat, an open by name with
    O_NOFOLLOW | O_NONBLOCK | O_NOCTTY, then the same file (st_dev, st_ino) once open; a swap in between is refused."""

    def fallbacks(self):
        class NoOPath:  # os as core sees it, without O_PATH
            def __getattr__(self, attr):
                if attr == "O_PATH":
                    raise AttributeError(attr)
                return getattr(os, attr)

        real_isdir = os.path.isdir
        no_proc = mock.patch("os.path.isdir", lambda p: p != "/proc/self/fd" and real_isdir(p))
        return {"no O_PATH": mock.patch.object(core, "os", NoOPath()), "no /proc/self/fd": no_proc}

    def swapped_read(self, fallback, swap) -> list:
        """egress_proxy_text under fallback, swap(name) run once right after the entry is found regular."""
        name, real_stat, real_fstat, done = self.root / "tools" / "egress_proxy.py", os.stat, os.fstat, []

        def after(found):
            if stat.S_ISREG(found.st_mode) and not done:
                done.append(name.rename(self.root / "tools" / "checked.py"))
                swap(name)
            return found

        got: list = []
        reader = threading.Thread(target=lambda: got.append(core.egress_proxy_text("tools/egress_proxy.py")),
                                  daemon=True)
        with fallback, mock.patch("os.stat", lambda *a, **k: after(real_stat(*a, **k))), \
                mock.patch("os.fstat", lambda fd: after(real_fstat(fd))):
            reader.start()
            reader.join(10)
        hung = reader.is_alive()
        if hung and stat.S_ISFIFO(os.lstat(name).st_mode):  # let the open return, so the thread ends
            os.close(os.open(name, os.O_WRONLY | os.O_NONBLOCK))
            reader.join(10)
        self.assertFalse(hung, "the read hung on the entry swapped in")
        self.assertTrue(done, "the swap did not happen")
        return got

    def test_the_fallback_reads_the_checked_file(self) -> None:
        for label, fallback in self.fallbacks().items():
            with self.subTest(label), fallback:
                self.assertEqual(core.egress_proxy_text("tools/egress_proxy.py"), "# synthetic proxy stand-in\n")
                self.assertIsNone(core.egress_proxy_text("tools/linked.py"))
                self.assertIsNone(core.egress_proxy_text("linked/egress_proxy.py"))

    def test_a_fifo_swapped_in_after_the_lstat_is_refused_without_hanging(self) -> None:
        for label, fallback in self.fallbacks().items():
            with self.subTest(label):
                self.assertEqual(self.swapped_read(fallback, os.mkfifo), [None])
                (self.root / "tools" / "egress_proxy.py").unlink()
                (self.root / "tools" / "checked.py").rename(self.root / "tools" / "egress_proxy.py")

    def test_another_regular_file_swapped_in_after_the_lstat_is_refused_by_its_identity(self) -> None:
        for label, fallback in self.fallbacks().items():
            with self.subTest(label):
                self.assertEqual(self.swapped_read(fallback, lambda name: name.write_text(OTHER)), [None])
                (self.root / "tools" / "checked.py").replace(self.root / "tools" / "egress_proxy.py")


if __name__ == "__main__":
    unittest.main()

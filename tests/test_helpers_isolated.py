"""Tests for brief T-43: the helpers team, log, secret, federate and project run isolated, like the guard (T-37).
Started the way a person or a bot starts them (python3 .agents/bin/NAME, without -I, from a copy of the pack in a
temporary folder), they re-execute themselves with -I before they import anything, so a module named like a
standard-library one (also an optional one, msvcrt) or a __future__.py in .agents/bin, a hostile PYTHONPATH or
PYTHONSTARTUP never runs; their own folder is not on sys.path (team loads teamlib by its path), and team update's
doctor bootstrap runs isolated too. Exit codes, output and stdin stay those of the helper without the planted files.
Every planted module leaves a marker file if it runs; the checks are exit codes, output shape and marker files,
never an environment or a value."""

from __future__ import annotations

import json
import os
import pty
import select
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env, writable_copy  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BIN = Path(".agents") / "bin"  # as a person names a helper, relative to the project
HELPERS = ("team", "log", "secret", "federate", "project")
# json and one other standard-library name each helper imports at its start (secret does not import json).
PLANTED = {"team": ("json", "re"), "log": ("json", "hmac"), "secret": ("json", "getpass"),
           "federate": ("json", "shutil"), "project": ("json", "subprocess")}
BRIEF = "Task: T-1\nClass: standard\nObjective: TO FILL\n"
STDIN_ECHO = "import sys; print(len(sys.stdin.read()))"
NAME = "T43_TEST_KEY"
VALUE = "not-a-real-value-t43"  # a test value of a file store in a temporary folder


def setUpModule() -> None:
    isolate_wouf_env()


def plant(folder: Path, names, markers: Path) -> None:
    """A module NAME.py in folder for each name, which leaves markers/NAME if Python ever runs it."""
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / f"{name}.py").write_text(f"open({str(markers / name)!r}, 'w').close()\n", encoding="utf-8")


class HelperCopy(unittest.TestCase):
    """A copy of the pack's .agents in a temporary project, a file secret store, a log folder and a home of its own."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name).resolve()
        self.root = root
        self.project, self.home, self.markers = root / "project", root / "home", root / "markers"
        self.store, self.logs = root / "store", root / "logs"
        for folder in (self.project, self.home, self.markers, self.logs):
            folder.mkdir(parents=True)
        writable_copy(ROOT / ".agents", self.project / ".agents",
                      ignore=shutil.ignore_patterns("__pycache__", "env", "logs", "events"))
        (self.project / "brief.md").write_text(BRIEF, encoding="utf-8")

    def env(self, **extra: str) -> dict:
        """The caller's environment without any PYTHON* variable (the suite's PYTHONPATH, say), plus extra."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        env.update(HOME=str(self.home), WOUF_SECRET_BACKEND="file", WOUF_SECRET_DIR=str(self.store),
                   WOUF_LOG_DIR=str(self.logs), **extra)
        return env

    def run_helper(self, name: str, args: tuple, stdin: str = "", *flags: str,
                   **extra: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, *flags, str(BIN / name), *args], input=stdin, capture_output=True,
                              text=True, env=self.env(**extra), cwd=self.project, timeout=120)

    def cases(self, name: str) -> list:
        """(label, args, stdin, exit code) of one helper: its help, an unknown command, and one that works."""
        common = [("help", ("--help",), "", 0), ("unknown", ("no-such-command",), "", 2)]
        own = {
            "team": [("hook payload on stdin", ("session", "end", "--claude"), "{}", 2),
                     ("unreadable payload on stdin", ("session", "end", "--claude"), "not json", 2)],
            "log": [("status", ("status",), "", 0)],
            "secret": [("list", ("list",), "", 0), ("set without a terminal", ("set", NAME), VALUE + "\n", 2)],
            "federate": [("verify without a file", ("verify",), "", 2)],
            "project": [("check finds what is missing", ("check", "brief.md"), "", 1)],
        }
        return common + own[name]

    @staticmethod
    def outcome(result: subprocess.CompletedProcess) -> tuple:
        return result.returncode, result.stdout, result.stderr

    def verdicts(self, name: str, *flags: str, **extra: str) -> dict:
        return {label: self.outcome(self.run_helper(name, args, stdin, *flags, **extra))
                for label, args, stdin, _ in self.cases(name)}

    def assert_no_marker(self) -> None:
        """No planted module ran; the markers are cleared, so the next helper's check stands on its own."""
        found = sorted(p.name for p in self.markers.iterdir())
        for path in self.markers.iterdir():
            path.unlink()
        self.assertEqual(found, [])


class IsolatedHelpersTest(HelperCopy):
    def test_exit_codes_and_output_are_those_of_a_run_with_dash_i(self) -> None:
        """Started without -I, each helper gives the exit code and output of a run with -I, from the same stdin."""
        for name in HELPERS:
            for label, args, stdin, code in self.cases(name):
                with self.subTest(helper=name, case=label):
                    plain = self.run_helper(name, args, stdin)
                    self.assertEqual(plain.returncode, code, plain.stderr)
                    self.assertEqual(self.outcome(plain), self.outcome(self.run_helper(name, args, stdin, "-I")))
                    if label == "help":
                        self.assertTrue(plain.stdout.strip(), "the usage text")
                        self.assertEqual(plain.stderr, "")

    def test_stdin_is_read_by_the_isolated_helper(self) -> None:
        """team session end --claude reads its hook payload from stdin: two payloads, two different refusals."""
        empty = self.run_helper("team", ("session", "end", "--claude"), "{}")
        broken = self.run_helper("team", ("session", "end", "--claude"), "not json")
        self.assertIn("hook requires a transcript path", empty.stderr)
        self.assertIn("invalid hook payload", broken.stderr)

    def test_modules_planted_in_bin_never_run(self) -> None:
        for name in HELPERS:
            with self.subTest(helper=name):
                clean = self.verdicts(name)
                folder = self.project / BIN
                plant(folder, PLANTED[name], self.markers)
                try:
                    self.assertEqual(self.verdicts(name), clean)
                    self.assert_no_marker()
                finally:
                    for module in PLANTED[name]:
                        (folder / f"{module}.py").unlink()

    def test_future_planted_in_bin_never_runs(self) -> None:
        """A __future__.py in .agents/bin: the helpers' first lines import nothing from their folder."""
        clean = {name: self.verdicts(name) for name in HELPERS}
        plant(self.project / BIN, ("__future__",), self.markers)
        for name in HELPERS:
            with self.subTest(helper=name):
                self.assertEqual(self.verdicts(name), clean[name])
                self.assert_no_marker()

    def test_hostile_pythonpath_and_pythonstartup_are_ignored(self) -> None:
        hostile = self.root / "hostile"
        plant(hostile, sorted({module for names in PLANTED.values() for module in names}), self.markers)
        (hostile / "teamlib").mkdir()
        (hostile / "teamlib" / "__init__.py").write_text(f"open({str(self.markers / 'teamlib')!r}, 'w').close()\n")
        startup = hostile / "startup.py"
        startup.write_text(f"open({str(self.markers / 'startup')!r}, 'w').close()\n", encoding="utf-8")
        for name in HELPERS:
            with self.subTest(helper=name):
                clean = self.verdicts(name)
                self.assertEqual(self.verdicts(name, PYTHONPATH=str(hostile), PYTHONSTARTUP=str(startup)), clean)
                self.assert_no_marker()

    def test_started_with_dash_i_ignores_site_customize_on_pythonpath(self) -> None:
        """Started as python3 -I .agents/bin/NAME, a hostile PYTHONPATH holding sitecustomize.py and usercustomize.py
        (Python's startup code, run before a helper's first line without -I) never runs, and team finds teamlib."""
        hostile = self.root / "hostile"
        plant(hostile, ("sitecustomize", "usercustomize", *sorted({m for n in PLANTED.values() for m in n})),
              self.markers)
        for name in HELPERS:
            with self.subTest(helper=name):
                clean = self.verdicts(name)
                self.assertEqual(self.verdicts(name, "-I", PYTHONPATH=str(hostile)), clean)
                self.assert_no_marker()

    def test_team_finds_its_own_teamlib(self) -> None:
        """The help lists the commands of teamlib's modules, with and without -I, and they come from the copy."""
        for flags in ((), ("-I",)):
            with self.subTest(flags=flags):
                result = self.run_helper("team", ("--help",), "", *flags)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("team session end", result.stdout)

    def test_failed_reexec_stops_with_one_line(self) -> None:
        """When the re-exec cannot start the interpreter, the helper stops with one line on stderr and a non-zero
        exit; it never runs unisolated (no usage text, no planted module)."""
        start = ("import runpy, sys; sys.executable = sys.argv[1]; sys.argv = sys.argv[2:]; "
                 "runpy.run_path(sys.argv[0], run_name='__main__')")
        missing = str(self.root / "no-such-python")
        plant(self.project / BIN, ("json",), self.markers)
        for name in HELPERS:
            with self.subTest(helper=name):
                result = subprocess.run([sys.executable, "-c", start, missing, str(BIN / name), "--help"],
                                        capture_output=True, text=True, env=self.env(), cwd=self.project, timeout=60)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(len(result.stderr.splitlines()), 1, result.stderr)
                self.assertTrue(result.stderr.startswith(f"{name}: "), result.stderr)
                self.assertIn("isolated", result.stderr)
                self.assertEqual(result.stdout, "")
                self.assert_no_marker()


class SecretTerminalTest(HelperCopy):
    """secret set still asks its own terminal; secret run still hands its stdin to the command."""

    def set_with_tty(self, *flags: str) -> int:
        pid, fd = pty.fork()
        if pid == 0:  # the child: the pty is its controlling terminal
            try:
                os.chdir(self.project)
                os.execve(sys.executable, [sys.executable, *flags, str(BIN / "secret"), "set", NAME], self.env())
            finally:
                os._exit(127)
        output, deadline = b"", time.monotonic() + 60
        # getpass flushes pending input when it turns echo off, so answer only after the prompt.
        while b"(hidden)" not in output and time.monotonic() < deadline:
            if select.select([fd], [], [], 1)[0]:
                try:
                    output += os.read(fd, 1024)
                except OSError:
                    break
        os.write(fd, (VALUE + "\n").encode())
        while time.monotonic() < deadline:
            if select.select([fd], [], [], 1)[0]:
                try:
                    chunk = os.read(fd, 1024)
                except OSError:
                    break
                if not chunk:
                    break
                output += chunk
        os.close(fd)
        _, status = os.waitpid(pid, 0)
        self.assertNotIn(VALUE.encode(), output, "the value must not be echoed")
        self.assertIn(b"(hidden)", output)
        return os.waitstatus_to_exitcode(status)

    def test_set_reads_the_terminal_and_run_passes_stdin(self) -> None:
        for flags in ((), ("-I",)):
            with self.subTest(flags=flags):
                shutil.rmtree(self.store, ignore_errors=True)
                self.assertEqual(self.set_with_tty(*flags), 0)
                self.assertEqual(self.run_helper("secret", ("has", NAME), "", *flags).returncode, 0)
                run = self.run_helper("secret", ("run", NAME, "--", sys.executable, "-c", STDIN_ECHO), "abc\n",
                                      *flags)
                self.assertEqual((run.returncode, run.stdout, run.stderr), (0, "4\n", ""))


class OptionalModulesTest(HelperCopy):
    """Python imports some modules only where they exist (msvcrt and _winapi on Windows, _scproxy on macOS), inside a
    try. Planted in .agents/bin under such a name, they never run: no helper looks for a module in its own folder."""

    OPTIONAL = ("msvcrt", "_winapi", "winreg", "nt", "_overlapped", "_scproxy")

    def test_optional_modules_planted_in_bin_never_run(self) -> None:
        clean = {name: self.verdicts(name, "-I") for name in HELPERS}
        plant(self.project / BIN, self.OPTIONAL, self.markers)
        for name in HELPERS:
            for flags in ((), ("-I",)):
                with self.subTest(helper=name, flags=flags):
                    verdicts = self.verdicts(name, *flags)
                    self.assert_no_marker()
                    self.assertEqual(verdicts, clean[name])


class PreloadedTeamlibCallerTest(HelperCopy):
    """A caller that loaded this pack's own teamlib and runs bin/team as __main__ (the doctor bootstrap of an older
    pack's team update) keeps its process and its patches: it already ran code from .agents/bin. A foreign teamlib
    gets no exemption: without -I, team re-executes itself isolated; with -I, it is refused."""

    RUN = ("import atexit, runpy, sys\nsys.path.insert(0, sys.argv[1])\nimport teamlib\n"
           "atexit.register(lambda: print('same process'))\nsys.argv = [sys.argv[2], '--help']\n"
           "runpy.run_path(sys.argv[0], run_name='__main__')\n")

    def caller(self, folder: Path, *flags: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, *flags, "-c", self.RUN, str(folder), str(self.project / BIN / "team")],
                              capture_output=True, text=True, env=self.env(), cwd=self.root, timeout=120)

    def test_the_packs_teamlib_preloaded_keeps_the_process(self) -> None:
        result = self.caller(self.project / BIN)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("team session end", result.stdout)
        self.assertIn("same process", result.stdout)

    def test_a_foreign_teamlib_preloaded_never_runs(self) -> None:
        evil = self.root / "evil"
        (evil / "teamlib").mkdir(parents=True)
        (evil / "teamlib" / "core.py").write_text(f"open({str(self.markers / 'core')!r}, 'w').close()\n")
        plain = self.caller(evil)
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertNotIn("same process", plain.stdout)
        self.assert_no_marker()
        isolated = self.caller(evil, "-I")
        self.assertNotEqual(isolated.returncode, 0)
        self.assertIn("team: refused: teamlib is not the copy next to this team", isolated.stderr)
        self.assert_no_marker()


class UpdateDoctorBootstrapTest(HelperCopy):
    """team update runs the installed pack's doctor through a bootstrap that patches the secret store read only. A
    json.py or msvcrt.py in .agents/bin never runs there either, and the store stays untouched."""

    # The caller loads teamlib by its path, as team does: its own imports never look into .agents/bin.
    CALL = ("import importlib.util, sys\nlib = sys.argv[1] + '/teamlib'\n"
            "spec = importlib.util.spec_from_file_location('teamlib', lib + '/__init__.py',\n"
            "                                              submodule_search_locations=[lib])\n"
            "sys.modules['teamlib'] = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(sys.modules['teamlib'])\n"
            "from teamlib import update\nupdate.doctor({key: [] for key in ('added', 'changed', 'retired', 'kept')})\n")

    def test_the_doctor_bootstrap_runs_isolated_and_read_only(self) -> None:
        bin_ = self.project / BIN
        plant(bin_, ("json", "msvcrt", "_winapi", "__future__"), self.markers)
        result = subprocess.run([sys.executable, "-I", "-c", self.CALL, str(bin_)], capture_output=True, text=True,
                                env=self.env(), cwd=self.project, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Running team doctor:", result.stdout)
        self.assertRegex(result.stdout, r"Update applied: .*; doctor (passed|failed \(exit 1\))\.")
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assert_no_marker()
        self.assertFalse(self.store.exists(), "the doctor's bootstrap keeps the secret store read only")


class OlderPackUpdateTest(HelperCopy):
    """team update from 0.2.3: the running updater is the older pack's, so its doctor bootstrap is frozen. It runs
    python3 -B -c DOCTOR without -I, loads teamlib, patches the secret store read only and runs the new team as
    __main__. The new team keeps that process, so the patch holds and the store is never created."""

    # main's DOCTOR before T-43 (ef7eb97, .agents/bin/teamlib/update.py), word for word.
    DOCTOR_0_2_3 = """import os, runpy, sys
from pathlib import Path
team = Path(sys.argv[1])
sys.path.insert(0, str(team.parent))
from teamlib import core
original = core.secrets_module
def readonly():
    store = original()
    base = os.environ.get('WOUF_SECRET_DIR') or os.path.join(
        os.environ.get('XDG_CONFIG_HOME') or os.path.expanduser('~/.config'), 'wouf', 'secrets')
    store.store_dir = lambda: Path(base).expanduser().resolve()
    return store
core.secrets_module = readonly
sys.argv = [str(team), 'doctor']
runpy.run_path(str(team), run_name='__main__')
"""

    def test_the_older_doctor_bootstrap_keeps_the_store_read_only(self) -> None:
        result = subprocess.run([sys.executable, "-B", "-c", self.DOCTOR_0_2_3, str(self.project / BIN / "team")],
                                capture_output=True, text=True, env=self.env(), cwd=self.project, timeout=120)
        self.assertIn(result.returncode, (0, 1), result.stderr)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertFalse(self.store.exists(), "the older doctor's read-only patch holds in the new team")


class LoadedAsModuleTest(HelperCopy):
    """Loaded through importlib (the tests, and helpers loading each other), a helper neither re-executes nor puts
    its folder before the standard library on sys.path."""

    LOAD = ("import json, os, sys\nfrom importlib.machinery import SourceFileLoader\n"
            "from importlib.util import module_from_spec, spec_from_loader\n"
            "before, pid = list(sys.path), os.getpid()\n"
            "loader = SourceFileLoader('wouf_' + sys.argv[2], sys.argv[1])\n"
            "loader.exec_module(module_from_spec(spec_from_loader('wouf_' + sys.argv[2], loader)))\n"
            "print(json.dumps({'pid': os.getpid() == pid, 'kept': sys.path[:len(before)] == before,\n"
            "                  'added': sys.path[len(before):]}))\n")

    def test_loading_a_helper_neither_execs_nor_hides_the_standard_library(self) -> None:
        for name in HELPERS:
            with self.subTest(helper=name):
                result = subprocess.run([sys.executable, "-c", self.LOAD, str(self.project / BIN / name), name],
                                        capture_output=True, text=True, env=self.env(), cwd=self.root, timeout=120)
                self.assertEqual(result.returncode, 0, result.stderr)
                report = json.loads(result.stdout.splitlines()[-1])
                self.assertEqual((report["pid"], report["kept"]), (True, True), report)
                self.assertEqual(report["added"], [], report)


if __name__ == "__main__":
    unittest.main()

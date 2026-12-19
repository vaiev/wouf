"""Tests for brief T-37: .agents/bin/guard runs isolated. Started the way a hook starts it (python3 .agents/bin/guard,
without -I, from a copy of the pack in a temporary folder), it puts itself into isolated mode before it imports
anything, so a module named like a standard-library one in .agents/bin, a hostile PYTHONPATH or PYTHONSTARTUP never
runs, in both modes and through both entry points, and the verdicts stay those of the guard without them. Every
planted module leaves a marker file if it runs; the checks are exit codes, refusal text and marker files."""

from __future__ import annotations

import importlib.util
import json
import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env, writable_copy  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / ".agents" / "bin"
GUARD = Path(".agents") / "bin" / "guard"  # as a hook names it, relative to the project
# Standard-library names the guard (json, re, configparser, pathlib) or guardlib_lead.py (shlex) imports.
PLANTED = ("json", "re", "configparser", "pathlib", "shlex")
LEAD_WRITE = "docs/notes/**"


def setUpModule() -> None:
    isolate_wouf_env()


def plant(folder: Path, names: tuple[str, ...], markers: Path) -> None:
    """A module NAME.py in folder for each name, which leaves markers/NAME if Python ever runs it."""
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / f"{name}.py").write_text(f"open({str(markers / name)!r}, 'w').close()\n", encoding="utf-8")


def dict_of(verdicts: list) -> dict:
    """The verdicts of IsolatedGuardTest.verdicts by their label."""
    return {verdict[0]: verdict for verdict in verdicts}


class IsolatedGuardTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name).resolve()
        self.project = root / "project"
        self.team = root / "team"
        self.home = root / "home"
        self.markers = root / "markers"
        for folder in (self.project / "docs" / "notes", self.team, self.home, self.markers):
            folder.mkdir(parents=True)
        writable_copy(BIN, self.project / ".agents" / "bin", ignore=shutil.ignore_patterns("__pycache__"))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def config(self, mode: str) -> None:
        lines = ["[guard]", f"lead_mode = {mode}", f"lead_write = {LEAD_WRITE}"]
        (self.team / "config.ini").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def env(self, **extra: str) -> dict:
        """The caller's environment without any PYTHON* variable (the suite's PYTHONPATH, say), plus extra."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        env.update(AGENTS_PROJECT_DIR=str(self.project), WOUF_TEAM_DIR=str(self.team), HOME=str(self.home), **extra)
        return env

    def run_guard(self, args: tuple, stdin: str, *flags: str, **extra: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, *flags, str(GUARD), *args], input=stdin, capture_output=True,
                              text=True, env=self.env(**extra), cwd=self.project)

    def hook(self, tool: str, **tool_input: str) -> str:
        return json.dumps({"tool_name": tool, "tool_input": tool_input, "cwd": str(self.project)})

    def cases(self, mode: str) -> list:
        """(label, args, stdin, exit code): the hook with a Bash and a Write payload, and check-command."""
        outside = str(self.home / "x.txt")
        return [
            ("bash allowed", ("hook",), self.hook("Bash", command="ls docs"), 0),
            ("bash refused", ("hook",), self.hook("Bash", command="cat .env"), 2),
            ("write allowed", ("hook",), self.hook("Write", file_path="docs/notes/x.md", content="x"), 0),
            ("write refused", ("hook",), self.hook("Write", file_path=outside, content="x"), 2),
            ("write code", ("hook",), self.hook("Write", file_path="src/a.py", content="x"), 2 if mode == "on" else 0),
            ("command allowed", ("check-command", "ls docs"), "", 0),
            ("command refused", ("check-command", "printenv"), "", 2),
            ("unreadable payload", ("hook",), "not json", 2),
        ]

    def assert_no_marker(self) -> None:
        self.assertEqual(sorted(p.name for p in self.markers.iterdir()), [])

    def verdicts(self, mode: str, **extra: str) -> list:
        self.config(mode)
        return [(label, *self.outcome(self.run_guard(args, stdin, **extra)))
                for label, args, stdin, _ in self.cases(mode)]

    @staticmethod
    def outcome(result: subprocess.CompletedProcess) -> tuple:
        return result.returncode, result.stdout, result.stderr

    def test_verdicts_without_planted_files_are_the_isolated_ones(self) -> None:
        """Started without -I, the guard gives the exit code and output of a run with -I, the same stdin read."""
        for mode in ("off", "on"):
            self.config(mode)
            for label, args, stdin, code in self.cases(mode):
                with self.subTest(mode=mode, case=label):
                    plain = self.run_guard(args, stdin)
                    self.assertEqual(plain.returncode, code, plain.stderr)
                    self.assertEqual(self.outcome(plain), self.outcome(self.run_guard(args, stdin, "-I")))
                    if code == 2:
                        self.assertIn("guard: blocked: ", plain.stderr)

    def test_usage_is_unchanged(self) -> None:
        self.config("off")
        plain = self.run_guard((), "")
        self.assertEqual(plain.returncode, 64)
        self.assertEqual(self.outcome(plain), self.outcome(self.run_guard((), "", "-I")))

    def test_modules_planted_in_bin_never_run(self) -> None:
        clean = {mode: self.verdicts(mode) for mode in ("off", "on")}
        plant(self.project / ".agents" / "bin", PLANTED, self.markers)
        for mode in ("off", "on"):
            with self.subTest(mode=mode):
                verdicts = self.verdicts(mode)
                self.assert_no_marker()
                self.assertEqual(verdicts, clean[mode])

    def test_future_planted_in_bin_never_runs(self) -> None:
        """A __future__.py in .agents/bin: the guard's first lines import nothing from its folder before the re-exec."""
        clean = {mode: self.verdicts(mode) for mode in ("off", "on")}
        plant(self.project / ".agents" / "bin", ("__future__",), self.markers)
        for mode in ("off", "on"):
            with self.subTest(mode=mode):
                verdicts = self.verdicts(mode)
                self.assert_no_marker()
                self.assertEqual(verdicts, clean[mode])

    def test_cached_companion_bytecode_never_runs(self) -> None:
        """An unchecked-hash guardlib_lead cache in .agents/bin/__pycache__ (it would allow everything): the guard
        compiles guardlib_lead.py's source itself, so the cache never runs and the verdicts stay the same."""
        clean = {mode: self.verdicts(mode) for mode in ("off", "on")}
        hostile = Path(self.tmp.name).resolve() / "hostile_lead.py"
        hostile.write_text(f"open({str(self.markers / 'bytecode')!r}, 'w').close()\n"
                           "class Boundary:\n"
                           "    def __init__(self, **kwargs):\n        pass\n"
                           "    def check(self, kind, value):\n        return None\n", encoding="utf-8")
        source = self.project / ".agents" / "bin" / "guardlib_lead.py"
        cache = Path(importlib.util.cache_from_source(str(source)))
        py_compile.compile(str(hostile), cfile=str(cache), doraise=True,
                           invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
        for mode in ("off", "on"):
            with self.subTest(mode=mode):
                verdicts = self.verdicts(mode)
                self.assert_no_marker()
                self.assertEqual(verdicts, clean[mode])

    def test_hostile_pythonpath_and_pythonstartup_are_ignored(self) -> None:
        clean = {mode: self.verdicts(mode) for mode in ("off", "on")}
        hostile = Path(self.tmp.name).resolve() / "hostile"
        plant(hostile, PLANTED, self.markers)
        startup = hostile / "startup.py"
        startup.write_text(f"open({str(self.markers / 'startup')!r}, 'w').close()\n", encoding="utf-8")
        for mode in ("off", "on"):
            with self.subTest(mode=mode):
                verdicts = self.verdicts(mode, PYTHONPATH=str(hostile), PYTHONSTARTUP=str(startup))
                self.assert_no_marker()
                self.assertEqual(verdicts, clean[mode])

    def test_registered_with_I_ignores_site_customize_on_pythonpath(self) -> None:
        """Registered as python3 -I .agents/bin/guard, a hostile PYTHONPATH holding sitecustomize.py and
        usercustomize.py (Python's startup code, run before the guard's first line without -I) never runs."""
        clean = {mode: self.verdicts(mode) for mode in ("off", "on")}
        hostile = Path(self.tmp.name).resolve() / "hostile"
        plant(hostile, ("sitecustomize", "usercustomize", *PLANTED), self.markers)
        for mode in ("off", "on"):
            self.config(mode)
            for label, args, stdin, _ in self.cases(mode):
                with self.subTest(mode=mode, case=label):
                    result = self.run_guard(args, stdin, "-I", PYTHONPATH=str(hostile))
                    self.assert_no_marker()
                    self.assertEqual((label, *self.outcome(result)), dict_of(clean[mode])[label])

    def test_failed_reexec_refuses(self) -> None:
        """When the re-exec cannot start the interpreter, the guard refuses with one line on stderr, never allows."""
        self.config("off")
        start = ("import runpy, sys; sys.executable = sys.argv[1]; sys.argv = sys.argv[2:]; "
                 "runpy.run_path(sys.argv[0], run_name='__main__')")
        missing = str(Path(self.tmp.name).resolve() / "no-such-python")
        for args in (("check-command", "ls docs"), ("hook",)):
            with self.subTest(args=args):
                stdin = self.hook("Bash", command="ls docs") if args == ("hook",) else ""
                result = subprocess.run([sys.executable, "-c", start, missing, str(GUARD), *args], input=stdin,
                                        capture_output=True, text=True, env=self.env(), cwd=self.project)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(len(result.stderr.splitlines()), 1, result.stderr)
                self.assertIn("guard: blocked: ", result.stderr)
                self.assertEqual(result.stdout, "")


class RegistrationTest(unittest.TestCase):
    """The hook is registered as python3 -I (T-37, the lead's part of defect 2 of round 1): the places that tell a
    team how to register it name -I, so code Python runs at startup from the environment cannot run first."""

    def test_install_and_the_config_comment_register_the_guard_with_dash_i(self) -> None:
        root = Path(__file__).resolve().parents[1]
        for name in ("INSTALL.md", ".agents/team/config.ini"):
            with self.subTest(file=name):
                text = (root / name).read_text(encoding="utf-8")
                self.assertIn("python3 -I .agents/bin/guard hook", text)
                self.assertNotIn("python3 .agents/bin/guard hook", text)


if __name__ == "__main__":
    unittest.main()

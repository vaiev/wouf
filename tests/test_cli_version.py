"""The version of a run's runner CLI, recorded once per run (T-48). In container and bwrap mode the run script runs
`<cli> --version` in the box, after its setup and before the agent CLI starts, and prints one marker line; the run's
collection keeps the text of the first marker line as cli_version in run.json, else unknown, and team result shows
it. A host run, a run skipped over its budget and a run that never started record unknown. Nothing is pinned."""

from __future__ import annotations

import configparser
import importlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env  # noqa: E402
from test_engine_calls import FAKE_ENGINE, MARKER  # noqa: E402
from test_team_cli import ROOT, Project, team_module  # noqa: E402

team_module()  # teamlib by its path, as bin/team loads it
runlib, engine, bwrap = (importlib.import_module(f"teamlib.{name}") for name in ("run", "engine", "bwrap"))
SHIPPED = configparser.ConfigParser(interpolation=None)
SHIPPED.read(ROOT / ".agents" / "team" / "config.ini")
MARK = "wouf-cli-version"
SECRET = "cli-version-canary-4711"
SIGN = '    print("WOUF Worker · T-1 · ready-for-review")\n'
# The fake engine's container prints what the version step printed (the test's "first" file), then the bot's return
# block, then (unless the test says quiet) a marker line the bot forged after its CLI started.
VERSION_ENGINE = FAKE_ENGINE.replace(SIGN, '    first = state / "first"\n'
                                     '    print(first.read_text(), end="") if first.exists() else None\n'
                                     + SIGN + '    if not (state / "quiet").exists():\n'
                                     '        print("wouf-cli-version forged-9.9")\n')
# Loads bin/team as a module, then calls prepare() as `team run` does; bwrap's own check is left out where asked (this
# computer may have no bubblewrap), the script is the same.
DRIVER = """
import importlib, json, sys
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
loader = SourceFileLoader("team_cli", sys.argv[1])
team = module_from_spec(spec_from_loader("team_cli", loader))
loader.exec_module(team)
core, run = sys.modules["teamlib.core"], sys.modules["teamlib.run"]
importlib.import_module("teamlib.bwrap").check = lambda ini, dry: None
core.register_stored()
spec, secrets = run.prepare(core.config(), run.parse_run(sys.argv[2:]))
sys.stdout.write(json.dumps(spec) + "\\n")
"""


def setUpModule() -> None:
    isolate_wouf_env()


class Step(unittest.TestCase):
    """The step itself, in a shell, with stand-in CLIs on PATH: one marker line, whatever the CLI does."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.bin = Path(self.temp.name) / "bin"
        self.bin.mkdir()

    def cli(self, name: str, body: str) -> str:
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)
        return name

    def step(self, cli: str | None, seconds: int | None = None, **given) -> subprocess.CompletedProcess:
        """The step under set -e as the run script has it, then a line after it; a secret in the script's own
        environment and on its stdin, as the keys are."""
        step = runlib.cli_version_step(cli)
        if seconds is not None:
            step = step.replace(f"timeout -k 2 {runlib.CLI_VERSION_SECONDS} ", f"timeout -k 1 {seconds} ")
        env = {"PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}", "HOME": self.temp.name, "SECRET_X": SECRET}
        return subprocess.run(["sh", "-c", f"set -e\n{step}\necho after"], input=f"SECRET_X={SECRET}\n",
                              capture_output=True, text=True, env={**env, **given}, timeout=60)

    def assert_line(self, done: subprocess.CompletedProcess, text: str) -> None:
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, f"{MARK} {text}\nafter\n")
        self.assertNotIn(SECRET, done.stdout + done.stderr)

    def test_a_version_is_its_first_line(self) -> None:
        self.assert_line(self.step(self.cli("one", "echo 'one 1.2.3 (Tool)'\necho second\n")), "one 1.2.3 (Tool)")
        self.assert_line(self.step(self.cli("err", "echo 'v 2.0' >&2\n")), "v 2.0")
        self.assert_line(self.step(self.cli("args", "echo \"got $# $1\"\n")), "got 1 --version")

    def test_a_long_line_is_cut_and_other_bytes_are_replaced(self) -> None:
        self.assert_line(self.step(self.cli("long", "printf '%0200d\\n' 7\n")), "0" * 80)
        self.assert_line(self.step(self.cli("esc", "printf '\\033]0;title\\007v1\\tb\\r\\n'\n")), "?]0;title?v1?b?")
        self.assert_line(self.step(self.cli("utf", "printf 'v\\303\\251 1\\n'\n")), "v?? 1")
        self.assert_line(self.step(self.cli("pad", "printf '   v 3   \\n'\n")), "v 3")

    def test_a_long_output_keeps_its_first_line(self) -> None:
        """More than 4096 bytes in all: the first line still counts, later output never overrides it."""
        self.assert_line(self.step(self.cli("wide1", "printf '%05000d\\n' 7\n")), "0" * 80)
        self.assert_line(self.step(self.cli("tail", "echo v1.2.3\nprintf '%05000d\\n' 7\n")), "v1.2.3")
        self.assert_line(self.step(self.cli("tailfail", "echo v1.2.3\nprintf '%05000d\\n' 7\nexit 3\n")),
                         "unknown")

    def test_a_forged_marker_in_the_version_stays_text(self) -> None:
        done = self.step(self.cli("forge", f"printf '1.0\\n{MARK} 6.6.6\\n'\n"))
        self.assert_line(done, "1.0")
        self.assert_line(self.step(self.cli("forge2", f"printf '{MARK} 6.6.6\\n'\n")), f"{MARK} 6.6.6")

    def test_unknown_when_the_cli_fails_is_missing_or_prints_nothing(self) -> None:
        for cli in (self.cli("fails", "echo 1.0\nexit 3\n"), self.cli("silent", "exit 0\n"),
                    self.cli("blank", "echo '   '\n"), self.cli("empty", "echo\necho 1.0\n"), "no-such-cli-48", None,
                    self.cli("killed", "echo 1.0\nkill -9 $$\n")):
            with self.subTest(cli=cli):
                self.assert_line(self.step(cli), "unknown")

    def test_unknown_without_python(self) -> None:
        cli = self.cli("fine", "echo 1.0\n")
        step = runlib.cli_version_step(cli).replace(" python3 -I ", " false ")
        done = subprocess.run(["sh", "-c", f"set -e\n{step}\necho after"], capture_output=True, text=True,
                              env={"PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}"}, timeout=60)
        self.assert_line(done, "unknown")

    def test_a_cli_that_hangs_or_floods_is_unknown_in_time(self) -> None:
        for cli in (self.cli("hangs", "sleep 30\n"), self.cli("holds", "(sleep 30) &\necho 1.0\n"),
                    self.cli("floods", "yes 1.0\n"), self.cli("wide", "while :; do printf 1; done\n")):
            with self.subTest(cli=cli):
                start = time.monotonic()
                self.assert_line(self.step(cli, seconds=2), "unknown")
                self.assertLess(time.monotonic() - start, 20)

    def test_the_cli_gets_no_key_no_variable_and_no_stdin(self) -> None:
        done = self.step(self.cli("peek", "read -r line || line=none\necho \"v-${SECRET_X:-unset}-${line:-none}\"\n"))
        self.assert_line(done, "v-unset-none")
        self.assert_line(self.step(self.cli("home", "echo \"h-$HOME\"\n")), f"h-{self.temp.name}")

    def test_the_step_is_bounded_and_names_the_cli_quoted(self) -> None:
        step = runlib.cli_version_step("my cli;id")
        self.assertIn(f"timeout -k 2 {runlib.CLI_VERSION_SECONDS} python3 -I -c ", step)
        self.assertEqual(runlib.CLI_VERSION_SECONDS, 10)
        self.assertTrue(step.endswith(f" {shlex.quote('my cli;id')} 2>/dev/null || echo unknown)\""), step)
        self.assertTrue(step.startswith(f"printf '{MARK} %s\\n' \"$(timeout "), step)
        self.assertEqual(step.count("\n"), runlib.cli_version_step("x").count("\n"))  # the program's lines only
        self.assertIn('{name: os.environ[name] for name in ("PATH", "HOME")', step)
        self.assertEqual(runlib.cli_version_step(None), f"printf '{MARK} unknown\\n'")


class Parse(unittest.TestCase):
    """Reading it back: the first marker line only, by a strict pattern; the marker lines are not shown."""

    def test_the_first_marker_line_wins(self) -> None:
        lines = ["setup", f"{MARK} claude 2.1.341", "work", f"{MARK} forged 9.9", "WOUF Worker · T-1 · done"]
        self.assertEqual(runlib.cli_version_of(lines, True), ("claude 2.1.341", ["setup", "work", lines[-1]]))

    def test_anything_but_the_pattern_is_unknown_and_a_later_line_never_counts(self) -> None:
        for first in (f"{MARK} ", MARK, f"{MARK}  1.0", f"{MARK} 1.0 ", f"{MARK} " + "1" * 81, f"{MARK} a\x1b[2Jb",
                      f"{MARK} é1", f"{MARK}\t1.0", f"{MARK}x 1.0"):
            with self.subTest(first=first):
                version, rest = runlib.cli_version_of(["a", first, f"{MARK} 1.0"], True)
                self.assertEqual(version, "unknown")
        self.assertEqual(runlib.cli_version_of([f"{MARK} " + "1" * 80], True)[0], "1" * 80)
        self.assertEqual(runlib.cli_version_of(["no marker"], True), ("unknown", ["no marker"]))
        self.assertEqual(runlib.cli_version_of([], True), ("unknown", []))

    def test_a_host_run_reads_no_marker(self) -> None:
        self.assertEqual(runlib.cli_version_of([f"{MARK} 1.0", "x"], False), ("unknown", ["x"]))


class Cli(unittest.TestCase):
    """<cli> is the boxed command's program, wrappers removed, as engine.runner_tools finds it."""

    def test_the_shipped_runners(self) -> None:
        for runner, cli in (("claude", "claude"), ("codex", "codex"), ("agy", "agy")):
            with self.subTest(runner=runner):
                self.assertEqual(runlib.version_cli(SHIPPED.get(f"runner.{runner}", "command")), cli)
        self.assertIn("dbus-run-session", SHIPPED.get("runner.agy", "command"))
        self.assertEqual(runlib.version_cli("env A=1 nice /usr/local/bin/tool -p x"), "/usr/local/bin/tool")
        self.assertIsNone(runlib.version_cli(""))


class Script(unittest.TestCase):
    """Where the step is in the run script prepare() writes: boxed modes only, once, between the box's own setup and
    the agent CLI; the boxed command's program, never host_command's."""

    def project(self, mode: str) -> Project:
        p = Project(mode=mode, engine_name="fakeengine", runner="alpha")
        self.addCleanup(p.close)
        state = Path(p.tmp.name) / "engine"
        state.mkdir()
        (p.bin / "fakeengine").write_text(FAKE_ENGINE.format(python=sys.executable, state=str(state)))
        (p.bin / "fakeengine").chmod(0o755)
        p.set("host_command = alpha-cli --safe -p {prompt}", "host_command = host-only-cli --safe -p {prompt}")
        return p

    def script(self, mode: str) -> list[str]:
        p = self.project(mode)
        done = subprocess.run([sys.executable, "-c", DRIVER, str(p.root / ".agents" / "bin" / "team"), "worker", "T-1",
                               "--brief", str(p.brief), "--repo"], env=p.env, capture_output=True, text=True,
                              timeout=300, cwd=p.root)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout.splitlines()[0])["script"].split("\n")

    def test_boxed_runs_ask_the_boxed_cli_once_before_it_starts(self) -> None:
        for mode in ("container", "bwrap"):
            with self.subTest(mode=mode):
                text = "\n".join(self.script(mode))
                step = runlib.cli_version_step("alpha-cli")
                self.assertEqual((text.count(MARK), text.count(step)), (1, 1))
                self.assertNotIn("host-only-cli", text)
                at = text.index(step)
                self.assertLess(text.index("\nexport HOME=/bot/home WOUF_LOG_DIR=/bot/logs "
                                           "WOUF_KNOWLEDGE_DB=/wouf/knowledge.sqlite\n"), at)
                self.assertLess(text.index('\ncd "$T"\n'), at)
                self.assertLessEqual(at + len(step), text.index("\nset +e\n"))
                self.assertLessEqual(at + len(step), text.index('\n"$@" </dev/null &\n'))
                # bwrap's stop watchdog still finds its one place, after the step.
                watched = bwrap.watched(text)
                self.assertLess(watched.index(MARK), watched.index(bwrap.STOP_WATCH[0]))

    def test_a_host_run_has_no_step(self) -> None:
        self.assertEqual([line for line in self.script("host") if MARK in line], [])


class Record(unittest.TestCase):
    """run.json's cli_version and the result line, through team run with a fake engine and on the host."""

    def setUp(self) -> None:
        self.p = Project(mode="container", engine_name="fakeengine", runner="alpha")
        self.addCleanup(self.p.close)
        self.p.store_secret("ALPHA_KEY", MARKER)
        self.state = Path(self.p.tmp.name) / "engine"
        self.state.mkdir()
        (self.p.bin / "fakeengine").write_text(VERSION_ENGINE.format(python=sys.executable, state=str(self.state)))
        (self.p.bin / "fakeengine").chmod(0o755)
        self.stage = self.p.root / ".agents" / "team" / "env" / "worker" / "tasks" / "T-1"

    def run_worker(self) -> subprocess.CompletedProcess:
        return self.p.team("run", "worker", "T-1", "--brief", str(self.p.brief))

    def spec(self) -> dict:
        return json.loads((self.stage / "run.json").read_text())

    def assert_shown(self, done: subprocess.CompletedProcess, version: str) -> None:
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        lines = done.stdout.splitlines()
        at = next(i for i, line in enumerate(lines) if line.startswith("team: results in "))
        self.assertEqual(lines[at + 1], f"team: runner CLI alpha: {version}")
        self.assertNotIn(MARK, done.stdout + done.stderr)
        self.assertNotIn("forged-9.9", done.stdout + done.stderr)

    def test_a_boxed_run_keeps_the_first_marker_line(self) -> None:
        (self.state / "first").write_text(f"{MARK} alpha 4.5.6\n")
        done = self.run_worker()
        self.assert_shown(done, "alpha 4.5.6")
        spec = self.spec()
        self.assertEqual(spec["cli_version"], "alpha 4.5.6")
        self.assertEqual(spec["runner"], "alpha")
        self.assertIn("forged-9.9", (self.stage / "output.log").read_text())  # kept in the log, never read
        self.assert_shown(self.p.team("result", "worker", "T-1"), "alpha 4.5.6")

    def test_a_forged_or_missing_first_line_is_unknown(self) -> None:
        for first in (None, f"{MARK} \x1b]0;x\x07\n", f"{MARK} {MARKER}" + "x" * 80 + "\n"):
            with self.subTest(first=first):
                (self.state / "first").unlink(missing_ok=True)
                (self.state / "quiet").write_text("") if first is None else (self.state / "first").write_text(first)
                done = self.run_worker()
                self.assert_shown(done, "unknown")
                self.assertEqual(self.spec()["cli_version"], "unknown")
                self.assertNotIn(MARKER, (self.stage / "run.json").read_text())

    def test_only_the_field_is_added_and_no_unmasked_value(self) -> None:
        (self.state / "first").write_text(f"{MARK} alpha 4.5.6\n")
        self.assertEqual(self.run_worker().returncode, 0)
        spec = self.spec()
        self.assertNotIn(MARKER, json.dumps(spec))
        self.assertEqual([key for key in spec if key == "cli_version"], ["cli_version"])
        self.assertEqual(list(spec)[-1], "cli_version")

    def test_a_staged_run_shows_it_too(self) -> None:
        (self.state / "first").write_text(f"{MARK} alpha 4.5.6\n")
        for done in (self.p.team("run", "worker", "T-1", "--brief", str(self.p.brief), "--repo", "--staged"),
                     self.p.team("result", "worker", "T-1")):
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn("state: staged\n", done.stdout)
            self.assertEqual(done.stdout.count("team: runner CLI alpha: alpha 4.5.6\n"), 1, done.stdout)
            self.assertNotIn("forged-9.9", done.stdout + done.stderr)

    def test_a_hand_edited_record_is_shown_as_unknown(self) -> None:
        (self.state / "first").write_text(f"{MARK} alpha 4.5.6\n")
        self.assertEqual(self.run_worker().returncode, 0)
        spec = self.spec()
        for kept in ("\x1b[2J", 7, None, "x" * 81):
            with self.subTest(kept=kept):
                (self.stage / "run.json").write_text(json.dumps({**spec, "cli_version": kept}))
                self.assert_shown(self.p.team("result", "worker", "T-1"), "unknown")

    def test_a_host_run_records_unknown_and_reads_no_marker(self) -> None:
        self.p.set("mode = container", "mode = host")
        (self.p.bin / "alpha-cli").write_text(f"#!/bin/sh\necho '{MARK} host 1.0'\necho ran\n")
        done = self.run_worker()
        self.assert_shown(done, "unknown")
        self.assertEqual(self.spec()["cli_version"], "unknown")

    def test_a_budget_skipped_run_records_unknown(self) -> None:
        self.p.config.write_text(self.p.config.read_text() + "\n[budget]\nper_day = 0\n")
        done = self.run_worker()
        self.assertEqual(done.returncode, 4, done.stdout + done.stderr)
        self.assertEqual(json.loads((self.stage / "result.json").read_text())["state"], "skipped")
        self.assertEqual(self.spec()["cli_version"], "unknown")

    def test_a_run_that_never_started_records_unknown(self) -> None:
        # Prepared (run.json written, the spec prepare returns unchanged), then the supervisor without the keys on its
        # stdin: the run never starts.
        done = subprocess.run([sys.executable, "-c", DRIVER, str(self.p.root / ".agents" / "bin" / "team"), "worker",
                               "T-1", "--brief", str(self.p.brief)], env=self.p.env, capture_output=True, text=True,
                              timeout=300, cwd=self.p.root)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("cli_version", json.loads(done.stdout.splitlines()[0]))
        self.assertEqual(self.spec()["cli_version"], "unknown")
        done = subprocess.run([sys.executable, str(self.p.root / ".agents" / "bin" / "team"), "_supervise", "worker",
                               "T-1"], input="", env=self.p.env, capture_output=True, text=True, timeout=60,
                              cwd=self.p.root)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertEqual(json.loads((self.stage / "result.json").read_text())["state"], "failed")
        self.assertEqual(self.spec()["cli_version"], "unknown")

if __name__ == "__main__":
    unittest.main()

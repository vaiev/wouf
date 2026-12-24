"""A runner CLI's pinned version (T-50): [runner.X] version names the one version of the agent CLI the team runs.
install may name it as {version}; the team image and the team prefix are built with it, so a new pin rebuilds them.
A boxed run asks the CLI once before the agent CLI starts (the step of T-48) and stops with exit 78 when the CLI
reports another version, unknown included. team doctor compares the pin with what the CLI says where the bots run.
Claude Code with --bare reads only ANTHROPIC_API_KEY: a run that would hand it the OAuth token stops before staging,
and team doctor names it."""

from __future__ import annotations

import configparser
import contextlib
import hashlib
import importlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env  # noqa: E402
from test_team_cli import ROOT, Project, team_module  # noqa: E402

team_module()  # teamlib by its path, as bin/team loads it
core, runlib, engine, bwrap, keyroute, upkeep = (importlib.import_module(f"teamlib.{name}") for name in
                                                 ("core", "run", "engine", "bwrap", "keyroute", "upkeep"))
SHIPPED = configparser.ConfigParser(interpolation=None)
SHIPPED.read(ROOT / ".agents" / "team" / "config.ini")
MARK = "wouf-cli-version"


def setUpModule() -> None:
    isolate_wouf_env()


def ini_of(text: str) -> configparser.ConfigParser:
    ini = configparser.ConfigParser(interpolation=None)
    ini.read_string(text)
    return ini


class Pin(unittest.TestCase):
    """The value, the install line and the comparison."""

    def test_a_pin_is_a_digit_then_letters_digits_and_dot_plus_minus(self) -> None:
        for good in ("2.1.352", "0.179.0", "1.6.0-beta.2", "1.0+build.7", "7"):
            with self.subTest(pin=good):
                self.assertEqual(core.runner_pin(ini_of(f"[runner.x]\nversion = {good}\n"), "x"), good)
        for bad in ("v2.1.352", "unknown", "latest", "1 2", "1;id", "1'", "1*", "1/2", "1" * 41, "-1", ".1", "1\\"):
            with self.subTest(pin=bad), self.assertRaises(SystemExit):
                core.runner_pin(ini_of(f"[runner.x]\nversion = {bad}\n"), "x")
        self.assertEqual(core.runner_pin(ini_of("[runner.x]\nversion =\n"), "x"), "")
        self.assertEqual(core.runner_pin(ini_of("[runner.x]\n"), "x"), "")
        self.assertEqual(core.runner_pin(ini_of("[runner.x]\n"), "missing"), "")
        self.assertEqual(core.runner_pin(ini_of("[runner.x]\n"), None), "")

    def test_install_takes_the_pin_and_stops_without_one(self) -> None:
        ini = ini_of("[runner.x]\ninstall = npm install -g tool@{version}\nversion = 1.2.3\n"
                     "[runner.y]\ninstall = npm install -g tool@{version}\nversion =\n"
                     "[runner.z]\ninstall = npm install -g tool\nversion = 1.2.3\n")
        self.assertEqual(core.install_line(ini, "x"), "npm install -g tool@1.2.3")
        self.assertEqual(core.install_line(ini, "z"), "npm install -g tool")
        with self.assertRaises(SystemExit):
            core.install_line(ini, "y")

    def test_the_comparison_takes_whole_words_only(self) -> None:
        for printed, pin in (("2.1.352 (Claude Code)", "2.1.352"), ("codex-cli 0.179.0", "0.179.0"),
                             ("agy v1.6.0", "1.6.0"), ("tool (1.2.3)", "1.2.3"), ("1.2.3", "1.2.3")):
            with self.subTest(printed=printed):
                self.assertTrue(core.pin_matches(printed, pin))
        for printed, pin in (("2.1.3520 (Claude Code)", "2.1.352"), ("12.1.352", "2.1.352"), ("unknown", "1.2.3"),
                             ("codex-cli0.179.0", "0.179.0"), ("1.2.3-rc1", "1.2.3"), ("vv1.2.3", "1.2.3"),
                             ("1.2.3", ""), ("", "1.2.3"), ("1x2x3", "1.2.3")):
            with self.subTest(printed=printed):
                self.assertFalse(core.pin_matches(printed, pin))

    def test_the_shipped_runners(self) -> None:
        for runner, package in (("claude", "@anthropic-ai/claude-code"), ("codex", "@openai/codex")):
            with self.subTest(runner=runner):
                pin = SHIPPED.get(f"runner.{runner}", "version")
                self.assertRegex(pin, core.PIN)
                self.assertEqual(core.install_line(SHIPPED, runner), f"npm install -g {package}@{pin}")
        self.assertEqual(SHIPPED.get("runner.agy", "version"), "")
        self.assertNotIn("{version}", SHIPPED.get("runner.agy", "install"))
        for runner in ("claude", "codex", "agy", "local"):
            with self.subTest(runner=runner):
                self.assertFalse(keyroute.bare_claude(SHIPPED.get(f"runner.{runner}", "command")))
                self.assertFalse(keyroute.bare_claude(SHIPPED.get(f"runner.{runner}", "host_command")))


class Recipe(unittest.TestCase):
    """The team image and the team prefix are built from the pinned install line; a new pin is a new recipe."""

    def test_the_update_plan_names_a_new_pin_and_keeps_unpinned_digests(self) -> None:
        update = importlib.import_module("teamlib.update")
        ini = ini_of("[runner.x]\ninstall = npm install -g x@{version}\nversion = 1.2.3\n"
                     "[runner.y]\ninstall = curl https://example.invalid/i.sh | sh\nversion =\n")
        with mock.patch.object(update.engine, "image_runners", lambda ini: ({"x", "y"}, [])), \
                mock.patch.object(update.engine, "image_tools", lambda ini, runners: []):
            before = update.recipe_parts(ini)
            ini.set("runner.x", "version", "1.2.4")
            after = update.recipe_parts(ini)
        digest = hashlib.sha256(b"curl https://example.invalid/i.sh | sh").hexdigest()
        self.assertEqual([part for part in before.values() if isinstance(part, dict) and "y" in part][0]["y"], digest)
        self.assertNotEqual(before, after)

    def project(self, mode: str) -> Project:
        p = Project(mode=mode, runner="alpha")
        self.addCleanup(p.close)
        p.set("[runner.alpha]\ninstall =\n", "[runner.alpha]\ninstall = npm install -g alpha@{version}\nversion = 1.2.3\n")
        return p

    def recipes(self, p: Project) -> tuple:
        code = ("import importlib, json, sys\nfrom importlib.machinery import SourceFileLoader\n"
                "from importlib.util import module_from_spec, spec_from_loader\n"
                "loader = SourceFileLoader('team_cli', sys.argv[1])\n"
                "team = module_from_spec(spec_from_loader('team_cli', loader))\nloader.exec_module(team)\n"
                "core = sys.modules['teamlib.core']\nini = core.config()\n"
                "engine, bwrap = sys.modules['teamlib.engine'], importlib.import_module('teamlib.bwrap')\n"
                "print(json.dumps([engine.recipe(ini), bwrap.prefix_recipe(ini)[0]]))\n")
        done = subprocess.run([sys.executable, "-c", code, str(p.root / ".agents" / "bin" / "team")], env=p.env,
                              capture_output=True, text=True, timeout=120, cwd=p.root)
        return done

    def test_the_pinned_line_is_built_and_a_new_pin_is_a_new_recipe(self) -> None:
        p = self.project("container")
        done = self.recipes(p)
        self.assertEqual(done.returncode, 0, done.stderr)
        image, prefix = json.loads(done.stdout)
        self.assertIn("RUN npm install -g alpha@1.2.3\n", image)
        self.assertIn("npm install -g alpha@1.2.3", prefix)
        p.set("version = 1.2.3", "version = 1.2.4")
        image2, prefix2 = json.loads(self.recipes(p).stdout)
        self.assertNotEqual(image, image2)
        self.assertIn("npm install -g alpha@1.2.4", prefix2)

    def test_install_with_version_and_no_pin_stops_the_build(self) -> None:
        p = self.project("container")
        p.set("version = 1.2.3", "version =")
        done = self.recipes(p)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("install names {version}: set [runner.alpha] version", done.stderr)


class Step(unittest.TestCase):
    """The pinned step in a shell, with a stand-in CLI: it goes on when the CLI names the pin, else it stops with
    exit 78 before the line after it; the shell's comparison is core.pin_matches."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.bin = Path(self.temp.name) / "bin"
        self.bin.mkdir()

    def step(self, printed: str | None, pin: str, cli: str = "tool") -> subprocess.CompletedProcess:
        path = self.bin / "tool"
        path.write_text("#!/bin/sh\n" + (f"printf '%s\\n' {printed!r}\n" if printed is not None else "exit 3\n"))
        path.chmod(0o755)
        step = runlib.cli_version_step(cli, pin)
        env = {"PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}", "HOME": self.temp.name}
        return subprocess.run(["sh", "-c", f"set -e\n{step}\necho after"], capture_output=True, text=True, env=env,
                              timeout=60)

    def test_the_pin_goes_on_and_another_version_stops(self) -> None:
        done = self.step("2.1.352 (Claude Code)", "2.1.352")
        self.assertEqual((done.returncode, done.stdout), (0, f"{MARK} 2.1.352 (Claude Code)\nafter\n"))
        done = self.step("2.1.353 (Claude Code)", "2.1.352")
        self.assertEqual(done.returncode, runlib.PIN_EXIT)
        self.assertEqual(done.stdout, f"{MARK} 2.1.353 (Claude Code)\nwouf-cli-pin the runner CLI does not report "
                                      "version 2.1.352, which [runner] version pins; the agent CLI did not start\n")

    def test_unknown_and_no_cli_stop(self) -> None:
        self.assertEqual(self.step(None, "1.2.3").returncode, runlib.PIN_EXIT)
        self.assertEqual(self.step("1.2.3", "1.2.3", cli="no-such-cli-50").returncode, runlib.PIN_EXIT)
        no_cli = subprocess.run(["sh", "-c", f"set -e\n{runlib.cli_version_step(None, '1.2.3')}\necho after"],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual((no_cli.returncode, no_cli.stdout.splitlines()[0]), (runlib.PIN_EXIT, f"{MARK} unknown"))

    def test_the_shell_compares_as_pin_matches(self) -> None:
        for printed in ("1.2.3", "v1.2.3", "tool (1.2.3)", "tool 1.2.3 x", "1.2.3x", "x1.2.3", "1.2.30", "11.2.3",
                        "1x2x3", "tool-1.2.3", "  1.2.3  ", "tool\t1.2.3", "(v1.2.3)", "1.2.3,", "1.2.3*", "*"):
            with self.subTest(printed=printed):
                done = self.step(printed, "1.2.3")
                shown = done.stdout.splitlines()[0][len(MARK) + 1:]
                self.assertEqual(done.returncode == 0, core.pin_matches(shown, "1.2.3"), done.stdout)

    def test_without_a_pin_the_step_is_that_of_t48(self) -> None:
        self.assertEqual(runlib.cli_version_step("tool", ""), runlib.cli_version_step("tool"))
        self.assertEqual(runlib.cli_version_steps(True, "tool -p x", ""), runlib.cli_version_steps(True, "tool -p x"))
        self.assertEqual(runlib.cli_version_steps(False, "tool -p x", "1.2.3"), [])  # a host run has no step

    def test_a_stop_before_the_agent_cli_starts_never_starts_it(self) -> None:
        """The container's first process ignores TERM while it has no trap: a stop before the agent CLI started was
        lost, the CLI started, and the engine's kill 20 seconds later took the results with it. The engine puts
        STOP_EARLY before the run script: the script runs on, and its launch line starts a stand-in that ends 143."""
        spec = {"container": "c", "run_labels": [], "network": "n", "cpus": "1", "memory": "1g", "storage": "s",
                "image": "i", "script": "SCRIPT", "argv": ["cli", "a b"], "where": {"engine": "docker"}}
        words = runlib.box_command(spec)
        self.assertEqual([word for word in words if "SCRIPT" in word], [engine.STOP_EARLY + "SCRIPT"])
        source = (ROOT / ".agents/bin/teamlib/run.py").read_text(encoding="utf-8")
        launch = ['"$@" </dev/null &', "p=$!", "trap 'kill -TERM \"$p\" 2>/dev/null' TERM"]  # run.py's own lines
        self.assertIn(", ".join(json.dumps(line) for line in launch), source, "the launch lines as run.py has them")
        for shell in ("sh", "dash", "bash"):
            if not shutil.which(shell):
                continue
            for stopped in (True, False):
                with self.subTest(shell=shell, stopped=stopped):
                    with tempfile.TemporaryDirectory() as tmp:  # the script goes on once the file `go` is there
                        script = engine.STOP_EARLY + "\n".join([
                            "set -e", f"echo ready; while [ ! -e {tmp}/go ]; do sleep 0.1; done", "set +e", *launch,
                            'wait "$p"; code=$?', 'echo "code=$code"'])
                        run = subprocess.Popen([shell, "-c", script, "sh", "sh", "-c", "echo STARTED"],
                                               stdout=subprocess.PIPE, text=True)
                        self.assertEqual(run.stdout.readline(), "ready\n")
                        if stopped:
                            run.send_signal(signal.SIGTERM)
                        Path(tmp, "go").touch()
                        rest = run.communicate(timeout=60)[0].split()
                    self.assertEqual(rest, ["code=143"] if stopped else ["STARTED", "code=0"])

    def test_a_pin_that_is_no_version_never_reaches_the_script(self) -> None:
        for bad in ("1' ; id ; '", "1*", "unknown"):
            with self.subTest(pin=bad), self.assertRaises(SystemExit):
                runlib.cli_version_step("tool", bad)


class Run(unittest.TestCase):
    """team run: the pinned step in the script of a boxed run; a bad pin stops before anything is staged."""

    DRIVER = ("import importlib, json, sys\nfrom importlib.machinery import SourceFileLoader\n"
              "from importlib.util import module_from_spec, spec_from_loader\n"
              "loader = SourceFileLoader('team_cli', sys.argv[1])\n"
              "team = module_from_spec(spec_from_loader('team_cli', loader))\nloader.exec_module(team)\n"
              "core, run = sys.modules['teamlib.core'], sys.modules['teamlib.run']\n"
              "importlib.import_module('teamlib.bwrap').check = lambda ini, dry: None\ncore.register_stored()\n"
              "spec, secrets = run.prepare(core.config(), run.parse_run(sys.argv[2:]))\n"
              "sys.stdout.write(json.dumps(spec) + '\\n')\n")

    def prepare(self, p: Project) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-c", self.DRIVER, str(p.root / ".agents" / "bin" / "team"), "worker",
                               "T-1", "--brief", str(p.brief), "--repo"], env=p.env, capture_output=True, text=True,
                              timeout=300, cwd=p.root)

    def test_a_boxed_run_carries_the_pinned_step(self) -> None:
        p = Project(mode="bwrap", runner="alpha")
        self.addCleanup(p.close)
        p.set("[runner.alpha]\ninstall =\n", "[runner.alpha]\ninstall =\nversion = 1.2.3\n")
        done = self.prepare(p)
        self.assertEqual(done.returncode, 0, done.stderr)
        script = json.loads(done.stdout.splitlines()[0])["script"]
        self.assertEqual(script.count(runlib.cli_version_step("alpha-cli", "1.2.3")), 1)
        self.assertEqual(script.count(MARK), 1)

    def test_a_bad_pin_stops_before_the_stage(self) -> None:
        p = Project(mode="bwrap", runner="alpha")
        self.addCleanup(p.close)
        p.set("[runner.alpha]\ninstall =\n", "[runner.alpha]\ninstall =\nversion = latest\n")
        done = self.prepare(p)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("[runner.alpha] version 'latest' is not a version", done.stderr)
        self.assertFalse(list((p.root / ".agents" / "team" / "env").glob("*/tasks/T-1/run.lock")))


class Bare(unittest.TestCase):
    """claude --bare reads ANTHROPIC_API_KEY only: it never gets the OAuth token."""

    def test_which_commands_are_bare_claude(self) -> None:
        for command in ("claude --bare -p {prompt}", "claude -p {prompt} --bare", "/usr/local/bin/claude --bare -p x",
                        "env A=1 claude --bare -p x", "sh -c 'exec claude --bare -p x'",
                        "sh -c 'exec \"$0\" --bare \"$@\"' claude -p {prompt}", "timeout 3h claude --bare -p {prompt}",
                        "nice -n 5 claude --bare -p x", "env -u X claude --bare -p x", "stdbuf -oL claude --bare -p x",
                        "bash -c 'claude --bare -p \"$1\"' x {prompt}", "npx @anthropic-ai/claude-code --bare -p x",
                        "claude --ba''re -p x", "claude --b\\are -p x", "bash -c \"claude --ba''re -p \\\"\\$0\\\"\" {prompt}",
                        "bash -c 'claude --ba\"\"re -p x'"):
            with self.subTest(command=command):
                self.assertTrue(keyroute.bare_claude(command))
        for command in ("claude -p {prompt}", "codex exec --bare {prompt}", "claude --barely -p x",
                        "claude --no-bare -p x", "claude-bare -p x", "", None):
            with self.subTest(command=command):
                self.assertFalse(keyroute.bare_claude(command))

    def test_the_token_is_never_chosen_for_bare_claude(self) -> None:
        auth, bare = ["CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY"], "claude --bare -p x"
        both = {"CLAUDE_CODE_OAUTH_TOKEN": "t", "ANTHROPIC_API_KEY": "k"}
        self.assertEqual(keyroute.key_choice(None, auth, both, bare), "ANTHROPIC_API_KEY")
        self.assertEqual(keyroute.key_choice(None, auth, both, "claude -p x"), "CLAUDE_CODE_OAUTH_TOKEN")
        self.assertEqual(keyroute.key_choice(None, auth, {"CLAUDE_CODE_OAUTH_TOKEN": "t"}, "claude -p x"),
                         "CLAUDE_CODE_OAUTH_TOKEN")
        with self.assertRaises(SystemExit):
            keyroute.key_choice(None, auth, {"CLAUDE_CODE_OAUTH_TOKEN": "t"}, bare)

    def test_a_run_stops_before_staging(self) -> None:
        p = Project(mode="host", runner="alpha")
        self.addCleanup(p.close)
        p.set("host_command = alpha-cli --safe -p {prompt}", "host_command = claude --bare -p {prompt}")
        p.set("auth = ALPHA_KEY\nmcp_arg = --mcp-config", "auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY\n"
                                                          "mcp_arg = --mcp-config")
        p.store_secret("CLAUDE_CODE_OAUTH_TOKEN", "oauth-canary-5050")
        done = p.team("run", "worker", "T-1", "--brief", str(p.brief))
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("claude --bare reads neither CLAUDE_CODE_OAUTH_TOKEN nor a login", done.stderr)
        self.assertNotIn("oauth-canary-5050", done.stdout + done.stderr)
        self.assertFalse(list((p.root / ".agents" / "team" / "env").glob("*/tasks/T-1")))
        p.store_secret("ANTHROPIC_API_KEY", "api-canary-5050")
        plan = p.team("run", "worker", "T-1", "--brief", str(p.brief), "--dry-run")
        self.assertEqual(plan.returncode, 0, plan.stderr)


    def test_a_host_run_hands_bare_claude_no_token_from_anywhere(self) -> None:
        p = Project(mode="host", runner="alpha")
        self.addCleanup(p.close)
        (p.bin / "claude").write_text('#!/bin/sh\n[ -n "${CLAUDE_CODE_OAUTH_TOKEN+x}" ] && echo TOKEN-IN-ENV\n'
                                      'echo bare-ran\n')
        (p.bin / "claude").chmod(0o755)
        p.set("host_command = alpha-cli --safe -p {prompt}", "host_command = claude --bare -p {prompt}")
        p.set("auth = ALPHA_KEY\nmcp_arg = --mcp-config", "auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY\n"
                                                          "mcp_arg = --mcp-config")
        p.store_secret("CLAUDE_CODE_OAUTH_TOKEN", "oauth-canary-5052")
        p.store_secret("ANTHROPIC_API_KEY", "api-canary-5052")
        connectors = p.root / ".agents" / "team" / "connectors"
        connectors.mkdir(parents=True, exist_ok=True)
        (connectors / "needs-token.md").write_text("---\nname: needs-token\nkind: mcp\nsecrets: CLAUDE_CODE_OAUTH_TOKEN"
                                                   "\n---\n\n```json\n{\"command\": \"true\"}\n```\n")
        worker = p.bot_file("worker")
        worker.write_text(worker.read_text().replace("connectors: none", "connectors: needs-token"))
        done = p.team("run", "worker", "T-1", "--brief", str(p.brief), CLAUDE_CODE_OAUTH_TOKEN="oauth-canary-env")
        logs = "".join(path.read_text(errors="replace") for path in (p.root / ".agents" / "team" / "env").rglob("*")
                       if path.is_file() and path.suffix in (".log", ".json", ".md"))
        self.assertIn("bare-ran", done.stdout + done.stderr + logs)
        self.assertNotIn("TOKEN-IN-ENV", done.stdout + done.stderr + logs)


class Doctor(unittest.TestCase):
    """team doctor (host mode here): the pin against what the CLI says, a {version} without a pin, a bare claude."""

    def project(self, printed: str) -> Project:
        p = Project(mode="host", runner="alpha")
        self.addCleanup(p.close)
        (p.bin / "alpha-cli").write_text(f"#!/bin/sh\n[ \"$1\" = --version ] && echo '{printed}' && exit 0\necho ran\n")
        return p

    def doctor(self, p: Project) -> str:
        return p.team("doctor").stdout

    def test_the_pin_is_compared_with_the_cli(self) -> None:
        p = self.project("alpha 1.2.3")
        p.set("[runner.alpha]\ninstall =\n", "[runner.alpha]\ninstall =\nversion = 1.2.3\n")
        self.assertIn("ok   alpha CLI reports version 1.2.3, the pin\n", self.doctor(p))
        p.set("version = 1.2.3", "version = 1.2.4")
        out = self.doctor(p)
        # T-79: a CLI that updated itself kept a team in host mode from ever reading "all good".
        self.assertIn("note alpha CLI reports 'alpha 1.2.3', not 1.2.4, the pin: host runs do not check it; the pin counts "
                      "once the bots run in a sandbox\n", out)
        self.assertNotIn("fix  alpha CLI reports", out)
        self.assertNotIn("team image", out)

    def test_boxed_doctor_asks_in_the_box_with_the_step_seconds(self) -> None:
        status = importlib.import_module("teamlib.status")
        usage = importlib.import_module("teamlib.usage")
        ini, seen = ini_of("[team]\n"), []

        def boxed(argv, **kwargs):
            seen.append((argv, kwargs.get("timeout")))
            return subprocess.CompletedProcess(argv, 0, b"2.1.352 (Claude Code)\n", b"")

        step = ["timeout", "-k", "2", str(usage.CLI_VERSION_SECONDS), "python3", "-I", "-c", usage.version_program()]
        with mock.patch.object(status.subprocess, "run", boxed), \
                mock.patch.object(bwrap, "bwrap_version", lambda: (0, 11, 0)):
            self.assertEqual(status.observed_version(ini, "bwrap", "claude", True, False), "2.1.352 (Claude Code)")
            self.assertIsNone(status.observed_version(ini, "bwrap", "claude", False, True))
        argv, seconds = seen[-1]
        self.assertEqual(argv.count("--"), 1)
        self.assertEqual(argv[argv.index("--") + 1:], [*step, "claude"])
        self.assertEqual(argv[argv.index("--setenv"):argv.index("--setenv") + 3], ["--setenv", "PATH", bwrap.INSIDE_PATH])
        self.assertGreater(seconds, usage.CLI_VERSION_SECONDS)
        given = []

        def engine_run(ini, args, check=True):
            given.append(args)
            return subprocess.CompletedProcess(args, 0, "codex-cli 0.179.0\n", "")

        with mock.patch.object(status, "sh", engine_run), mock.patch.object(status, "image_tag", lambda ini: "team:x"):
            self.assertEqual(status.observed_version(ini, "container", "codex", False, True), "codex-cli 0.179.0")
            self.assertIsNone(status.observed_version(ini, "container", "codex", False, False))
        self.assertEqual(given[-1][:4], ["run", "--rm", "--network", "none"])
        self.assertEqual(given[-1][given[-1].index("team:x") + 1:], [*step, "codex"])

        def too_long(*args, **kwargs):
            raise subprocess.TimeoutExpired("x", 1)

        with mock.patch.object(status, "sh", too_long), mock.patch.object(status, "image_tag", lambda ini: "team:x"):
            self.assertEqual(status.observed_version(ini, "container", "codex", False, True), "unknown")

    def test_a_cli_that_hangs_is_unknown_within_the_step_seconds(self) -> None:
        p = self.project("alpha 1.2.3")
        (p.bin / "alpha-cli").write_text("#!/bin/sh\nexec sleep 300\n")
        p.set("[runner.alpha]\ninstall =\n", "[runner.alpha]\ninstall =\nversion = 1.2.3\n")
        started = time.monotonic()
        out = self.doctor(p)
        self.assertLess(time.monotonic() - started, 60)
        self.assertIn("fix  alpha CLI reports 'unknown', not 1.2.3, the pin: host runs do not check it\n", out)

    def test_before_the_team_image_the_pin_note_says_team_image_comes_first(self) -> None:
        # T-81: a newcomer in container mode met "this doctor could not ask the CLI where its bots run".
        p = Project(mode="container", engine_name="fakeengine", runner="alpha")
        self.addCleanup(p.close)
        (p.bin / "fakeengine").write_text("#!/bin/sh\n[ \"$1 $2\" = 'image inspect' ] && exit 1\nexit 0\n")
        (p.bin / "fakeengine").chmod(0o755)
        p.set("[runner.alpha]\ninstall =\n", "[runner.alpha]\ninstall =\nversion = 1.2.3\n")
        out = self.doctor(p)
        self.assertIn("fix  team image ", out)
        self.assertIn("note alpha: version 1.2.3 is pinned; the team image is not built yet, so its CLI cannot be "
                      "asked: run .agents/bin/team image first\n", out)
        self.assertNotIn("could not ask", out)

    def test_where_another_item_is_to_fix_first_the_pin_says_nothing_more(self) -> None:
        # An engine that does not answer is its own item to fix; the pin adds no line a reader can do nothing with.
        p = Project(mode="container", engine_name="fakeengine", runner="alpha")
        self.addCleanup(p.close)
        (p.bin / "fakeengine").write_text("#!/bin/sh\nexit 1\n")
        (p.bin / "fakeengine").chmod(0o755)
        p.set("[runner.alpha]\ninstall =\n", "[runner.alpha]\ninstall =\nversion = 1.2.3\n")
        out = self.doctor(p)
        self.assertIn("fix  container engine: fakeengine", out)
        self.assertNotIn("could not ask", out)
        self.assertNotIn("is pinned", out)

    def test_no_pin_no_line_and_a_version_without_a_pin_is_named(self) -> None:
        p = self.project("alpha 1.2.3")
        self.assertNotIn("the pin", self.doctor(p))
        p.set("[runner.alpha]\ninstall =\n", "[runner.alpha]\ninstall = npm i -g alpha@{version}\n")
        self.assertIn("fix  alpha: install names {version} but [runner.alpha] version is empty\n", self.doctor(p))
        p.set("install = npm i -g alpha@{version}\n", "install =\nversion = v1\n")
        self.assertIn("fix  alpha: version is not a version\n", self.doctor(p))

    def test_bare_claude_with_only_the_token(self) -> None:
        p = self.project("alpha 1.2.3")
        p.set("host_command = alpha-cli --safe -p {prompt}", "host_command = claude --bare -p {prompt}")
        p.set("auth = ALPHA_KEY\nmcp_arg = --mcp-config", "auth = CLAUDE_CODE_OAUTH_TOKEN ANTHROPIC_API_KEY\n"
                                                          "mcp_arg = --mcp-config")
        p.store_secret("CLAUDE_CODE_OAUTH_TOKEN", "oauth-canary-5051")
        out = self.doctor(p)
        self.assertIn("fix  alpha: claude --bare has a key it reads\n", out)
        self.assertNotIn("oauth-canary-5051", out)
        p.store_secret("ANTHROPIC_API_KEY", "api-canary-5051")
        self.assertIn("ok   alpha: claude --bare has a key it reads\n", self.doctor(p))


class UpdateCli(unittest.TestCase):
    """team update-cli reads npm and the changelog and changes nothing; here with a stand-in for the network."""

    CHANGELOG = ("# Changelog\n\n## 2.1.354\n\n- Made --bare the default for -p\n- Fixed a typo\n\n## 2.1.353\n\n"
                 "- Fixed the sandbox losing a file\n- Added a colour\n\n## 2.1.352\n\n- Fixed headless resume\n")
    NPM = {"dist-tags": {"latest": "2.1.355", "stable": "2.1.354"},
           "versions": {v: {} for v in ("2.1.351", "2.1.352", "2.1.353", "2.1.354", "2.1.355", "2.1.354-rc.1")}}

    def run_report(self, ini, names, pages: dict) -> tuple[int, str, list]:
        asked = []

        def get_url(url: str) -> bytes:
            asked.append(url)
            page = pages.get(url)
            if isinstance(page, Exception):
                raise page
            if page is None:
                raise OSError("no such page")
            return page.encode() if isinstance(page, str) else json.dumps(page).encode()

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = upkeep.report(ini, names, get_url)
        return code, out.getvalue(), asked

    def test_newer_releases_their_keyword_lines_and_the_steps(self) -> None:
        npm = upkeep.NPM + "@anthropic-ai%2Fclaude-code"
        code, out, asked = self.run_report(SHIPPED_AT("2.1.352"), ["claude"],
                                           {npm: self.NPM, upkeep.CHANGELOGS["@anthropic-ai/claude-code"]: self.CHANGELOG})
        self.assertEqual(code, 0)
        self.assertEqual(asked, [npm, upkeep.CHANGELOGS["@anthropic-ai/claude-code"]])
        self.assertIn("claude: pinned 2.1.352; npm stable 2.1.354, 2 newer release(s): 2.1.353, 2.1.354\n", out)
        self.assertIn("  2.1.354: - Made --bare the default for -p\n", out)
        self.assertIn("  2.1.353: - Fixed the sandbox losing a file\n", out)
        self.assertNotIn("typo", out)
        self.assertNotIn("colour", out)
        self.assertNotIn("headless resume", out)  # the pinned release itself is not new
        self.assertIn("to take 2.1.354: on a branch set [runner.claude] version = 2.1.354; then .agents/bin/team image",
                      out)
        self.assertTrue(out.endswith("team: update-cli changed nothing; a new version reaches the bots only through "
                                     "[runner.X] version\n"))

    def test_up_to_date_no_pin_no_npm_and_unread_sources(self) -> None:
        npm = upkeep.NPM + "@anthropic-ai%2Fclaude-code"
        code, out, _ = self.run_report(SHIPPED_AT("2.1.354"), ["claude"], {npm: self.NPM})
        self.assertEqual((code, out.splitlines()[0]), (0, "claude: pinned 2.1.354; npm stable 2.1.354 (the pin): "
                                                           "nothing to take"))
        code, out, asked = self.run_report(SHIPPED, ["agy"], {})
        self.assertEqual((code, asked), (0, []))
        self.assertIn("agy: no pin", out)
        code, out, _ = self.run_report(SHIPPED_AT("2.1.352"), ["claude"], {npm: OSError("refused")})
        self.assertEqual(code, 1)
        self.assertIn("claude: pinned 2.1.352; npm could not be read: refused", out)
        code, out, _ = self.run_report(SHIPPED_AT("2.1.352"), ["claude"], {npm: self.NPM})
        self.assertEqual(code, 1)
        self.assertIn("the changelog could not be read", out)
        self.assertIn("to take 2.1.354", out)
        ini = ini_of("[runner.x]\ninstall = curl https://example.invalid/i.sh | sh\nversion = 1.0.0\n")
        code, out, asked = self.run_report(ini, ["x"], {})
        self.assertEqual((code, asked), (0, []))
        self.assertIn("x: pinned 1.0.0; its install line takes no npm package at {version}", out)

    def test_github_release_lists_and_hostile_text(self) -> None:
        npm = upkeep.NPM + "@openai%2Fcodex"
        releases = [{"tag_name": "rust-v0.181.0-alpha.1", "prerelease": True, "body": "- sandbox alpha"},
                    {"tag_name": "rust-v0.181.0", "prerelease": False, "body": "- Sandbox: \x1b]0;evil\x07fixed"},
                    {"tag_name": "rust-v0.180.0", "prerelease": False, "body": "- nothing here"}]
        document = {"dist-tags": {"latest": "0.181.0"}, "versions": {"0.179.0": {}, "0.180.0": {}, "0.181.0": {}}}
        code, out, _ = self.run_report(SHIPPED, ["codex"], {npm: document, upkeep.CHANGELOGS["@openai/codex"]: releases})
        self.assertEqual(code, 0)
        self.assertIn("codex: pinned 0.179.0; npm latest 0.181.0, 2 newer release(s): 0.180.0, 0.181.0\n", out)
        self.assertIn("  0.181.0: - Sandbox: \\x1b]0;evil\\x07fixed\n", out)
        self.assertNotIn("\x1b", out)
        self.assertNotIn("alpha", out)

    def test_lines_past_the_cap_are_counted_and_odd_input_is_no_crash(self) -> None:
        npm = upkeep.NPM + "@openai%2Fcodex"
        noisy = "\n".join(f"- sandbox fix {n}" for n in range(upkeep.PER_RELEASE + 8))
        releases = ["x", 7, {"tag_name": "rust-v0.181.0", "prerelease": False, "body": noisy},
                    {"tag_name": "rust-v0.180.0", "prerelease": False, "body": "- security: one\n- oauth: two"}]
        document = {"dist-tags": {"latest": "0.181.0"}, "versions": {"0.179.0": {}, "0.180.0": {}, "0.181.0": {}}}
        with mock.patch.object(upkeep, "SHOWN", upkeep.PER_RELEASE):
            code, out, _ = self.run_report(SHIPPED, ["codex"], {npm: document,
                                                                upkeep.CHANGELOGS["@openai/codex"]: releases})
        self.assertEqual(code, 0)
        self.assertIn("  0.181.0: 8 more line(s) with a keyword\n", out)
        self.assertIn("  older releases: 2 more line(s) with a keyword\n", out)  # past the cap: counted, not shown
        self.assertNotIn("  0.180.0:", out)
        self.assertEqual(upkeep.sections("[" * 100000 + "]" * 100000, upkeep.CHANGELOGS["@openai/codex"]), {})
        code, out, _ = self.run_report(SHIPPED_AT("0.179.0-alpha.5", "codex"), ["codex"], {npm: document})
        self.assertEqual(code, 0)
        self.assertIn("codex: pinned 0.179.0-alpha.5; npm latest 0.181.0; one is no plain release: compare them "
                      "yourself", out)
        self.assertNotIn("nothing to take", out)
        document["dist-tags"]["latest"] = "0.180.0-rc.1"
        code, out, _ = self.run_report(SHIPPED, ["codex"], {npm: document})
        self.assertIn("codex: pinned 0.179.0; npm latest 0.180.0-rc.1; one is no plain release", out)
        self.assertNotIn("nothing to take", out)

    def test_a_redirect_away_from_https_is_refused(self) -> None:
        handler = upkeep.HttpsOnly()
        request = urllib.request.Request("https://registry.npmjs.org/x")
        for target in ("http://registry.npmjs.org/x", "ftp://example.invalid/x", "file:///etc/passwd"):
            with self.subTest(target=target), self.assertRaises(urllib.error.URLError):
                handler.redirect_request(request, None, 302, "Found", {}, target)
        self.assertIsNotNone(handler.redirect_request(request, None, 302, "Found", {}, "https://registry.npmjs.org/y"))

    def test_npm_is_asked_for_its_short_document(self) -> None:
        sent, handlers = [], []

        class Answer(io.BytesIO):
            def __enter__(self):
                return self

        class Opener:
            def open(self, request, timeout):
                sent.append((request.full_url, request.get_header("Accept"), timeout))
                return Answer(b"{}")

        with mock.patch.object(upkeep.urllib.request, "build_opener", lambda *given: handlers.extend(given) or Opener()):
            upkeep.fetch(upkeep.NPM + "tool")
            upkeep.fetch(upkeep.CHANGELOGS["@openai/codex"])
        self.assertEqual(sent, [(upkeep.NPM + "tool", "application/vnd.npm.install-v1+json", upkeep.SECONDS),
                                (upkeep.CHANGELOGS["@openai/codex"], "*/*", upkeep.SECONDS)])
        self.assertTrue(handlers and all(isinstance(handler, upkeep.HttpsOnly) for handler in handlers))

    def test_the_package_and_release_rules(self) -> None:
        self.assertEqual(upkeep.package_of("npm install -g @anthropic-ai/claude-code@{version}"),
                         "@anthropic-ai/claude-code")
        self.assertEqual(upkeep.package_of("npm i --global tool@{version} && echo"), "tool")
        for line in ("npm install -g tool", "npm install tool@{version}", "pip install tool=={version}", ""):
            with self.subTest(line=line):
                self.assertIsNone(upkeep.package_of(line))
        self.assertEqual(upkeep.between(["1.9.9", "1.10.0", "2.0.0", "2.0.1"], "1.9.9", "2.0.0"), ["1.10.0", "2.0.0"])
        self.assertEqual(upkeep.between(["1.0.0", "2.0.0"], "1.0.0-rc", "2.0.0"), [])
        with self.assertRaises(ValueError):
            upkeep.fetch("http://registry.npmjs.org/x")

    def test_the_command_names_one_known_runner(self) -> None:
        p = Project(mode="host", runner="alpha")
        self.addCleanup(p.close)
        for args in (("update-cli", "nope"), ("update-cli", "alpha", "beta")):
            with self.subTest(args=args):
                done = p.team(*args)
                self.assertEqual(done.returncode, 2)
                self.assertIn("usage: team update-cli [RUNNER] (one of: alpha, beta, fake)", done.stderr)
        done = p.team("update-cli", "alpha")  # no pin: nothing is fetched
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("alpha: no pin", done.stdout)
        self.assertIn("team update-cli [RUNNER]", p.team("help").stdout)


def SHIPPED_AT(pin: str, runner: str = "claude") -> configparser.ConfigParser:
    ini = configparser.ConfigParser(interpolation=None)
    ini.read(ROOT / ".agents" / "team" / "config.ini")
    ini.set(f"runner.{runner}", "version", pin)
    return ini


if __name__ == "__main__":
    unittest.main()

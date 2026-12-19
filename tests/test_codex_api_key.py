"""A Codex API-key run with [egress] keys off (unset, empty or bot) gets its key where codex exec reads it (T-31).

codex exec reads its API key from CODEX_API_KEY and ignores OPENAI_API_KEY (the vendor check T-24, codex-cli
0.175.0), while the shipped [runner.codex] auth = OPENAI_API_KEY stores and passes OPENAI_API_KEY. A fake codex
records by name which of the two it got and by value which stored value CODEX_API_KEY holds; it never prints a
value. Host mode runs the whole run script (team run); bwrap mode (prepare() and execute(), as the DRIVER of
tests/test_key_routes.py drives them) and container mode (team run with a fake engine) hand the bot's stdin and the
run script to the sandbox, whose script steps up to the work folder (where the keys are read) run here. Every value
is a dummy."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env  # noqa: E402
from test_egress_run import EgressCase  # noqa: E402
from test_key_routes import REAL_ANTHROPIC, REAL_OPENAI, RUNNERS, SwitchOnCase, stdin_lines  # noqa: E402
from test_team_cli import Project  # noqa: E402

STORED_CODEX = "dummy-stored-codex-value-6038"
LABELS = {"the stored OPENAI_API_KEY": REAL_OPENAI, "the stored CODEX_API_KEY": STORED_CODEX}
# The agent CLI stand-in: what it records goes to a file; on stdout only a return block.
FAKE = r'''#!{python}
import json, os
labels = {labels}
got = os.environ.get("CODEX_API_KEY")
held = next((label for label, value in labels.items() if got == value), None)
if held is None and got:
    held = "the run's dummy" if got.startswith("wouf-dummy-") else "another value"
record = {{"names": sorted(n for n in ("CODEX_API_KEY", "OPENAI_API_KEY") if n in os.environ), "codex_api_key": held}}
with open({record!r}, "w") as handle:
    json.dump(record, handle)
print("WOUF Worker · T-1 · ready-for-review")
'''
GOT_IT = {"names": ["CODEX_API_KEY", "OPENAI_API_KEY"], "codex_api_key": "the stored OPENAI_API_KEY"}
NO_KEY_NAMES = ("CODEX_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN")


def setUpModule() -> None:
    isolate_wouf_env()


def fake_cli(folder: Path, name: str, record: Path) -> Path:
    path = folder / name
    path.write_text(FAKE.format(python=sys.executable, labels=json.dumps(LABELS), record=str(record)))
    path.chmod(0o755)
    return path


def use(project: Project, runner: str) -> None:
    bot = project.bot_file("worker")
    bot.write_text(re.sub(r"(?m)^runner: .*$", f"runner: {runner}", bot.read_text()))


class Recorder:
    """The fake CLIs (codex, claude) in a folder of their own, and what the last one started recorded."""

    def init_recorder(self, folder: Path) -> None:
        folder.mkdir(exist_ok=True)
        self.fakes, self.record = folder, folder / "record.json"
        for name in ("codex", "claude"):
            fake_cli(folder, name, self.record)

    def recorded(self) -> dict:
        record = json.loads(self.record.read_text())
        self.record.unlink()
        return record

    def boxed(self, script: str, stdin: str, argv: list) -> dict:
        """The sandbox's side of a boxed run, as far as the keys go: the run script up to the work folder (its keys
        read and exported), then the agent CLI with the run's argv, with no key of this process."""
        self.assertTrue(script.startswith("set -e\n"), "a run script")
        head = script.split("\nT=", 1)[0]
        env = {"PATH": f"{self.fakes}{os.pathsep}{os.environ['PATH']}"}
        done = subprocess.run(["sh", "-c", head + '\nexec "$@"', "sh", *argv], input=stdin, env=env,
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return self.recorded()


class BwrapCase(SwitchOnCase, Recorder):
    """SwitchOnCase's bwrap project with the switch as given (off by default); the DRIVER records the bot's stdin."""

    switch = None

    def setUp(self) -> None:
        super().setUp()
        text = self.p.config.read_text().replace("keys = proxy\n", "")
        self.p.config.write_text(text if self.switch is None else text + f"keys = {self.switch}\n")
        self.init_recorder(Path(self.p.tmp.name) / "fakes")

    def values(self, **values: str) -> None:
        for name, value in values.items():
            self.p.store_secret(name, value)

    def driven(self) -> tuple[dict, list, dict]:
        """(spec, the bot's stdin lines, what the fake CLI recorded) of a run through prepare() and execute()."""
        spec, lines, _ = self.ran()
        result = json.loads(self.out.read_text())
        return spec, lines, self.boxed(spec["script"], result["stdin"][0], spec["argv"])


class HostCase(unittest.TestCase, Recorder):
    """A host project with the claude and codex runners; team run runs the whole run script here."""

    def setUp(self) -> None:
        self.p = Project(mode="host")
        self.addCleanup(self.p.close)
        with self.p.config.open("a") as handle:
            handle.write(RUNNERS)
        for name in NO_KEY_NAMES:  # nothing of the caller's environment
            self.p.env.pop(name, None)
        self.init_recorder(Path(self.p.tmp.name) / "fakes")
        self.p.env["PATH"] = f"{self.fakes}{os.pathsep}{self.p.env['PATH']}"

    def hosted(self) -> dict:
        done = self.p.team("run", "worker", "T-1", "--brief", str(self.p.brief))
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        stage = self.p.root / ".agents" / "team" / "env" / "worker" / "tasks" / "T-1"
        for name in ("run.json", "output.log"):
            self.assertNotIn(REAL_OPENAI, (stage / name).read_text(), f"no stored value in {name}")
        return self.recorded()


class ContainerCase(EgressCase, Recorder):
    def setUp(self) -> None:
        super().setUp()
        with self.p.config.open("a") as handle:
            handle.write(RUNNERS)
        self.init_recorder(Path(self.p.tmp.name) / "fakes")

    def contained(self) -> tuple[list, dict]:
        """(the bot's stdin lines, what the fake CLI recorded) of a team run through the fake engine."""
        done = self.run_worker()
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        stdin = (self.state / "start-stdin").read_bytes().decode("utf-8", "replace")
        spec = self.spec()
        self.assertNotIn(REAL_OPENAI, json.dumps(spec), "no stored value in run.json")
        return stdin_lines(stdin), self.boxed(spec["script"], stdin, spec["argv"])


class CodexApiKeyTest(BwrapCase):
    def test_a_codex_run_with_openai_api_key_stored_gets_codex_api_key(self) -> None:
        self.use("codex")
        self.values(OPENAI_API_KEY=REAL_OPENAI)
        spec, lines, record = self.driven()
        self.assertEqual(record, GOT_IT)
        self.assertEqual(lines, [("OPENAI_API_KEY", REAL_OPENAI), ("WOUF_MASK", json.dumps([REAL_OPENAI]))],
                         "the bot's stdin as main builds it: the value passed and masked once")
        self.assertNotIn(REAL_OPENAI, spec["script"], "the run script names the key, never its value")
        for switch in ("", "bot"):
            with self.subTest(switch=switch):
                self.p.config.write_text(self.p.config.read_text().replace("\nkeys = \n", "\n") + f"keys = {switch}\n")
                self.assertEqual(self.driven()[2], GOT_IT)
        with self.subTest(command="a wrapper and a path"):
            self.p.set("command = codex exec {prompt}", f"command = nice {self.fakes / 'codex'} exec {{prompt}}")
            self.assertEqual(self.driven()[2], GOT_IT)

    def test_a_stored_codex_api_key_is_taken_as_it_is(self) -> None:
        self.use("codex")
        self.values(OPENAI_API_KEY=REAL_OPENAI, CODEX_API_KEY=STORED_CODEX)
        for auth in ("CODEX_API_KEY", "OPENAI_API_KEY CODEX_API_KEY", "CODEX_API_KEY OPENAI_API_KEY"):
            with self.subTest(auth=auth):
                self.p.config.write_text(re.sub(r"(codex exec \{prompt\}\nauth = ).*", rf"\g<1>{auth}",
                                                self.p.config.read_text()))
                _, lines, record = self.driven()
                self.assertEqual(lines, [("CODEX_API_KEY", STORED_CODEX), ("WOUF_MASK", json.dumps([STORED_CODEX]))])
                self.assertEqual(record, {"names": ["CODEX_API_KEY"], "codex_api_key": "the stored CODEX_API_KEY"})

    def test_other_runners_are_unchanged(self) -> None:
        self.values(ANTHROPIC_API_KEY=REAL_ANTHROPIC, OPENAI_API_KEY=REAL_OPENAI)
        spec, lines, record = self.driven()  # claude, as main
        self.assertEqual(lines, [("ANTHROPIC_API_KEY", REAL_ANTHROPIC), ("WOUF_MASK", json.dumps([REAL_ANTHROPIC]))])
        self.assertNotIn("CODEX_API_KEY", spec["script"])
        self.assertEqual(record, {"names": [], "codex_api_key": None})
        # A runner with OPENAI_API_KEY whose boxed command is not codex (its host_command is): no CODEX_API_KEY.
        self.p.config.write_text(self.p.config.read_text().replace(
            "[runner.codex]\ncommand = codex exec {prompt}\n",
            "[runner.codex]\ncommand = claude -p {prompt}\nhost_command = codex exec {prompt}\n"))
        self.use("codex")
        spec, lines, record = self.driven()
        self.assertEqual(lines, [("OPENAI_API_KEY", REAL_OPENAI), ("WOUF_MASK", json.dumps([REAL_OPENAI]))])
        self.assertNotIn("CODEX_API_KEY", spec["script"])
        self.assertEqual(record, {"names": ["OPENAI_API_KEY"], "codex_api_key": None})


class SwitchOnTest(BwrapCase):
    switch = "proxy"

    def test_with_the_switch_on_the_codex_split_is_unchanged(self) -> None:
        self.use("codex")
        self.values(OPENAI_API_KEY=REAL_OPENAI)
        spec, lines, record = self.driven()
        dummy = f"wouf-dummy-{spec['nonce']}"
        # T-26 (#242) adds WOUF_CODEX_URL, the key proxy's URL for the run's own Codex config: a URL, no key.
        self.assertEqual([line for line in lines if line[0] != "WOUF_CODEX_URL"],
                         [("CODEX_API_KEY", dummy), ("WOUF_MASK", json.dumps([dummy]))])
        self.assertEqual(record, {"names": ["CODEX_API_KEY"], "codex_api_key": "the run's dummy"})
        self.assertNotIn("OPENAI_API_KEY", spec["script"])
        self.assertNotIn(REAL_OPENAI, json.dumps(spec))


class HostCodexApiKeyTest(HostCase):
    def test_a_codex_run_with_openai_api_key_stored_gets_codex_api_key(self) -> None:
        use(self.p, "codex")
        self.p.store_secret("OPENAI_API_KEY", REAL_OPENAI)
        self.assertEqual(self.hosted(), GOT_IT)

    def test_a_stored_codex_api_key_is_taken_as_it_is(self) -> None:
        use(self.p, "codex")
        self.p.store_secret("OPENAI_API_KEY", REAL_OPENAI)
        self.p.store_secret("CODEX_API_KEY", STORED_CODEX)
        self.p.set("command = codex exec {prompt}\nauth = OPENAI_API_KEY\n",
                   "command = codex exec {prompt}\nauth = OPENAI_API_KEY CODEX_API_KEY\n")
        self.assertEqual(self.hosted(), {"names": ["CODEX_API_KEY"], "codex_api_key": "the stored CODEX_API_KEY"})

    def test_other_runners_are_unchanged(self) -> None:
        self.p.store_secret("ANTHROPIC_API_KEY", REAL_ANTHROPIC)
        self.p.store_secret("OPENAI_API_KEY", REAL_OPENAI)
        use(self.p, "claude")
        self.assertEqual(self.hosted(), {"names": [], "codex_api_key": None})
        # Host mode runs host_command: a codex runner whose host_command is not codex gets no CODEX_API_KEY.
        self.p.set("command = codex exec {prompt}\n",
                   "command = codex exec {prompt}\nhost_command = claude -p {prompt}\n")
        use(self.p, "codex")
        self.assertEqual(self.hosted(), {"names": ["OPENAI_API_KEY"], "codex_api_key": None})


class ContainerCodexApiKeyTest(ContainerCase):
    def test_a_codex_run_with_openai_api_key_stored_gets_codex_api_key(self) -> None:
        use(self.p, "codex")
        self.p.store_secret("OPENAI_API_KEY", REAL_OPENAI)
        lines, record = self.contained()
        self.assertEqual([k for k, _ in lines], ["OPENAI_API_KEY", "WOUF_MASK"])
        self.assertEqual(record, GOT_IT)


if __name__ == "__main__":
    unittest.main()

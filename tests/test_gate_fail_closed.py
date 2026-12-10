"""The gate fails closed (REL022 T-F): a gate that did not run on the flow's head in the declared sandbox is red,
and a run whose sandbox cannot start runs nothing on this computer.

No engine and no bubblewrap is needed: a stand-in engine keeps its calls, a stand-in bwrap refuses to start.
"""

from __future__ import annotations

import importlib
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env  # noqa: E402
from test_team_cli import KEY, Project, team_module  # noqa: E402
from test_team_cli_gate import FLOW_REVIEW, FLOW_WORKER  # noqa: E402

HEAD, OTHER = "a" * 40, "b" * 40
NONCE = "0123456789abcdef" * 2

# An engine that keeps every call. `version` fails with the file no-version beside it; `run` reads the bundle and
# exits with the number in the file run-code (0 without it). It runs nothing.
ENGINE = r'''#!{python}
import json, sys
from pathlib import Path
state = Path({state!r})
args = sys.argv[1:]
with open(state / "calls.jsonl", "a") as f:
    f.write(json.dumps(args) + "\n")
if args[:1] == ["version"] and (state / "no-version").exists():
    sys.stderr.write("Cannot connect to the engine\nis it running?\n")
    sys.exit(1)
if args[:2] == ["volume", "inspect"]:
    sys.exit(1)
if args[:1] == ["run"]:
    sys.stdin.buffer.read()
    code = state / "run-code"
    sys.exit(int(code.read_text()) if code.exists() else 0)
'''


def setUpModule() -> None:
    isolate_wouf_env()


def lines_of(result) -> list:
    return [line for line in (result.stdout + result.stderr).splitlines() if line.strip()]


class Base(unittest.TestCase):
    MODE, ENGINE_NAME = "host", "docker"

    def setUp(self) -> None:
        self.p = Project(mode=self.MODE, engine_name=self.ENGINE_NAME, runner="alpha")
        self.addCleanup(self.p.close)
        self.p.git("branch", "-M", "main")
        self.marker = Path(self.p.tmp.name) / "ran-on-the-host"
        self.stage = self.p.root / ".agents" / "team" / "env" / "gate" / "T-1"
        self.state_dir = Path(self.p.tmp.name) / "engine"
        self.state_dir.mkdir()

    def command(self, text: str, extra: str = "") -> None:
        self.p.config.write_text(self.p.config.read_text().split("\n[flow]")[0] + f"\n[flow]\ngate = {text}\n{extra}")

    def gate(self, *options: str, base: str = "main"):
        return self.p.team("gate", "T-1", "--repo", "main", "--base", base, *options)

    def state(self) -> dict:
        return json.loads((self.stage / "gate.json").read_text())

    def engine(self, name: str) -> None:
        fake = self.p.bin / name
        fake.write_text(ENGINE.format(python=sys.executable, state=str(self.state_dir)))
        fake.chmod(0o755)

    def calls(self) -> list:
        path = self.state_dir / "calls.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def no_bwrap(self) -> None:
        """A bwrap that is installed and starts no sandbox (as with user namespaces forbidden)."""
        fake = self.p.bin / "bwrap"
        fake.write_text(f"#!/bin/sh\necho called >> {self.state_dir}/bwrap-calls\nexit 1\n")
        fake.chmod(0o755)

    def sandbox_did_not_start(self, result, sandbox: str) -> None:
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        said = lines_of(result)
        self.assertEqual(len(said), 1, said)
        self.assertIn("gate T-1 red: sandbox did not start", said[0])
        state = self.state()
        self.assertEqual((state["state"], state["why"], state["code"]), ("red", "sandbox did not start", None))
        self.assertEqual((state["sandbox"], state["limits"]), (sandbox, "no"))
        self.assertFalse(self.marker.exists(), "the gate command ran on this computer")
        self.assertFalse((self.stage / "gate.log").exists())


class NonceAndRemovalTest(Base):
    def test_the_nonce_is_written_into_the_record(self) -> None:
        self.command("true")
        result = self.gate("--nonce", NONCE)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.state()["nonce"], NONCE)
        self.assertEqual(self.gate().returncode, 0)
        self.assertNotIn("nonce", self.state())

    def test_a_nonce_of_another_shape_is_refused_and_leaves_no_record(self) -> None:
        self.command("true")
        self.assertEqual(self.gate().returncode, 0)
        for bad in ("", "abc", "g" * 32, "A" * 32, "0" * 65, "../" + "0" * 32):
            with self.subTest(nonce=bad):
                result = self.gate("--nonce", bad)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertFalse((self.stage / "gate.json").exists())

    def test_the_old_record_is_gone_before_refs_and_brief_are_read(self) -> None:
        self.command("true")
        for wrong in (("--base", "no-such-ref"), ("--brief", str(self.p.root / "no-such-brief.md"))):
            with self.subTest(wrong=wrong):
                self.assertEqual(self.gate().returncode, 0)
                self.assertEqual(self.state()["state"], "green")
                result = self.p.team("gate", "T-1", "--repo", "main", *(("--base", "main") if wrong[0] != "--base"
                                                                         else ()), *wrong)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((self.stage / "gate.json").exists(), "a green record of an earlier run is left")

    def test_a_record_an_earlier_gate_locked_or_linked_is_gone_too(self) -> None:
        self.command("true")
        self.assertEqual(self.gate().returncode, 0)
        outside = Path(self.p.tmp.name) / "outside.json"
        outside.write_text('{"state": "green"}')
        (self.stage / "gate.json").unlink()
        (self.stage / "gate.json").symlink_to(outside)
        self.stage.chmod(0o500)
        self.addCleanup(lambda: self.stage.exists() and self.stage.chmod(0o700))
        self.assertNotEqual(self.gate(base="no-such-ref").returncode, 0)
        self.assertFalse((self.stage / "gate.json").is_symlink())
        self.assertEqual(outside.read_text(), '{"state": "green"}', "the link was followed")

    def test_a_host_gate_says_that_it_runs_without_a_sandbox(self) -> None:
        self.command("true")
        result = self.gate()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("without a sandbox", result.stderr)
        self.assertEqual((self.state()["sandbox"], self.state()["limits"]), ("none", "no"))

    def test_a_gate_without_a_command_runs_nothing_and_says_nothing_of_a_sandbox(self) -> None:
        result = self.gate()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("sandbox", result.stderr)
        self.assertEqual((self.state()["sandbox"], self.state()["limits"]), ("none", "no"))


class ContainerTest(Base):
    MODE, ENGINE_NAME = "container", "fakeengine"

    def test_a_missing_engine_binary_is_red_and_runs_nothing_here(self) -> None:
        self.command(f"touch {self.marker}")
        self.sandbox_did_not_start(self.gate("--nonce", NONCE), "container")
        self.assertEqual(self.state()["nonce"], NONCE)

    def test_a_failing_probe_is_red_before_the_image_or_a_container(self) -> None:
        self.engine("fakeengine")
        (self.state_dir / "no-version").write_text("")
        self.command(f"touch {self.marker}")
        self.sandbox_did_not_start(self.gate(), "container")
        self.assertEqual([call[0] for call in self.calls()], ["version"])

    def test_the_probe_comes_first_and_a_started_gate_records_container_and_limits(self) -> None:
        self.engine("fakeengine")
        self.command("make test")
        result = self.gate()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        calls = self.calls()
        self.assertEqual(calls[0], ["version"])
        self.assertIn("run", [call[0] for call in calls])
        state = self.state()
        self.assertEqual((state["state"], state["sandbox"], state["limits"]), ("green", "container", "yes"))
        self.assertNotIn("without a sandbox", result.stderr)

    def test_a_command_that_exits_125_itself_is_an_ordinary_red(self) -> None:
        self.engine("fakeengine")
        (self.state_dir / "run-code").write_text("125")
        self.command("exit 125")
        result = self.gate()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        state = self.state()
        self.assertEqual((state["state"], state["why"], state["code"]), ("red", "gate command exit 125", 125))
        self.assertEqual(state["sandbox"], "container")

    def test_only_none_and_bridge_are_networks_of_a_container_gate(self) -> None:
        self.engine("fakeengine")
        for network in ("host", "container:other", "ns:/proc/1/ns/net", "bridge --privileged", "slirp4netns"):
            with self.subTest(network=network):
                self.command("make test", f"gate_network = {network}\n")
                result = self.gate()
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn("none or bridge", result.stderr)
                self.assertFalse((self.stage / "gate.json").exists())
                self.assertNotIn("run", [call[0] for call in self.calls()])
        for network in ("none", "bridge", ""):
            with self.subTest(network=network):
                self.command("make test", f"gate_network = {network}\n")
                result = self.gate()
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                run = [call for call in self.calls() if call[0] == "run"][-1]
                self.assertEqual(run[run.index("--network") + 1], network or "none")

    def test_team_run_with_a_missing_engine_binary_runs_nothing_here(self) -> None:
        self.run_refused()

    def run_refused(self) -> None:
        cli = self.p.bin / "alpha-cli"
        cli.write_text(f"#!/bin/sh\ntouch {self.marker}\n")
        cli.chmod(0o755)
        self.p.store_secret("ALPHA_KEY", KEY)
        result = self.p.team("run", "worker", "T-1", "--brief", str(self.p.brief), "--repo")
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(lines_of(result)), 1, lines_of(result))
        self.assertFalse(self.marker.exists(), "the bot's CLI ran on this computer")
        self.assertEqual(self.p.git("branch", "--list", "wouf/*").strip(), "")


class BwrapTest(Base):
    MODE = "bwrap"

    def setUp(self) -> None:
        super().setUp()
        self.p.set("network = bridge", "network = none")
        self.no_bwrap()

    def test_an_unusable_bwrap_is_red_and_runs_nothing_here(self) -> None:
        self.command(f"touch {self.marker}")
        self.sandbox_did_not_start(self.gate("--nonce", NONCE), "bwrap")
        self.assertEqual(self.state()["nonce"], NONCE)

    def test_team_run_with_an_unusable_bwrap_runs_nothing_here(self) -> None:
        ContainerTest.run_refused(self)


class FlowReadsItsOwnGateTest(unittest.TestCase):
    """gate.gate_step_of: what a flow keeps of the gate it started."""

    @classmethod
    def setUpClass(cls) -> None:
        team_module()
        importlib.import_module("teamlib.evidence")  # as bin/team loads it with every command module
        cls.flow = sys.modules["teamlib.gate"]

    def record(self, **changes) -> dict:
        return {"state": "green", "why": "gate command passed", "head": HEAD, "base": OTHER, "code": 0,
                "nonce": NONCE, "network": "none", "command_sha256": "c" * 64, "sandbox": "container",
                "limits": "yes", **changes}

    def test_its_own_green_gate_on_its_head_is_green(self) -> None:
        step = self.flow.gate_step_of(self.record(), 0, NONCE, HEAD)
        self.assertEqual((step["kind"], step["outcome"], step["head"], step["why"], step["base"], step["code"]),
                         ("gate", "green", HEAD, "gate command passed", OTHER, 0))

    def test_its_own_red_gate_keeps_its_reason(self) -> None:
        step = self.flow.gate_step_of(self.record(state="red", why="gate command exit 3", code=3), 1, NONCE, HEAD)
        self.assertEqual((step["outcome"], step["why"], step["code"]), ("red", "gate command exit 3", 3))

    def test_any_other_record_or_exit_is_a_gate_that_did_not_run(self) -> None:
        cases = {"no record": ({}, 0), "another nonce": (self.record(nonce="f" * 32), 0),
                 "no nonce": (self.record(nonce=None), 0), "another head": (self.record(head=OTHER), 0),
                 "exit 2": (self.record(), 2), "killed": (self.record(), -9), "exit 125": (self.record(), 125),
                 "green record, exit 1": (self.record(), 1),
                 "red record, exit 0": (self.record(state="red"), 0),
                 "a state of another kind": (self.record(state=["green"]), 0)}
        for name, (state, code) in cases.items():
            with self.subTest(case=name):
                step = self.flow.gate_step_of(state, code, NONCE, HEAD)
                self.assertEqual((step["outcome"], step["why"], step["head"]), ("red", "the gate did not run", None))
                self.assertEqual(step["base"], "unknown")
        step = self.flow.gate_step_of(self.record(head=None), 0, NONCE, None)
        self.assertEqual((step["outcome"], step["why"]), ("red", "the gate did not run"))

    def test_sandbox_limits_nonce_and_the_config_paths_are_kept_in_the_step(self) -> None:
        # REL022 T-K: evidence.gate_step keeps them, so the attestation can hold them; exactly these keys.
        step = self.flow.gate_step_of(self.record(), 0, NONCE, HEAD)
        self.assertEqual(sorted(step), ["base", "code", "command_sha256", "complexity", "config_paths",
                                        "config_sha256", "head", "kind", "limits", "network", "nonce", "outcome",
                                        "sandbox", "why"])
        self.assertEqual((step["sandbox"], step["limits"], step["nonce"]), ("container", "yes", NONCE))

    def test_denied_configuration_paths_are_kept_as_visible_text(self) -> None:
        denied = [".agents/rules.md", "a\x1b[2Jb", 7] + [f"p{n}" for n in range(40)]
        step = self.flow.gate_step_of(self.record(state="red", config_denied=denied), 1, NONCE, HEAD)
        self.assertEqual(step["config_denied"][:3], [".agents/rules.md", "a\\x1b[2Jb", "7"])
        self.assertEqual(len(step["config_denied"]), 20)
        for empty in ([], None, "x", {"a": 1}):
            self.assertNotIn("config_denied", self.flow.gate_step_of(self.record(config_denied=empty), 0, NONCE, HEAD))


    def test_a_gate_no_worker_can_repair_ends_the_flow_and_an_ordinary_red_does_not(self) -> None:
        stop, done = self.flow.gate_stop, sys.modules["teamlib.flow"].gate_done
        not_run = self.flow.gate_step_of({}, 2, NONCE, HEAD)
        no_sandbox = self.flow.gate_step_of(self.record(state="red", why="sandbox did not start", code=None), 1,
                                            NONCE, HEAD)
        denied = self.flow.gate_step_of(self.record(state="red", why="host-executed configuration: AGENTS.md",
                                                    config_denied=["AGENTS.md", ".agents/rules.md"]), 1, NONCE, HEAD)
        self.assertEqual(stop(not_run), "the gate did not run")
        self.assertEqual(stop(no_sandbox), "sandbox did not start")
        self.assertIn("AGENTS.md, .agents/rules.md; only the lead can name these paths in a Class: security brief "
                      "of a new flow or have the change reverted", stop(denied))
        for step in (not_run, no_sandbox, denied):
            self.assertEqual(done({"steps": [step]}, step, [], {}, None), {"end": "blocked", "why": stop(step)})
        red = self.flow.gate_step_of(self.record(state="red", why="gate command exit 3", code=3), 1, NONCE, HEAD)
        outside = self.flow.gate_step_of(self.record(state="red", why="outside Paths: x"), 1, NONCE, HEAD)
        green = self.flow.gate_step_of(self.record(config_denied=["x"]), 0, NONCE, HEAD)
        for step in (red, outside, green):
            self.assertIsNone(stop(step))
        self.assertEqual(done({"steps": [red]}, red, [], {}, None), {"do": "worker", "tier": "strong", "after": "gate"})


class FlowTest(unittest.TestCase):
    """team flow in host mode: every gate step is the gate the flow started."""

    def setUp(self) -> None:
        self.p = Project(mode="host", runner="fake")
        self.addCleanup(self.p.close)
        env = self.p.root / ".agents" / "team" / "env"
        for member, script in (("worker", FLOW_WORKER), ("review", FLOW_REVIEW)):
            (env / member).mkdir(parents=True)
            (env / member / "fake-cli.sh").write_text(script)
        self.p.config.write_text(self.p.config.read_text() + "\n[flow]\ngate = git grep -q work\n")
        self.p.store_secret("ALPHA_KEY", KEY)
        self.p.brief.write_text("Class: standard\nPaths: file.txt\nObjective: change file.txt\n")
        (env / "review" / "plan").write_text("approve\n")
        self.env = env

    def steps(self) -> list:
        return json.loads((self.p.root / ".agents" / "team" / "flows" / "T-40" / "state.json").read_text())["steps"]

    def start(self):
        return self.p.team("flow", "T-40", "--brief", str(self.p.brief), "--repo", str(self.p.root))

    def test_the_flow_passes_a_fresh_nonce_and_keeps_the_gate_of_its_head(self) -> None:
        result = self.start()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        gate = [step for step in self.steps() if step["kind"] == "gate"][-1]
        record = json.loads((self.env / "gate" / "T-40" / "gate.json").read_text())
        self.assertRegex(record["nonce"], r"\A[0-9a-f]{32}\Z")
        self.assertEqual((gate["outcome"], gate["head"]), ("green", record["head"]))
        self.assertEqual(gate["head"], self.p.git("rev-parse", "wouf/T-40").strip())
        # REL022 T-K: the step keeps the nonce of its own gate run, the sandbox and the limits, as gate.json has them.
        self.assertEqual({key: gate[key] for key in ("nonce", "sandbox", "limits")},
                         {key: record[key] for key in ("nonce", "sandbox", "limits")})

    def test_a_gate_that_stops_before_its_record_blocks_at_once_and_retry_runs_it_again(self) -> None:
        # A file where the gate keeps its folders: team gate stops with a traceback line, exit 1, and no record.
        (self.env / "gate").write_text("in the way\n")
        first = self.start()
        self.assertEqual(first.returncode, 1, first.stdout + first.stderr)
        steps = self.steps()
        self.assertEqual([step["kind"] for step in steps], ["worker", "gate"], "a rework was started")
        self.assertEqual((steps[-1]["outcome"], steps[-1]["why"], steps[-1]["head"], steps[-1]["base"]),
                         ("red", "the gate did not run", None, "unknown"))
        self.assertIn("blocked", first.stdout + first.stderr)
        self.assertIn("the gate did not run", first.stdout + first.stderr)
        (self.env / "gate").unlink()
        done = self.p.team("flow", "T-40", "--retry")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual([(step["kind"], step.get("outcome")) for step in self.steps()][:2],
                         [("worker", "done"), ("gate", "green")])
        self.assertEqual(self.steps()[-1]["kind"], "review")

    def test_retry_runs_the_gate_again_with_a_new_nonce_and_goes_green(self) -> None:
        self.p.set("gate = git grep -q work", "gate = false")
        self.assertEqual(self.start().returncode, 1)
        record = self.env / "gate" / "T-40" / "gate.json"
        nonce = json.loads(record.read_text())["nonce"]
        self.p.set("gate = false", "gate = true")
        done = self.p.team("flow", "T-40", "--retry")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotEqual(json.loads(record.read_text())["nonce"], nonce)
        self.assertEqual([step["outcome"] for step in self.steps() if step["kind"] == "gate"],
                         ["red", "green"])  # the retry takes the place of the last red gate



CONFIG_WORKER = r"""#!/bin/sh
task=$(printf '%s\n' "$*" | sed -n 's/.*Worker · \([A-Za-z0-9._-]*\) ·.*/\1/p' | head -1)
name=$(printf '%s\n' "$*" | sed -n 's/.*`\(WOUF [A-Za-z]*\) · .*/\1/p' | head -1)
cd repo && echo "run: work" >> AGENTS.md && git add AGENTS.md && git commit -q -m "work by $name" && cd ..
echo "$name · $task · ready-for-review"
echo "Questions: none"
"""


class FlowClassTest(unittest.TestCase):
    """A flow's gate allows a configuration path only under the Class the flow started with, the one that sets its
    reviews: editing brief.md to Class: security and running --retry never turns a standard flow's denial green."""

    def setUp(self) -> None:
        self.p = Project(mode="host", runner="fake")
        self.addCleanup(self.p.close)
        env = self.p.root / ".agents" / "team" / "env"
        for member, script in (("worker", CONFIG_WORKER), ("review", FLOW_REVIEW)):
            (env / member).mkdir(parents=True)
            (env / member / "fake-cli.sh").write_text(script)
        self.p.config.write_text(self.p.config.read_text() + "\n[flow]\ngate = git grep -q work\n")
        self.p.store_secret("ALPHA_KEY", KEY)
        (env / "review" / "plan").write_text("approve approve approve\n")
        self.folder = self.p.root / ".agents" / "team" / "flows" / "T-40"

    def start(self, klass: str):
        self.p.brief.write_text(f"Class: {klass}\nPaths: AGENTS.md\nObjective: change AGENTS.md\n")
        return self.p.team("flow", "T-40", "--brief", str(self.p.brief), "--repo", str(self.p.root))

    def state(self) -> dict:
        return json.loads((self.folder / "state.json").read_text())

    def test_a_security_flow_that_names_the_path_passes_the_gate(self) -> None:
        result = self.start("security")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        gate = [step for step in self.state()["steps"] if step["kind"] == "gate"][-1]
        self.assertEqual((gate["outcome"], gate.get("config_denied")), ("green", None))

    def test_a_brief_edited_to_security_after_the_start_does_not_open_the_gate(self) -> None:
        first = self.start("standard")
        self.assertEqual(first.returncode, 1, first.stdout + first.stderr)
        self.assertEqual(self.state()["steps"][-1].get("config_denied"), ["AGENTS.md"])
        brief = self.folder / "brief.md"
        brief.write_text(brief.read_text().replace("Class: standard", "Class: security"))
        done = self.p.team("flow", "T-40", "--retry")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        state = self.state()
        self.assertEqual((state["class"], state["status"]), ("standard", "blocked"))
        self.assertEqual([(step["kind"], step.get("outcome")) for step in state["steps"]],
                         [("worker", "done"), ("gate", "red")])
        self.assertEqual(state["steps"][-1].get("config_denied"), ["AGENTS.md"])
        self.assertIn("a new flow", done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()

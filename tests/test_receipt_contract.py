"""The contract between R2 and R1 (receipts R2.1, T-0138): what teamlib.evidence records at a flow step and in
gate.json, with only the fields R3a adds itself, passes teamlib.receipt.check_receipt. The values come from the
evidence module's real functions on fixture stage folders, never written by hand; the negative cases are the R2
values of before T-0138, which check_receipt must refuse (so this test would have caught the gap)."""

from __future__ import annotations

import configparser
import copy
import hashlib
import importlib
import json
import tempfile
import unittest
from pathlib import Path

from test_flow_evidence import CONTAINER, evidence_module, proxy
from test_receipt import BASE, HEAD, receipt, sample, sample_v2

ev = evidence_module()
engine = importlib.import_module("teamlib.engine")
Refused = receipt.Refused
COMMIT = "a" * 40
INI = "[environment]\nmode = container\n[runner.alpha]\ncommand = env A=1 /opt/tools/claude -p\n"

# The egress.log fixtures: a complete proxy log (every allowed reason=ok line names a host and port), an incomplete
# one (an allowed line whose host is masked), and none.
COMPLETE = [proxy("api.example.com", "443", "allowed", "ok"), proxy("pypi.org", "443", "allowed", "ok"),
            proxy("127.0.0.1", "5432", "allowed", "private"), proxy("evil.example.net", "443", "refused", "nope"),
            "egress-proxy: listening on port 3128"]
INCOMPLETE = [proxy("api.example.com", "443", "allowed", "ok"), proxy("***.example.com", "443", "allowed", "ok")]


def ini_of(text: str = INI) -> configparser.ConfigParser:
    ini = configparser.ConfigParser(interpolation=None)
    ini.read_string(text)
    return ini


class ContractTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ini = ini_of()

    def stage(self, name: str, lines: list | None, spec: dict = CONTAINER) -> Path:
        """A run folder as the lead collects it: run.json, result.json and, if any, egress.log."""
        stage = self.root / name
        stage.mkdir()
        (stage / "run.json").write_text(json.dumps({**spec, "runner": "alpha", "model": "default",
                                                    "commit": COMMIT}))
        (stage / "result.json").write_text(json.dumps({"state": "done", "tokens": "1/2/3/4"}))
        if lines is not None:
            (stage / "egress.log").write_text("".join(f"{line}\n" for line in lines))
        return stage

    def recorded(self, stage: Path) -> dict:
        """run_record of a stage, as flow_step calls it."""
        read = lambda name: json.loads((stage / name).read_text())  # noqa: E731
        return ev.run_record(self.ini, stage, read("run.json"), read("result.json"), "alpha")

    def run_of(self, evidence: dict, tier: str, role: str = "worker", outcome: str = "ready-for-review",
               schema: str = receipt.SCHEMA, run: str = "T-0138") -> dict:
        """A runs[] entry: the step's evidence, and only what R3a adds itself (run, role, bot, runner, vendor,
        tier, outcome); without the step's box, which v1 does not hold and v2 keeps (REL022 T-C, T-K)."""
        vendor = receipt.VENDORS.get(evidence["cli"], receipt.UNKNOWN)
        self.assertIn(evidence["box"], ("container", "bwrap", "host", "unknown"))
        entry = {"run": run, "role": role, "bot": role, "runner": "alpha", "vendor": vendor, "tier": tier,
                 "outcome": outcome, **evidence}
        return {key: entry[key] for key in receipt.keys_of(schema, "run")}

    def gate_of(self, command: str = "scripts/pre-gate.sh", code=0, schema: str = receipt.SCHEMA, **more) -> dict:
        """The receipt's gate from gate.json as team gate writes it (its result keys and gate_record; more: the keys
        it writes since 0.2.2), read back by gate_step; state and head as the gate step keeps them, and of what
        gate_step kept the keys of the schema (v1 holds no sandbox, limits or config paths, and no schema the
        nonce)."""
        log = self.root / "gate.log"
        log.write_text("ACCEPTED a.py:1 f\n2 files, 30 functions, 0 failures\n")
        result = {"task": "T-0138", "head": HEAD, "base": BASE, "outside": [], "code": code, "started": "x",
                  "state": "green", "why": "gate command passed", **more}
        result.update(ev.gate_record(self.ini, command, log, "a.py\0"))
        state = self.root / "gate.json"
        state.write_text(json.dumps(result))
        stored = json.loads(state.read_text())
        kept = {"state": stored["state"], "head": stored["head"], **ev.gate_step(stored)}
        self.assertEqual(sorted(set(kept) - set(receipt.keys_of(receipt.SCHEMA_V2, "gate"))), ["nonce"])
        return {key: kept[key] for key in receipt.keys_of(schema, "gate")}

    def receipt_with(self, runs: list, gate: dict) -> dict:
        """sample() of tests/test_receipt.py with the recorded runs and gate; usage summed as R3a will."""
        value = sample()
        value["gate"], value["runs"] = gate, runs
        known = [r["tokens"] for r in runs if r["tokens"] != receipt.UNKNOWN]
        value["usage"] = {"tokens": sum(int(n) for t in known for n in t.split("/")), "known_runs": len(known),
                          "unknown_runs": len(runs) - len(known), "cost": "unknown"}
        return value

    def all_runs(self) -> list:
        complete = self.recorded(self.stage("complete", COMPLETE))
        incomplete = self.recorded(self.stage("incomplete", INCOMPLETE))
        none = self.recorded(self.stage("none", None))
        bridge = self.recorded(self.stage("bridge", COMPLETE, {"mode": "container", "network": "bridge"}))
        never = ev.unknown_run(self.ini, "alpha")
        self.assertRegex(complete["egress"]["log"], r"\A[0-9a-f]{64}\Z")
        self.assertEqual((incomplete["egress"]["log"], none["egress"]["log"], bridge["egress"]["log"],
                          never["egress"]["log"]), ("unknown", None, None, None))
        return [self.run_of(complete, engine.tier_label("strong", "strong")),
                self.run_of(incomplete, engine.tier_label("mid", "strong"), "review", "approve"),
                self.run_of(none, engine.tier_label("light", "light")),
                self.run_of(bridge, engine.tier_label("mid", "mid")),
                self.run_of(never, receipt.UNKNOWN, outcome="failed")]

    def test_what_r2_records_passes_check_receipt(self) -> None:
        runs, gate = self.all_runs(), self.gate_of()
        receipt.check_receipt(self.receipt_with(runs, gate))
        for index, run in enumerate(runs):  # each run alone, too
            with self.subTest(run=index):
                receipt.check_receipt(self.receipt_with([run], gate))

    def v2_with(self, runs: list, gate: dict) -> dict:
        """sample_v2() of tests/test_receipt.py with a recorded writer run, a recorded counting review and gate."""
        value = self.receipt_with(runs, gate)
        value.update({key: sample_v2()[key] for key in ("schema", "authority")})
        value["change"]["base_tree"] = sample_v2()["change"]["base_tree"]
        value["reviews"]["rounds"][0].update({k: runs[1][k] for k in ("run", "bot", "runner", "cli", "vendor",
                                                                      "model")})
        value["reviews"]["rounds"][0].update(head=HEAD, approve_sha=HEAD[:12])
        value["independence"] = receipt.independence_of(runs, value["reviews"]["rounds"])
        return value

    def test_what_a_step_and_gate_json_record_since_t_k_passes_the_v2_check(self) -> None:
        # REL022 T-K: the box of each run, and gate.json's sandbox, limits and configuration paths through gate_step.
        v2 = receipt.SCHEMA_V2
        names = [".agents/team/config.ini", "AGENTS.md", "tools/caf\udce9.sh"]  # the last: a byte that is no UTF-8
        digest = hashlib.sha256(b"\0".join(sorted(n.encode("utf-8", "surrogateescape") for n in names))).hexdigest()
        for mode, spec, sandbox, limits in (("container", CONTAINER, "container", "yes"),
                                            ("bwrap", {"mode": "bwrap", "network": "none"}, "bwrap", "no"),
                                            ("host", {"mode": "host"}, "none", "no")):
            with self.subTest(mode=mode):
                self.setUp()
                self.ini = ini_of(INI.replace("mode = container", f"mode = {mode}"))
                review_spec = {**spec, "commit": HEAD, "branch": None}  # team run: no branch for a review
                stage = self.stage("review", COMPLETE if mode == "container" else None, spec)
                (stage / "run.json").write_text(json.dumps({**review_spec, "runner": "alpha", "model": "default"}))
                work = self.stage("work", None, {**spec, "branch": "werkstatt/T-0138"})  # a bot that commits
                runs = [self.run_of(self.recorded(work), "strong", schema=v2),
                        self.run_of(self.recorded(stage), "strong", "review", "approve", v2, "T-0138.r1")]
                self.assertEqual([run["box"] for run in runs], [mode, mode])
                self.assertEqual([run["commits"] for run in runs], [True, False])
                gate = self.gate_of(schema=v2, sandbox=sandbox, limits=limits, nonce="5a" * 16, config_paths=names,
                                    config_denied=[])
                self.assertEqual({key: gate[key] for key in receipt.V2_ADDS["gate"]},
                                 {"sandbox": sandbox, "limits": limits, "config_paths": 3, "config_sha256": digest})
                body = self.v2_with(runs, gate)
                receipt.check_receipt(body)
                receipt.check_receipt(json.loads(receipt.canonical(body)))
                self.assertEqual(body["independence"]["boxed"], mode != "host")

    def test_a_record_of_before_0_2_2_gives_unknown_for_every_new_key_and_passes(self) -> None:
        gate = self.gate_of(schema=receipt.SCHEMA_V2)  # a gate.json without sandbox, limits, nonce and config paths
        self.assertEqual({key: gate[key] for key in receipt.V2_ADDS["gate"]},
                         dict.fromkeys(receipt.V2_ADDS["gate"], "unknown"))
        old = self.recorded(self.stage("work", None))
        review = self.recorded(self.stage("review", None, {**CONTAINER, "commit": HEAD}))
        for kept in (old, review):
            kept.pop("box")  # as a flow step of before T-C holds it
            kept.pop("commits")  # and of before T-K
        none = {"box": "unknown", "commits": "unknown"}  # what attest.run_entry writes for such a step
        runs = [{**self.run_of({**old, **none}, "strong", schema=receipt.SCHEMA_V2)},
                {**self.run_of({**review, **none}, "strong", "review", "approve", receipt.SCHEMA_V2,
                               "T-0138.r1"), "commit": HEAD}]
        body = self.v2_with(runs, gate)
        receipt.check_receipt(body)
        self.assertEqual(body["independence"], dict.fromkeys(receipt.INDEPENDENCE_KEYS, "unknown"))

    def test_commits_is_what_the_runs_own_run_json_shows_of_a_branch(self) -> None:
        # DECISIONS 22: team run names a branch only for a committing bot in a repository; that is the one record
        # of a writer. Anything that is neither a branch name nor null is not known.
        for spec, expected in (({"branch": "werkstatt/T-0138"}, True), ({"branch": None}, False), ({}, "unknown"),
                               ({"branch": ""}, "unknown"), ({"branch": 7}, "unknown"), ({"branch": True}, "unknown"),
                               ({"branch": ["werkstatt/T-0138"]}, "unknown"), ({"branch": False}, "unknown"),
                               ({"commits": True}, "unknown"), ({"role": "worker", "member": "worker"}, "unknown")):
            with self.subTest(spec=spec):
                self.assertIs(ev.commits_of(spec), expected) if expected != "unknown" else \
                    self.assertEqual(ev.commits_of(spec), "unknown")
                self.setUp()
                kept = self.recorded(self.stage("work", None, {**CONTAINER, **spec}))
                self.assertEqual(kept["commits"], expected)
        self.assertEqual(ev.unknown_run(self.ini, "alpha")["commits"], "unknown")

    def test_the_config_paths_are_kept_as_a_count_and_one_sha256_never_a_name(self) -> None:
        step = ev.gate_step
        empty = hashlib.sha256(b"").hexdigest()
        self.assertEqual(ev.config_kept({"config_paths": []}), {"config_paths": 0, "config_sha256": empty})
        two = ev.config_kept({"config_paths": ["b", "a"]})
        self.assertEqual(two, {"config_paths": 2, "config_sha256": hashlib.sha256(b"a\0b").hexdigest()})
        self.assertEqual(ev.config_kept({"config_paths": ["a", "b"]}), two, "the list is sorted first")
        self.assertEqual(ev.config_kept(two), two, "a flow's gate step holds the two values already")
        self.assertEqual(step(step({"config_paths": ["b", "a"], "sandbox": "bwrap", "limits": "no",
                                    "nonce": "0f" * 16})), step({"config_paths": ["b", "a"], "sandbox": "bwrap",
                                                                  "limits": "no", "nonce": "0f" * 16}))
        nothing = {"config_paths": "unknown", "config_sha256": "unknown"}
        for bad in ({}, {"config_paths": None}, {"config_paths": "a"}, {"config_paths": ["a", 1]},
                    {"config_paths": [["a"]]}, {"config_paths": ["\ud800"]}, {"config_paths": {"a": 1}},
                    {"config_paths": 2}, {"config_paths": 2, "config_sha256": "ab"},
                    {"config_paths": True, "config_sha256": empty}, {"config_paths": -1, "config_sha256": empty},
                    {"config_paths": 2 ** 53, "config_sha256": empty}, {"config_sha256": empty}):
            with self.subTest(bad=bad):
                self.assertEqual(ev.config_kept(bad), nothing)
        self.assertNotIn("AGENTS.md", json.dumps(step({"config_paths": ["AGENTS.md"]})))

    def test_sandbox_limits_and_nonce_of_their_own_shape_else_unknown(self) -> None:
        step = ev.gate_step
        for key, good, bad in (("sandbox", ("container", "bwrap", "none"), ("host", "Container", "", None, 1, ["none"])),
                               ("limits", ("yes", "no"), ("YES", "true", True, None, 1)),
                               ("nonce", ("0f" * 8, "0f" * 16, "0f" * 32), ("0f" * 7, "0F" * 16, "0f" * 33, "x" * 32,
                                                                           None, 15, "0f" * 16 + "\n"))):
            for value in good:
                self.assertEqual(step({key: value})[key], value, (key, value))
            for value in bad:
                self.assertEqual(step({key: value})[key], "unknown", (key, value))
            self.assertEqual(step({})[key], "unknown", key)

    def test_a_v1_entry_with_a_box_is_refused(self) -> None:
        runs, gate = self.all_runs()[:1], self.gate_of()
        self.assertNotIn("box", runs[0])
        runs[0]["box"] = "container"
        with self.assertRaises(Refused):
            receipt.check_receipt(self.receipt_with(runs, gate))

    def test_a_gate_without_a_command_passes(self) -> None:
        gate = self.gate_of(command="", code=None)
        self.assertIsNone(gate["code"])
        receipt.check_receipt(self.receipt_with(self.all_runs()[:1], gate))

    def test_a_linked_egress_log_is_null(self) -> None:
        stage = self.stage("linked", None)
        (self.root / "real.log").write_text("".join(f"{line}\n" for line in COMPLETE))
        (stage / "egress.log").symlink_to(self.root / "real.log")
        run = self.recorded(stage)
        self.assertIsNone(run["egress"]["log"])
        receipt.check_receipt(self.receipt_with([self.run_of(run, "strong")], self.gate_of()))

    def test_the_values_of_before_t0138_are_refused(self) -> None:
        good = self.receipt_with(self.all_runs()[:1], self.gate_of())
        receipt.check_receipt(good)
        for what, change in (
                ("a bool log", lambda r: r["runs"][0]["egress"].update(log=True)),
                ("a false log", lambda r: r["runs"][0]["egress"].update(log=False)),
                ("a unicode arrow tier", lambda r: r["runs"][0].update(tier="mid→strong")),
                ("a gate without code", lambda r: r["gate"].pop("code")),
                ("a gate without command_sha256", lambda r: r["gate"].pop("command_sha256"))):
            bad = copy.deepcopy(good)
            change(bad)
            with self.subTest(what), self.assertRaises(Refused):
                receipt.check_receipt(bad)


if __name__ == "__main__":
    unittest.main()

"""Tests for .agents/bin/teamlib/attest.py (receipts R3a): `team receipt make ... --dry-run` builds the unsigned
change receipt of one landed commit from the team's own records, and `team receipt need`. A real git repository
(squash, fast-forward, a two-parent merge, a main that moved, a submodule bump, an empty change); flow steps whose
evidence comes from teamlib.evidence's real functions; run.finished events written through bin/log. Every body built
here passes teamlib.receipt.check_receipt (the R1 contract)."""

from __future__ import annotations

import configparser
import contextlib
import copy
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_flow_evidence import CONTAINER, evidence_module, proxy

ev = evidence_module()
from teamlib import attest, core, flow, receipt, state  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env  # noqa: E402

TEAM = Path(__file__).resolve().parents[1] / ".agents" / "bin" / "team"
TASK = "T-9"
NAME = "Werkstatt Review"
CONFIG = ("[team]\nname = Werkstatt\n[federation]\nname = werkstatt\n[environment]\nmode = container\n"
          "network = egress\n[runner.alpha]\ncommand = env A=1 /opt/tools/claude -p\n"
          "[runner.beta]\ncommand = codex exec\n[flow]\ngate = scripts/pre-gate.sh\n")
PRIVATE = [proxy("127.0.0.1", "11434", "allowed", "private"), "egress-proxy: listening on port 3128"]
PUBLIC = [proxy("api.example.com", "443", "allowed", "ok"), *PRIVATE]
BRIDGE = {"mode": "container", "network": "bridge"}
HOST = {"mode": "host"}
NONCE = "5a" * 16  # the nonce team flow passed to its gate run
V2 = receipt.SCHEMA_V2
NO_AUTHORITY = {"kind": "unknown", "decision": None, "decision_sha256": None, "by": None, "head": "unknown"}
# What gate.json and a flow's gate step hold since 0.2.2 (REL022 T-F, T-K) and a record of before lacks.
SINCE_022 = ("sandbox", "limits", "nonce", "config_paths", "config_sha256")
# Built from parts so this file holds no contiguous key.
AWS = "AKIA" + "IOSFODNN7EXAMPL0"
GIT_ENV = {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")}, "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_AUTHOR_NAME": "Test Human", "GIT_AUTHOR_EMAIL": "h@example.invalid",
           "GIT_COMMITTER_NAME": "Test Human", "GIT_COMMITTER_EMAIL": "h@example.invalid"}


def ini_of(text: str = CONFIG) -> configparser.ConfigParser:
    ini = configparser.ConfigParser(interpolation=None)
    ini.read_string(text)
    return ini


def setUpModule() -> None:
    isolate_wouf_env()


class Records(unittest.TestCase):
    """A team folder (config, flow, stages, events) and a git repository with base and reviewed commits."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.team = self.root / "team"
        self.team.mkdir()
        (self.team / "config.ini").write_text(CONFIG)
        self.ini = ini_of()
        env = {"WOUF_TEAM_DIR": str(self.team), "WOUF_EVENTS_DIR": str(self.team / "events"),
               "WOUF_LOG_DIR": str(self.team / "logs"), "WOUF_STATE_DB": str(self.team / "env" / "state.sqlite")}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.base = self.commit({"a.txt": "one\n"}, "base")
        self.git("checkout", "-q", "-b", "work")
        self.reviewed = self.commit({"a.txt": "two\n"}, "the change")
        self.git("checkout", "-q", "main")
        self.steps: list = []
        self.folder = self.team / "flows" / TASK
        self.folder.mkdir(parents=True)
        (self.folder / "brief.md").write_text("Task: T-9\nClass: security\nObjective: x\n")

    # ------------------------------------------------------------ git

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True, text=True,
                              env=GIT_ENV).stdout.strip()

    def commit(self, files: dict, message: str) -> str:
        for name, text in files.items():
            (self.repo / name).write_text(text)
            self.git("add", name)
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def squash(self, parent: str | None = None, of: str | None = None) -> str:
        """A squash merge onto main: the reviewed tree on parent (default base); main moves to it."""
        landed = self.git("commit-tree", f"{of or self.reviewed}^{{tree}}", "-p", parent or self.base, "-m", "squash")
        self.git("update-ref", "refs/heads/main", landed)
        return landed

    # ------------------------------------------------------------ records

    def stage(self, bot: str, run_id: str, commit: str, lines: list | None = PRIVATE, spec: dict = CONTAINER,
              block: str | None = None, runner: str = "alpha", commits: bool | None = None) -> dict:
        """A run folder as the lead collects it; returns run_record of it, as flow_step keeps it. run.json names a
        branch as team run does: for a bot that commits (commits; by default the run under the task's own id)."""
        stage = self.team / "env" / bot / "tasks" / run_id
        stage.mkdir(parents=True, exist_ok=True)
        run = {**spec, "task": run_id, "member": bot, "name": f"Werkstatt {bot.title()}", "runner": runner,
               "model": "default", "tier": "strong", "commit": commit,
               "branch": f"werkstatt/{TASK}" if (run_id == TASK if commits is None else commits) else None}
        (stage / "run.json").write_text(json.dumps(run))
        result = {"state": "done", "tokens": "1/2/3/4"}
        (stage / "result.json").write_text(json.dumps(result))
        (stage / "output.log").write_text(f"work\n{block}\nEvidence: x\n" if block else "work\n")
        if lines is not None:
            (stage / "egress.log").write_text("".join(f"{line}\n" for line in lines))
        return ev.run_record(self.ini, stage, run, result, runner)

    def event(self, run_id: str, bot: str, ref: str | None, outcome: str = "done") -> None:
        data = {"bot": bot, "runner": "alpha", "tier": "strong", "model": "default", "effort": "high",
                "outcome": outcome, **({"ref": ref} if ref else {})}
        state.store().event_append("run.finished", "lead", run_id, data)

    def worker(self, lines: list | None = PRIVATE, spec: dict = CONTAINER) -> None:
        kept = self.stage("worker", TASK, self.base, lines, spec)
        self.event(TASK, "worker", f"werkstatt/{TASK}")
        self.steps.append({"kind": "worker", "bot": "worker", "task": TASK, "outcome": "done", "runner": "alpha",
                           "tier": "strong", **kept, "status": "ready", "head": self.reviewed})

    def gate(self, head: str | None = None, base: str | None = None, network: str = "none",
             event: bool = True, bound: bool = True, **more) -> dict:
        """A gate step as flow_step keeps it: gate.json as team gate writes it since 0.2.2 (in a container, with
        limits, the flow's nonce and no changed configuration path; more: other values), read back by gate_step,
        and its flow.step event (step_event; not bound: a gate event of before it carried head and base)."""
        log = self.root / "gate.log"
        log.write_text("2 files, 30 functions, 0 failures\n")
        ini = ini_of(CONFIG + f"gate_network = {network}\n")
        result = {"task": TASK, "head": head or self.reviewed, "base": base or self.base, "outside": [], "code": 0,
                  "state": "green", "why": "gate command passed", "sandbox": "container", "limits": "yes",
                  "nonce": NONCE, "config_paths": [], "config_denied": [],
                  **ev.gate_record(ini, "scripts/pre-gate.sh", log, "a.txt\0"), **more}
        step = {"kind": "gate", "outcome": "green", "head": result["head"], "why": result["why"],
                **ev.gate_step(result)}
        self.steps.append(step)
        self.gate_json(result)
        if event:
            kind, actor, task, data = flow.step_event(TASK, step)
            if not bound:
                data = {k: v for k, v in data.items() if k not in ("head", "base")}
            state.store().event_append(kind, actor, task, data)
        return result

    def gate_json(self, result: dict | None) -> None:
        """gate.json as team gate leaves it (None: no gate ran)."""
        folder = self.team / "env" / "gate" / TASK
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "gate.json").unlink(missing_ok=True)
        if result is not None:
            (folder / "gate.json").write_text(json.dumps(result))

    def review(self, number: int, commit: str | None = None, typed: str | None = None, word: str = "APPROVE",
               lines: list | None = PRIVATE, spec: dict = CONTAINER, flow: bool = True, event: bool = True) -> str:
        """A review run T-9.r<n> on commit (default reviewed) whose block says word typed (default the commit)."""
        run_id, commit = f"{TASK}.r{number}", commit or self.reviewed
        block = f"{NAME} · {run_id} · {word} {typed or commit}".rstrip()
        kept = self.stage("review", run_id, commit, lines, spec, block, runner="beta")
        if event:
            self.event(run_id, "review", commit)
        if flow:
            verdict = {"APPROVE": "approve", "CHANGES": "changes"}[word]
            self.steps.append({"kind": "review", "bot": "review", "task": run_id, "outcome": "done", "runner": "beta",
                               "tier": "strong", "index": number, **kept, "verdict": verdict, "bugs": [],
                               "changes": [], "head": commit})
        return run_id

    def flow(self, **extra) -> None:
        state_json = {"task": TASK, "repo": str(self.repo), "base": self.base, "branch": f"werkstatt/{TASK}",
                      "class": "security", "steps": self.steps, "status": "ready", "head": self.reviewed, **extra}
        (self.folder / "state.json").write_text(json.dumps(state_json))
        if "closed" in extra:  # the lead's own close event, which team flow TASK --close writes with the object
            state.store().event_append("flow.step", "lead", TASK, {"kind": "end", "status": "closed"})

    def happy(self) -> None:
        """worker, green gate, two approving reviews in the flow."""
        self.worker()
        self.gate()
        self.review(1)
        self.review(2)
        self.flow()

    def build(self, landed: str, reviewed: str | None = None, schema: str | None = None, **opts) -> dict:
        o = {"--reviewed": reviewed or self.reviewed, "--landed": landed, "--repo": None, "--repo-name": "wouf",
             "--pr": 7, "--brief": None, **opts}
        body = attest.build(self.ini, TASK, o) if schema is None else attest.build(self.ini, TASK, o, schema)
        self.assertEqual(body["schema"], schema or "wouf.receipt.v1")  # without a schema: v1, as 0.2.1 stored
        receipt.check_receipt(body)  # the R1 contract, again
        receipt.check_receipt(json.loads(receipt.canonical(body)))
        return body

    def refused(self, landed: str, text: str, schema: str | None = None, **opts) -> str:
        with self.assertRaises(receipt.Refused) as caught:
            self.build(landed, schema=schema, **opts)
        message = str(caught.exception)
        self.assertIn(text, message)
        self.assertEqual(len(message.splitlines()), 1)
        return message


class ChangeTest(Records):
    def test_a_squash_merge_builds_a_checked_sovereign_receipt(self) -> None:
        self.happy()
        landed = self.squash()
        body = self.build(landed)
        self.assertEqual(body["change"], {"base": self.base, "reviewed": self.reviewed, "landed": landed,
                                          "landed_parent": self.base, "tree": self.git("rev-parse", f"{landed}^{{tree}}"),
                                          "files": 1, "merge": "squash", "pr": 7})
        self.assertEqual((body["team"], body["class"], body["repo"], body["brief"]["source"]),
                         ("werkstatt", "security", "wouf", "flow"))
        self.assertEqual((body["reviews"]["required"], body["reviews"]["approved"]), (2, 2))
        self.assertEqual([r["source"] for r in body["reviews"]["rounds"]], ["flow", "flow"])
        self.assertEqual([r["cli"] for r in body["runs"]], ["claude", "codex", "codex"])
        self.assertEqual([r["vendor"] for r in body["runs"]], ["anthropic", "openai", "openai"])
        self.assertEqual(body["gate"]["network"], "none")
        self.assertEqual(body["flags"], {"sovereign": True})
        self.assertEqual(body["usage"], {"tokens": 30, "known_runs": 3, "unknown_runs": 0, "cost": "unknown"})

    def test_a_fast_forward_lands_the_reviewed_commit_itself(self) -> None:
        self.happy()
        self.git("update-ref", "refs/heads/main", self.reviewed)
        body = self.build(self.reviewed)
        self.assertEqual((body["change"]["merge"], body["change"]["landed"], body["change"]["landed_parent"]),
                         ("fast-forward", self.reviewed, self.base))

    def test_a_fast_forward_past_the_reviewed_commit_is_refused(self) -> None:
        self.happy()
        self.git("checkout", "-q", "work")
        later = self.commit({"b.txt": "more\n"}, "unreviewed")
        self.git("update-ref", "refs/heads/main", later)
        self.refused(later, "fast-forward: the landed commit is not the reviewed commit")

    def test_a_two_parent_merge_is_refused(self) -> None:
        self.happy()
        merged = self.git("commit-tree", f"{self.reviewed}^{{tree}}", "-p", self.base, "-p", self.reviewed,
                          "-m", "merge")
        self.git("update-ref", "refs/heads/main", merged)
        self.refused(merged, "has 2 parents")

    def test_a_main_that_moved_before_the_merge_is_refused(self) -> None:
        self.happy()
        moved = self.commit({"c.txt": "other\n"}, "main moved")
        self.refused(self.squash(parent=moved), "squash: landed^1 is not change.base")

    def test_a_landed_tree_that_is_not_the_reviewed_tree_is_refused(self) -> None:
        self.happy()
        self.git("checkout", "-q", "work")
        other = self.commit({"a.txt": "three\n"}, "other")
        self.git("checkout", "-q", "main")
        self.refused(self.squash(of=other), "squash: the landed tree is not the reviewed tree")

    def test_a_submodule_bump_counts_as_a_file(self) -> None:
        self.git("update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},sub")
        self.base = self.commit({}, "a submodule")
        self.git("checkout", "-q", "-B", "work")
        self.git("update-index", "--cacheinfo", f"160000,{'2' * 40},sub")
        self.reviewed = self.commit({}, "bump")
        self.git("checkout", "-q", "main")
        self.happy()
        self.assertEqual(self.build(self.squash())["change"]["files"], 1)

    def test_an_empty_change_is_refused(self) -> None:
        self.git("checkout", "-q", "-B", "work", self.base)
        self.reviewed = self.commit({}, "nothing")
        self.git("checkout", "-q", "main")
        self.happy()
        self.refused(self.squash(), "files = 0")

    def test_a_landed_commit_outside_main_is_refused(self) -> None:
        self.happy()
        landed = self.git("commit-tree", f"{self.reviewed}^{{tree}}", "-p", self.base, "-m", "squash")
        self.refused(landed, "not reachable from refs/heads/main")

    def test_a_sha256_commit_or_base_is_refused(self) -> None:
        self.happy()
        landed = self.squash()
        self.refused(landed, "v1 is SHA-1 only (SPEC 2.1)", **{"--reviewed": "a" * 64})
        self.flow(base="b" * 64)
        self.refused(landed, "change.base is a SHA-256 commit id: v1 is SHA-1 only (SPEC 2.1)")

    def test_a_secret_shaped_string_is_refused_without_its_value(self) -> None:
        self.happy()
        message = self.refused(self.squash(), "looks like it contains a secret", **{"--repo-name": f"x {AWS}"})
        self.assertNotIn(AWS, message)


class GateTest(Records):
    def test_no_green_gate_on_the_reviewed_head_is_refused(self) -> None:
        self.worker()
        self.gate(head=self.base)
        self.review(1)
        self.review(2)
        self.flow()
        self.refused(self.squash(), "no green gate on the reviewed head")

    def test_gate_json_on_the_reviewed_head_is_the_evidence_without_a_flow_step(self) -> None:
        self.worker()
        result = self.gate()
        self.steps.pop()
        self.review(1)
        self.review(2)
        self.flow()
        folder = self.team / "env" / "gate" / TASK
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "gate.json").write_text(json.dumps(result))
        body = self.build(self.squash())
        self.assertEqual((body["gate"]["head"], body["gate"]["code"]), (self.reviewed, 0))
        (folder / "gate.json").write_text(json.dumps({**result, "state": "red", "code": 1}))
        self.refused(self.squash(), "no green gate on the reviewed head")

    def test_a_flow_gate_step_counts_after_a_later_gate_overwrote_gate_json(self) -> None:
        # The flow gate step is the evidence first; a later gate on another head (or none left) does not undo it.
        self.worker()
        result = self.gate()
        self.review(1)
        self.review(2)
        self.flow()
        self.assertEqual(self.build(self.squash())["flags"], {"sovereign": True})
        for later in ({**result, "head": self.base}, {**result, "head": self.base, "state": "red", "code": 1}, None):
            self.gate_json(later)
            body = self.build(self.squash())
            self.assertEqual((body["gate"]["head"], body["gate"]["code"], body["gate"]["base"]),
                             (self.reviewed, 0, self.base))
            # Only gate.json held the network: without it nothing corroborates it, so no flag rests on it.
            self.assertEqual((body["gate"]["network"], body["flags"]), ("unknown", {}))

    def test_a_forged_gate_step_is_refused(self) -> None:
        # A hand-edited state.json adds a green gate step on the reviewed head: no gate ran on it, no event holds it.
        held = "the flow's green gate step on the reviewed head is held by no record"
        self.worker()
        result = self.gate(event=False)
        self.review(1)
        self.review(2)
        self.flow()
        # The flow's start event (team flow writes it), so the flow is the lead's and its gate step is what is judged.
        state.store().event_append("flow.step", "lead", TASK, {"kind": "start", "status": "running", "base": self.base})
        self.gate_json({**result, "head": self.base})
        self.refused(self.squash(), held)
        self.gate_json(None)
        self.refused(self.squash(), held)

    def test_a_gate_step_moved_to_the_reviewed_head_is_refused(self) -> None:
        # A real green gate on another head, its step edited to name the reviewed head: its reviews ran on the other.
        self.worker()
        self.gate(head=self.base)
        self.review(1, commit=self.base)
        self.steps[1]["head"] = self.reviewed
        self.review(2)
        self.review(3)
        self.flow()
        self.refused(self.squash(), "is held by no record")

    def test_a_gate_step_that_is_not_the_gate_json_of_its_head_is_refused(self) -> None:
        self.worker()
        result = self.gate()
        self.review(1)
        self.review(2)
        self.flow()
        forged = "the flow's green gate step on the reviewed head is not the gate gate.json records"
        # gate.json on the reviewed head, but another gate than the step claims (state, exit, command, network).
        for other in ({"state": "red", "code": 1}, {"code": 3}, {"command_sha256": "0" * 64}, {"network": "bridge"}):
            self.gate_json({**result, **other})
            self.refused(self.squash(), forged)

    def test_a_real_gate_on_the_base_with_its_step_edited_to_the_reviewed_head_is_refused(self) -> None:
        # The r7/r8 forgery: a real green gate (and its event) on the base, two approving reviews of the reviewed
        # commit, only the gate step's head edited; gate.json is on the base. No gate event names the reviewed head.
        self.worker()
        self.gate(head=self.base)
        self.review(1)
        self.review(2)
        self.steps[1]["head"] = self.reviewed
        self.flow()
        self.refused(self.squash(), "no gate event on the reviewed head")
        # The same with the reviews placed after the gate step out of the flow, as r7 reordered them.
        self.review(3, flow=False)
        self.flow()
        self.refused(self.squash(), "no gate event on the reviewed head")

    def test_a_genuine_gate_on_the_reviewed_head_builds_from_its_bound_event(self) -> None:
        self.worker()
        self.gate()
        self.review(1)
        self.review(2)
        self.flow()
        self.gate_json(None)
        body = self.build(self.squash())
        self.assertEqual((body["gate"]["head"], body["gate"]["base"], body["gate"]["network"]),
                         (self.reviewed, self.base, "unknown"))

    def test_a_gate_event_on_the_reviewed_head_of_another_base_binds_nothing(self) -> None:
        self.worker()
        self.gate(base=self.reviewed)
        self.steps[1]["base"] = self.base
        self.review(1)
        self.review(2)
        self.flow()
        self.gate_json(None)
        self.refused(self.squash(), "no gate event on the reviewed head")

    def test_an_old_gate_event_without_a_head_builds_only_from_gate_json(self) -> None:
        self.worker()
        result = self.gate(bound=False)
        self.review(1)
        self.review(2)
        self.flow()
        body = self.build(self.squash())
        self.assertEqual((body["gate"]["head"], body["gate"]["network"]), (self.reviewed, "none"))
        for later in ({**result, "head": self.base}, None):
            self.gate_json(later)
            self.refused(self.squash(), "no gate event on the reviewed head")

    def test_a_gate_on_another_base_is_refused(self) -> None:
        self.worker()
        self.gate(base=self.reviewed)
        self.review(1)
        self.review(2)
        self.flow()
        self.refused(self.squash(), "the gate's base is not change.base")


class V2Test(Records):
    """The v2 body (REL022 T-K): v1 and the new evidence fields, each from a record or unknown. make stores v1."""

    def authorized(self, actor: str = "lead", task: str = TASK, head: str | None = None, **who) -> None:
        """A merge.authorized event as team merge yes writes it (bin/log takes it from any actor)."""
        state.store().event_append("merge.authorized", actor, task,
                                   {"task": task, "head": head or self.reviewed, **who})

    def old_gate_step(self) -> None:
        """The flow's gate step as a flow of before 0.2.2 left it."""
        step = next(step for step in self.steps if step["kind"] == "gate")
        for key in SINCE_022:
            del step[key]
        self.flow()

    def test_the_v2_body_is_the_v1_body_and_the_new_fields(self) -> None:
        self.happy()
        landed = self.squash()
        with mock.patch.object(attest, "stamp", return_value=attest.stamp()):
            v1, v2 = self.build(landed), self.build(landed, schema=V2)
        self.assertEqual(v2["change"]["base_tree"], self.git("rev-parse", f"{self.base}^{{tree}}"))
        self.assertEqual({key: v2["gate"][key] for key in receipt.V2_ADDS["gate"]},
                         {"sandbox": "container", "limits": "yes", "config_paths": 0,
                          "config_sha256": hashlib.sha256(b"").hexdigest()})
        self.assertEqual([run["box"] for run in v2["runs"]], ["container"] * 3)
        self.assertEqual(v2["authority"], NO_AUTHORITY)
        self.assertEqual(v2["independence"], {"same_bot": False, "same_runner": False, "same_vendor": False,
                                              "same_model": "unknown", "boxed": True})
        self.assertNotIn("nonce", v2["gate"])
        self.assertNotIn(NONCE, receipt.canonical(v2).decode())
        # Without what v2 adds, and under v1's name, it is the v1 body byte for byte.
        less = copy.deepcopy(v2)
        for part, keys in (("change", receipt.V2_ADDS["change"]), ("gate", receipt.V2_ADDS["gate"])):
            for key in keys:
                del less[part][key]
        self.assertEqual([(run["role"], run["commits"]) for run in v2["runs"]],
                         [("worker", True), ("review", False), ("review", False)])
        for run in less["runs"]:
            for key in receipt.V2_ADDS["run"]:
                del run[key]
        for key in receipt.V2_ADDS["top"]:
            del less[key]
        less["schema"] = v1["schema"]
        self.assertEqual(receipt.canonical(less), receipt.canonical(v1))
        self.refused(landed, "the schema must be wouf.receipt.v1 or wouf.receipt.v2", schema="wouf.receipt.v3")

    def test_authority_is_the_leads_newest_own_record_for_the_reviewed_head(self) -> None:
        self.happy()
        landed = self.squash()
        digest = "ab" * 32
        self.authorized(authority="standing", decision="D-3", decision_sha256=digest)
        standing = {**NO_AUTHORITY, "kind": "standing", "decision": "D-3", "decision_sha256": digest,
                    "head": self.reviewed}
        self.assertEqual(self.build(landed, schema=V2)["authority"], standing)
        self.authorized(authority="yes", by="owner")  # standing and yes may both be there: the newest counts
        yes = {**NO_AUTHORITY, "kind": "yes", "by": "owner", "head": self.reviewed}
        self.assertEqual(self.build(landed, schema=V2)["authority"], yes)
        self.authorized(authority="standing", decision="D-3", decision_sha256=digest)
        self.assertEqual(self.build(landed, schema=V2)["authority"], standing)
        # A record for another head, of another task or by another actor is not the lead's for this head.
        self.authorized(head=self.base, authority="yes", by="other-head")
        self.authorized(task="T-8", authority="yes", by="other-task")
        self.authorized(actor="worker", authority="yes", by="a-bot")
        self.authorized(actor="human", authority="yes", by="a-human")
        self.assertEqual(self.build(landed, schema=V2)["authority"], standing)
        self.assertNotIn("authority", self.build(landed))

    def test_without_the_leads_own_record_for_the_reviewed_head_authority_is_unknown(self) -> None:
        self.happy()
        landed = self.squash()
        self.assertEqual(self.build(landed, schema=V2)["authority"], NO_AUTHORITY)
        self.authorized(head=self.base, authority="yes", by="owner")
        self.authorized(task="T-8", authority="yes", by="owner")
        for actor in ("worker", "review", "human", "team"):
            self.authorized(actor=actor, authority="yes", by="owner")
        self.assertEqual(self.build(landed, schema=V2)["authority"], NO_AUTHORITY)

    def test_a_record_of_another_shape_is_unknown_never_a_guess(self) -> None:
        # bin/log refuses these on append; a file written by hand could hold them. The newest one is the record.
        self.happy()
        landed = self.squash()
        yes = {"task": TASK, "head": self.reviewed, "authority": "yes", "by": "owner"}
        standing = {"task": TASK, "head": self.reviewed, "authority": "standing", "decision": "D-3",
                    "decision_sha256": "ab" * 32}
        bad = [{**yes, "by": "the owner"}, {**yes, "by": ""}, {**yes, "by": None}, {**yes, "by": ["owner"]},
               {**yes, "by": "unknown"},  # nobody is named: that is kind unknown, not a yes
               {**yes, "decision": "D-3"}, {**yes, "note": "x"}, {k: v for k, v in yes.items() if k != "by"},
               {**yes, "authority": "unknown"}, {**yes, "authority": ["yes"]}, {**yes, "authority": "owner"},
               {**standing, "decision": "3"}, {**standing, "decision_sha256": "unknown"}, {**standing, "by": "owner"},
               {k: v for k, v in standing.items() if k != "decision_sha256"}, {**standing, "decision": None},
               {"task": TASK, "head": self.reviewed, "authority": "unknown"}]
        real = attest.lead_events()
        for data in bad:
            with self.subTest(data=data):
                event = {"kind": "merge.authorized", "actor": "lead", "scope": "local", "task": TASK, "data": data}
                good = {**event, "data": yes}
                with mock.patch.object(attest, "lead_events", return_value=[*real, good, event]):
                    self.assertEqual(self.build(landed, schema=V2)["authority"], NO_AUTHORITY)
                with mock.patch.object(attest, "lead_events", return_value=[*real, event, good]):
                    self.assertEqual(self.build(landed, schema=V2)["authority"]["kind"], "yes")

    def test_the_box_of_each_run_comes_from_its_step_and_a_host_review_is_not_boxed(self) -> None:
        self.worker()
        self.gate()
        self.review(1)
        self.review(2, spec=HOST, lines=None)
        self.flow()
        body = self.build(self.squash(), schema=V2)
        self.assertEqual([(run["run"], run["box"]) for run in body["runs"]],
                         [(TASK, "container"), (f"{TASK}.r1", "container"), (f"{TASK}.r2", "host")])
        self.assertIs(body["independence"]["boxed"], False)
        self.assertEqual(body["flags"], {})

    def test_a_host_worker_is_not_boxed_either(self) -> None:
        self.worker(spec=HOST, lines=None)
        self.gate()
        self.review(1)
        self.review(2)
        self.flow()
        body = self.build(self.squash(), schema=V2)
        self.assertEqual([run["box"] for run in body["runs"]], ["host", "container", "container"])
        self.assertIs(body["independence"]["boxed"], False)

    def test_a_step_without_a_box_is_unknown_and_a_review_takes_it_from_its_own_run_json(self) -> None:
        self.worker()
        self.gate()
        self.review(1)
        self.review(2, spec=HOST, lines=None)
        for step in self.steps:
            step.pop("box", None)  # as a flow of before 0.2.2 left its steps
        self.flow()
        landed = self.squash()
        # A review run id never repeats, so its run.json is the record of that run; a worker's may be a later
        # attempt's, so nothing says what this one ran in.
        body = self.build(landed, schema=V2)
        self.assertEqual([run["box"] for run in body["runs"]], ["unknown", "container", "host"])
        self.assertIs(body["independence"]["boxed"], False)
        for word in ("Container", "vm", 1, None, ["container"]):
            self.steps[0]["box"] = word
            self.flow()
            self.assertEqual(self.build(landed, schema=V2)["runs"][0]["box"], "unknown", repr(word))
        # A review whose event is missing has no record beside its step: the step's word stands, and without one
        # the box is unknown.
        self.setUp()
        self.worker()
        self.gate()
        self.review(1)
        self.review(2)
        self.review(3, event=False)
        self.flow()
        self.assertEqual(self.build(self.squash(), schema=V2)["runs"][3]["box"], "container")
        self.steps[-1].pop("box")
        self.flow()
        body = self.build(self.squash(), schema=V2)
        self.assertEqual(body["runs"][3]["box"], "unknown")
        self.assertIs(body["independence"]["boxed"], True)  # that review does not count

    def test_a_step_edited_to_another_box_than_its_run_json_is_refused(self) -> None:
        self.worker()
        self.gate()
        self.review(1)
        self.review(2, spec=HOST, lines=None)
        review = self.steps[-1]
        review["box"] = "container"  # the run.json of the counting review says host
        review["egress"]["mode"] = "none"
        self.flow()
        landed = self.squash()
        self.refused(landed, f"flow step {TASK}.r2 names another box than its run.json", schema=V2)
        review.pop("box")  # nor does a removed box hide the host: the run.json is the record
        self.flow()
        self.refused(landed, "egress.mode must agree on host", schema=V2)
        self.build(landed)  # v1 holds no box and builds as before

    def test_a_step_whose_run_json_a_rerun_replaced_keeps_its_word(self) -> None:
        self.worker()
        self.gate()
        self.review(1)
        self.review(2)
        self.stage("worker", TASK, self.reviewed, spec=HOST, lines=None)  # a later run of the same bot and task
        self.flow()
        self.assertEqual(self.build(self.squash(), schema=V2)["runs"][0]["box"], "container")

    def test_a_bot_that_is_no_text_in_a_step_is_refused_not_a_crash(self) -> None:
        # From reviews A and B, round 1: a hand-edited state.json may hold a list or an object as a step's bot. The
        # lookups of the step's run event (egress_kept, box_held) took it as a key and raised TypeError.
        def edited(at: int, bad, third: bool):
            self.steps.clear()
            self.happy()
            if third:  # a review step without a proxy log: only box_held looks its event up
                self.review(3, spec=HOST, lines=None)
            self.steps[at]["bot"] = bad
            self.flow()
        landed = None
        cases = (("the worker step", 0, False, TASK), ("a review step with a proxy log", 2, False, f"{TASK}.r1"),
                 ("a review step without one", -1, True, f"{TASK}.r3"))
        for bad in (["review"], {"a": 1}):
            for name, at, third, _ in cases:
                for schema in (None, V2):
                    with self.subTest(bot=bad, step=name, schema=schema):
                        edited(at, bad, third)
                        landed = landed or self.squash()
                        self.refused(landed, "", schema=schema)  # Refused, and no other exception
        # An empty list or object reads as a step without a bot: nothing of the step is believed without its event.
        for bad in ([], {}):
            for name, at, third, run_id in cases:
                for schema in (None, V2):
                    with self.subTest(bot=bad, step=name, schema=schema):
                        edited(at, bad, third)
                        body = self.build(landed, schema=schema)
                        (run,) = [run for run in body["runs"] if run["run"] == run_id]
                        self.assertEqual((run["bot"], run["egress"]["log"]), ("unknown", None if third else "unknown"))
                        self.assertEqual([item["counts"] for item in body["reviews"]["rounds"]
                                          if item["run"] == run_id], [] if run_id == TASK else [False])

    def test_a_scout_run_alone_is_no_writer_and_nothing_is_known_of_independence(self) -> None:
        # From review A, round 1: the change was written outside any recorded run (a closed flow, the gate by
        # hand, two reviews outside the flow). The scout's tool and box say nothing of who wrote it.
        nothing = dict.fromkeys(receipt.INDEPENDENCE_KEYS, "unknown")
        self.stage("scout", f"{TASK}.scout", self.base)
        self.event(f"{TASK}.scout", "scout", self.base)
        self.gate(event=False)
        self.steps.clear()
        self.review(1, flow=False)
        self.review(2, flow=False)
        self.flow(status="closed", closed=ClosedFlowTest.CLOSED)
        landed = self.squash()
        body = self.build(landed, schema=V2)
        self.assertEqual([(run["run"], run["role"]) for run in body["runs"]],
                         [(f"{TASK}.r1", "review"), (f"{TASK}.r2", "review"), (f"{TASK}.scout", "scout")])
        self.assertEqual(body["reviews"]["approved"], 2)
        self.assertEqual(body["independence"], nothing)
        self.worker()  # with the worker's run recorded too, the same record states the separation
        self.steps.clear()
        self.flow(status="closed", closed=ClosedFlowTest.CLOSED)
        body = self.build(landed, schema=V2)
        self.assertIn((TASK, "worker"), [(run["run"], run["role"]) for run in body["runs"]])
        self.assertEqual(body["independence"], {"same_bot": False, "same_runner": False, "same_vendor": False,
                                                "same_model": "unknown", "boxed": True})

    def by_hand(self, bot: str, runner: str = "alpha", commits: bool = False) -> None:
        """`team run <bot> T-9`: a run outside any flow under the task's own id, its event and its run.json."""
        self.stage(bot, TASK, self.base, runner=runner, commits=commits)
        self.event(TASK, bot, f"werkstatt/{TASK}" if commits else self.base)

    def outside(self) -> str:
        """A closed flow, the gate by hand and two counting reviews outside the flow; returns the landed commit."""
        self.gate(event=False)
        self.steps.clear()
        self.review(1, flow=False)
        self.review(2, flow=False)
        self.flow(status="closed", closed=ClosedFlowTest.CLOSED)
        return self.squash()

    def test_a_bot_that_cannot_commit_run_by_hand_under_the_task_id_is_no_writer(self) -> None:
        # From reviews C and D, round 2 (DECISIONS 22): such a run is named worker by its run id alone. Its own
        # run.json holds no branch, so nothing shows a writer, whatever its role says.
        nothing = dict.fromkeys(receipt.INDEPENDENCE_KEYS, "unknown")
        landed = None
        for bot in ("scout", "decide", "planner", "research"):
            with self.subTest(bot=bot):
                self.by_hand(bot)
                landed = landed or self.outside()
                body = self.build(landed, schema=V2)
                self.assertEqual([(r["run"], r["role"], r["bot"], r["commits"]) for r in body["runs"]][0],
                                 (TASK, "worker", bot, False))
                self.assertEqual(body["reviews"]["approved"], 2)
                self.assertEqual(body["independence"], nothing)
                self.assertEqual(receipt.parties(body["runs"], body["reviews"]["rounds"])[0], [])
                self.assertEqual(self.build(landed)["runs"][0]["role"], "worker")  # v1 is as it was
        # The control: the worker run by hand under the same id, which could commit, gives the separation.
        self.by_hand("worker", commits=True)
        body = self.build(landed, schema=V2)
        self.assertEqual(body["runs"][0]["commits"], True)
        self.assertEqual(body["independence"], {"same_bot": False, "same_runner": False, "same_vendor": False,
                                                "same_model": "unknown", "boxed": True})

    def test_a_later_run_that_cannot_commit_hides_no_shared_runner_behind_a_false(self) -> None:
        # From review C, round 2: the worker ran by hand on the reviewers' runner, then a scout ran under the same
        # id on another one. The newest event is the record of that run id: no writer is shown, and no `false`.
        self.by_hand("worker", runner="beta", commits=True)
        landed = self.outside()
        before = self.build(landed, schema=V2)["independence"]
        self.assertEqual((before["same_runner"], before["same_vendor"]), (True, True))
        self.by_hand("scout", runner="alpha")
        after = self.build(landed, schema=V2)
        self.assertEqual([(r["bot"], r["commits"]) for r in after["runs"] if r["run"] == TASK], [("scout", False)])
        self.assertEqual(after["independence"], dict.fromkeys(receipt.INDEPENDENCE_KEYS, "unknown"))

    def test_known_limit_independence_speaks_of_the_listed_runs_only(self) -> None:
        # DECISIONS 22, addendum (review E, round 3), a documented limit and no claim of more: outside a flow the
        # body lists the newest run of a run id. The worker ran on the reviewers' runner, then the bugfixer under
        # the same id on another: the body holds the bugfixer alone, and `false` speaks of that run. Pinned so that
        # listing every run (a 0.2.3 candidate, which changes the v1 body too) is a decision, not a side effect.
        self.by_hand("worker", runner="beta", commits=True)
        landed = self.outside()
        self.assertIs(self.build(landed, schema=V2)["independence"]["same_runner"], True)
        self.by_hand("bugfixer", runner="alpha", commits=True)
        body = self.build(landed, schema=V2)
        self.assertEqual([(r["bot"], r["runner"]) for r in body["runs"] if r["run"] == TASK], [("bugfixer", "alpha")])
        self.assertIs(body["independence"]["same_runner"], False)
        page = " ".join((Path(__file__).resolve().parents[1] / "docs" / "RECEIPTS.md").read_text().split())
        self.assertIn("for a run id outside a flow it holds the newest run only", page)

    def planned(self) -> dict:
        """A flow whose worker step a bot that cannot commit ran (class plan: the planner); returns that step."""
        kept = self.stage("planner", TASK, self.base, commits=False)
        self.event(TASK, "planner", self.base)
        self.steps.append({"kind": "worker", "bot": "planner", "task": TASK, "outcome": "done", "runner": "alpha",
                           "tier": "strong", **kept, "status": "ready", "head": self.reviewed})
        self.gate()
        self.review(1)
        self.review(2)
        self.flow()
        return self.steps[0]

    def test_a_worker_step_run_by_a_bot_that_cannot_commit_is_no_writer(self) -> None:
        # The third variant (DECISIONS 22): the step's kind is worker, the bot is the planner, commits: no.
        step = self.planned()
        self.assertIs(step["commits"], False)
        landed = self.squash()
        body = self.build(landed, schema=V2)
        self.assertEqual([(r["role"], r["bot"], r["commits"]) for r in body["runs"]][0], ("worker", "planner", False))
        self.assertEqual(body["independence"], dict.fromkeys(receipt.INDEPENDENCE_KEYS, "unknown"))
        # Nor does an edit of the step name a writer against the run.json the lead still holds.
        step["commits"] = True
        self.flow()
        self.refused(landed, f"flow step {TASK} says another thing of committing than its run.json", schema=V2)
        self.build(landed)  # v1 holds no commits and builds as before

    def test_a_step_cannot_hide_a_writer_against_its_run_json_and_an_old_step_shows_none(self) -> None:
        self.happy()
        landed = self.squash()
        nothing = dict.fromkeys(receipt.INDEPENDENCE_KEYS, "unknown")
        worker = self.steps[0]
        self.assertIs(worker["commits"], True)
        worker["commits"] = False  # the worker's run.json names its branch
        self.flow()
        self.refused(landed, f"flow step {TASK} says another thing of committing than its run.json", schema=V2)
        review = self.steps[2]
        worker["commits"], review["commits"] = True, True  # a review's run.json has no branch
        self.flow()
        self.refused(landed, f"flow step {TASK}.r1 says another thing of committing than its run.json", schema=V2)
        review["commits"] = False
        # A step of before 0.2.2 kept nothing, and a value of another shape is nothing: unknown, so no writer.
        for word in (None, "true", "yes", 1, 0, "unknown", ["true"], {}):
            with self.subTest(word=word):
                worker.pop("commits", None)
                if word is not None:
                    worker["commits"] = word
                self.flow()
                body = self.build(landed, schema=V2)
                self.assertEqual(body["runs"][0]["commits"], "unknown")
                self.assertEqual(body["independence"], nothing)
        # Without the run.json (a rerun of the bot removed the folder) the step's word stands, as for the box.
        worker["commits"] = True
        shutil.rmtree(self.team / "env" / "worker" / "tasks" / TASK)
        self.flow()
        self.assertEqual(self.build(landed, schema=V2)["independence"]["same_bot"], False)

    def test_a_review_outside_the_flow_has_the_box_of_its_run_json(self) -> None:
        self.worker()
        self.gate()
        self.review(1)
        self.review(2, flow=False, spec=HOST, lines=None)
        self.flow()
        body = self.build(self.squash(), schema=V2)
        self.assertEqual([(run["run"], run["box"]) for run in body["runs"]][-1], (f"{TASK}.r2", "host"))
        self.assertIs(body["independence"]["boxed"], False)

    def test_the_gate_values_are_those_of_gate_json_through_the_step(self) -> None:
        names = ["AGENTS.md", ".agents/team/config.ini"]
        digest = hashlib.sha256(b".agents/team/config.ini\0AGENTS.md").hexdigest()
        for more, expected in (({"sandbox": "bwrap", "limits": "no"}, ("bwrap", "no", 0)),
                               ({"sandbox": "none", "limits": "no"}, ("none", "no", 0)),
                               ({"config_paths": names}, ("container", "yes", 2))):
            with self.subTest(more=more):
                self.setUp()
                self.worker()
                self.gate(**more)
                self.review(1)
                self.review(2)
                self.flow()
                gate = self.build(self.squash(), schema=V2)["gate"]
                self.assertEqual((gate["sandbox"], gate["limits"], gate["config_paths"]), expected)
                self.assertEqual(gate["config_sha256"], digest if "config_paths" in more
                                 else hashlib.sha256(b"").hexdigest())
                self.assertNotIn("AGENTS.md", receipt.canonical(gate).decode())

    def test_a_gate_json_with_another_nonce_or_none_beside_the_flows_step_is_refused(self) -> None:
        # The step holds the nonce of the gate the flow started; a gate run again by hand on the same head is
        # another gate, whatever else it says.
        self.worker()
        result = self.gate()
        self.review(1)
        self.review(2)
        self.flow()
        landed = self.squash()
        self.build(landed, schema=V2)
        for name, later in (("another nonce", {**result, "nonce": "6b" * 16}),
                            ("no nonce", {k: v for k, v in result.items() if k != "nonce"}),
                            ("a nonce of another shape", {**result, "nonce": "x"})):
            for schema in (None, V2):
                with self.subTest(case=name, schema=schema):
                    self.gate_json(later)
                    self.refused(landed, "not the gate gate.json records", schema=schema)
        for key, other in (("sandbox", "none"), ("limits", "no"), ("config_paths", ["AGENTS.md"])):
            with self.subTest(key=key):
                self.gate_json({**result, key: other})
                self.refused(landed, "not the gate gate.json records", schema=V2)

    def test_gate_json_alone_from_a_gate_run_by_hand_is_accepted_as_before(self) -> None:
        self.worker()
        result = self.gate(sandbox="none", limits="no")
        self.steps.pop()
        self.review(1)
        self.review(2)
        self.flow()
        self.gate_json({k: v for k, v in result.items() if k != "nonce"})  # team gate without --nonce
        landed = self.squash()
        self.build(landed)
        gate = self.build(landed, schema=V2)["gate"]
        self.assertEqual((gate["sandbox"], gate["limits"], gate["config_paths"]), ("none", "no", 0))

    def test_a_gate_step_of_before_0_2_2_gives_unknown_never_a_guess(self) -> None:
        self.happy()
        self.old_gate_step()
        landed = self.squash()
        unknown = dict.fromkeys(receipt.V2_ADDS["gate"], "unknown")
        # gate.json on the same head says container and yes: the step is the evidence, and it never held them.
        gate = self.build(landed, schema=V2)["gate"]
        self.assertEqual({key: gate[key] for key in unknown}, unknown)
        self.gate_json(None)
        gate = self.build(landed, schema=V2)["gate"]
        self.assertEqual({key: gate[key] for key in unknown}, unknown)
        self.build(landed)

    def test_a_gate_json_of_before_0_2_2_alone_gives_unknown_too(self) -> None:
        self.worker()
        result = self.gate()
        self.steps.pop()
        self.review(1)
        self.review(2)
        self.flow()
        self.gate_json({k: v for k, v in result.items() if k not in (*SINCE_022, "config_denied")})
        gate = self.build(self.squash(), schema=V2)["gate"]
        self.assertEqual({key: gate[key] for key in receipt.V2_ADDS["gate"]},
                         dict.fromkeys(receipt.V2_ADDS["gate"], "unknown"))

    def test_a_step_that_gate_json_no_longer_holds_keeps_the_new_values_unknown(self) -> None:
        # As for the network: the gate's event binds head and base, nothing else, so nothing confirms the rest.
        self.worker()
        result = self.gate()
        self.review(1)
        self.review(2)
        self.flow()
        landed = self.squash()
        for later in ({**result, "head": self.base}, None):
            self.gate_json(later)
            gate = self.build(landed, schema=V2)["gate"]
            self.assertEqual({key: gate[key] for key in ("network", *receipt.V2_ADDS["gate"])},
                             dict.fromkeys(("network", *receipt.V2_ADDS["gate"]), "unknown"))

    def test_make_dry_run_prints_the_v2_body_make_would_sign(self) -> None:
        # REL022 T-L: make stores the v2 body in a DSSE envelope, so its dry run prints that body.
        self.happy()
        landed = self.squash()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(attest.cmd_receipt(self.ini, ["make", TASK, "--reviewed", self.reviewed, "--landed",
                                                           landed, "--dry-run"]), 0)
        body = json.loads(out.getvalue())
        self.assertEqual(body["schema"], "wouf.receipt.v2")
        self.assertEqual(sorted(body), sorted(receipt.keys_of(receipt.SCHEMA_V2, "top")))
        receipt.check_receipt(body, receipt.SCHEMA_V2)
        self.assertEqual(out.getvalue(), receipt.canonical(body).decode() + "\n")


class ClosedFlowTest(Records):
    """A closed flow (state.json has `closed`) is history, not evidence: build reads base and gate from gate.json and
    the runs and rounds from the run events, as without a flow (#158: the lead drove the task after its flow closed)."""

    CLOSED = {"at": "2026-11-07T12:46:57+00:00", "reason": "ship and lead steps drive this task; flow bugfixer stopped",
              "from": "blocked"}

    def old_commit(self) -> str:
        """A commit of the repository that is neither landed^1 nor an ancestor of the reviewed commit."""
        return self.git("commit-tree", f"{self.base}^{{tree}}", "-m", "old base")

    def test_a_closed_flow_with_an_old_base_builds_from_gate_json_on_the_reviewed_head(self) -> None:
        old = self.old_commit()
        self.worker()
        self.review(1, commit=self.base)  # the closed flow's review, of its own old head
        self.gate(head=self.base, base=old)  # the closed flow's gate step, on its old head and base
        self.flow(base=old, head=self.base)
        landed = self.squash()
        self.refused(landed, "squash: landed^1 is not change.base")  # the open flow is the evidence, as today
        self.gate(event=False)  # the lead's gate on the reviewed head, base = landed^1: gate.json only
        self.steps.pop()
        self.review(2, flow=False)
        self.review(3, flow=False)
        self.flow(base=old, head=self.base, status="closed", closed=self.CLOSED)
        body = self.build(landed)
        self.assertEqual((body["change"]["base"], body["change"]["landed_parent"]), (self.base, self.base))
        self.assertEqual((body["gate"]["head"], body["gate"]["base"], body["gate"]["network"]),
                         (self.reviewed, body["change"]["base"], "none"))
        self.assertEqual([(r["run"], r["source"], r["counts"]) for r in body["reviews"]["rounds"]],
                         [(f"{TASK}.r1", "run", False), (f"{TASK}.r2", "run", True), (f"{TASK}.r3", "run", True)])
        self.assertEqual(body["reviews"]["approved"], 2)
        self.assertEqual([r["run"] for r in body["runs"]], [TASK, f"{TASK}.r1", f"{TASK}.r2", f"{TASK}.r3"])

    def test_a_closed_flow_with_gate_json_on_another_head_is_refused_as_without_a_flow(self) -> None:
        self.worker()
        result = self.gate()  # a genuine flow gate step on the reviewed head, its event bound to it
        self.review(1)
        self.review(2)
        self.flow()
        self.gate_json({**result, "head": self.base})
        landed = self.squash()
        self.build(landed)  # open: the flow's step and its event hold the gate, as today
        self.flow(status="closed", closed=self.CLOSED)
        self.refused(landed, "no green gate on the reviewed head (no flow gate step, and gate.json is not one)")
        self.gate_json(None)  # no gate.json: no base either, as without a flow
        self.refused(landed, "change.base must be a full commit id")

    def test_a_closed_flow_with_gate_json_of_another_base_is_refused(self) -> None:
        old = self.old_commit()
        self.worker()
        result = self.gate()
        self.review(1)
        self.review(2)
        self.flow(status="closed", closed=self.CLOSED)
        landed = self.squash()
        self.build(landed)
        self.gate_json({**result, "base": old})  # gate.json on the reviewed head, its base not landed^1
        self.refused(landed, "squash: landed^1 is not change.base")
        self.refused(self.reviewed, "fast-forward: change.base is not an ancestor of the reviewed commit")


class RoundsTest(Records):
    def rounds(self) -> None:
        self.worker()
        self.gate()

    def test_a_stale_approve_does_not_count(self) -> None:
        self.rounds()
        self.review(1)
        self.review(2, typed=self.base[:12])
        self.flow()
        self.refused(self.squash(), "1 counting approvals of the reviewed head; class security requires 2")

    def test_a_review_of_another_head_does_not_count(self) -> None:
        self.rounds()
        self.review(1)
        self.review(2, commit=self.base)
        self.flow()
        self.refused(self.squash(), "1 counting approvals")

    def test_a_forged_approve_in_state_json_does_not_count(self) -> None:
        self.rounds()
        self.review(1)
        self.review(2, word="CHANGES", typed="")
        self.steps[-1]["verdict"] = "approve"  # the hand edit; the run's own output.log says CHANGES
        self.flow()
        self.refused(self.squash(), "1 counting approvals")

    def test_a_reused_stage_folder_is_no_evidence(self) -> None:
        self.rounds()
        self.review(1)
        self.review(2)
        self.flow()
        run = self.team / "env" / "review" / "tasks" / f"{TASK}.r2" / "run.json"
        run.write_text(json.dumps({**json.loads(run.read_text()), "commit": self.base}))
        self.refused(self.squash(), "1 counting approvals")

    def test_a_copied_review_step_is_not_a_second_approval(self) -> None:
        self.rounds()
        self.review(1)
        self.steps.append(copy.deepcopy(self.steps[-1]))  # the hand edit: one run, two steps
        self.flow()
        self.refused(self.squash(), f"flow step {TASK}.r1 repeats a review run")

    def test_an_approve_without_its_event_does_not_count(self) -> None:
        self.rounds()
        self.review(1)
        self.review(2, event=False)
        self.flow()
        self.refused(self.squash(), "1 counting approvals")

    def test_a_round_outside_the_flow_counts_from_its_event(self) -> None:
        self.rounds()
        self.review(1)
        self.flow()
        self.review(2, flow=False)
        body = self.build(self.squash())
        rounds = body["reviews"]["rounds"]
        self.assertEqual([(r["run"], r["index"], r["source"], r["counts"]) for r in rounds],
                         [(f"{TASK}.r1", 1, "flow", True), (f"{TASK}.r2", 2, "run", True)])
        self.assertEqual((rounds[1]["cli"], rounds[1]["vendor"], rounds[1]["head"]),
                         ("codex", "openai", self.reviewed))
        self.assertEqual(body["runs"][-1]["run"], f"{TASK}.r2")

    def test_a_stage_outside_the_flow_with_another_commit_is_refused_as_evidence(self) -> None:
        self.rounds()
        self.review(1)
        self.flow()
        self.review(2, flow=False)
        self.event(f"{TASK}.r2", "review", self.base)  # a later event whose ref is not the stage's commit
        self.refused(self.squash(), "refused as evidence")

    def test_need_prints_the_reviews_of_the_class(self) -> None:
        self.flow()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(attest.cmd_receipt(self.ini, ["need", TASK]), 0)
        self.assertEqual(out.getvalue(), "reviews 2\n")


class SovereignTest(Records):
    def flag(self, worker: dict = None, review: dict = None, network: str = "none") -> dict:
        self.worker(**(worker or {}))
        self.gate(network=network)
        self.review(1, **(review or {}))
        self.review(2)
        self.flow()
        return self.build(self.squash())["flags"]

    def test_only_private_pairs_with_gate_network_none_give_the_flag(self) -> None:
        self.assertEqual(self.flag(), {"sovereign": True})

    def test_a_bridge_run_gives_no_flag(self) -> None:
        self.assertEqual(self.flag(worker={"lines": None, "spec": BRIDGE}), {})

    def test_a_bridge_run_edited_to_claim_a_proxy_log_gives_no_flag(self) -> None:
        # The hand edit: the bridge worker's step claims the egress of a private proxy run (a sha256, no host).
        self.worker(lines=None, spec=BRIDGE)
        self.gate()
        self.review(1)
        self.review(2)
        self.steps[0]["egress"] = copy.deepcopy(self.steps[2]["egress"])
        self.flow()
        body = self.build(self.squash())
        self.assertEqual(body["runs"][0]["egress"], {"mode": "unknown", "log": "unknown", "hosts": [], "private": 0,
                                                     "refused": 0})
        self.assertEqual(body["flags"], {})

    def test_a_proxy_log_claim_without_its_run_gives_no_flag(self) -> None:
        self.worker()
        self.gate()
        self.review(1)
        self.review(2)
        self.flow()
        log = self.team / "env" / "review" / "tasks" / f"{TASK}.r1" / "egress.log"
        log.write_text(log.read_text() + PUBLIC[0] + "\n")  # the stage no longer holds what the step claims
        self.assertEqual(self.build(self.squash())["flags"], {})
        log.unlink()
        self.assertEqual(self.build(self.squash())["flags"], {})

    def test_a_run_without_a_log_gives_no_flag(self) -> None:
        self.assertEqual(self.flag(review={"lines": None}), {})

    def test_an_incomplete_log_gives_no_flag(self) -> None:
        masked = [proxy("***.example.com", "443", "allowed", "ok")]
        self.assertEqual(self.flag(worker={"lines": masked}), {})

    def test_an_allowed_public_host_gives_no_flag(self) -> None:
        self.assertEqual(self.flag(review={"lines": PUBLIC}), {})

    def test_a_gate_on_network_bridge_gives_no_flag(self) -> None:
        self.assertEqual(self.flag(network="bridge"), {})


class OldStateTest(Records):
    def test_a_flow_recorded_before_r21_builds_a_valid_receipt_without_the_flag(self) -> None:
        self.happy()
        old = copy.deepcopy(self.steps)
        old[0]["egress"]["log"] = True
        old[0]["tier"] = "mid→strong"
        old[2]["egress"]["log"] = False
        del old[3]["egress"]["log"]
        for key in ("code", "command_sha256"):
            del old[1][key]
        self.steps[:] = old
        self.flow()
        body = self.build(self.squash())
        self.assertEqual([r["egress"]["log"] for r in body["runs"]], ["unknown"] * 3)
        self.assertEqual(body["runs"][0]["tier"], "mid->strong")
        self.assertEqual((body["gate"]["code"], body["gate"]["command_sha256"]), (0, "unknown"))
        self.assertEqual(body["flags"], {})


class CommandTest(Records):
    def team_cli(self, *args: str) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if not k.startswith("WOUF_")}
        return subprocess.run([sys.executable, str(TEAM), *args], capture_output=True, text=True, timeout=120,
                              env={**env, "WOUF_TEAM_DIR": str(self.team)}, cwd=self.root)

    def test_receipt_is_a_registered_command_and_team_help_lists_it(self) -> None:
        self.assertIs(attest.COMMANDS["receipt"], attest.do_receipt)
        done = self.team_cli("help")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("team attest make TASK --reviewed SHA --landed SHA", done.stdout)
        self.assertIn("team attest need TASK", done.stdout)

    def test_make_dry_run_prints_the_canonical_body_and_need_the_reviews(self) -> None:
        self.happy()
        landed = self.squash()
        args = ("receipt", "make", TASK, "--reviewed", self.reviewed, "--landed", landed, "--repo-name", "wouf")
        done = self.team_cli(*args)
        self.assertEqual((done.returncode, done.stdout), (1, ""))  # R3b signs: without a key it stops
        self.assertIn("set [federation] signing_key", done.stderr)
        self.assertFalse((self.team / "receipts" / f"{landed}.json").exists())
        done = self.team_cli(*args, "--dry-run")
        self.assertEqual(done.returncode, 0, done.stderr)
        body = json.loads(done.stdout)
        receipt.check_receipt(body)
        self.assertEqual(done.stdout, receipt.canonical(body).decode() + "\n")
        done = self.team_cli("receipt", "make", TASK, "--reviewed", self.base, "--landed", landed, "--dry-run")
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertEqual(len(done.stderr.splitlines()), 1)
        self.assertIn(f"attestation {TASK}: refused:", done.stderr)
        done = self.team_cli("receipt", "need", TASK)
        self.assertEqual((done.returncode, done.stdout), (0, "reviews 2\n"))


if __name__ == "__main__":
    unittest.main()

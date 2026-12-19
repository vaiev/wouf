"""`team flow TASK --sync` (T-32): main is taken into a flow's branch by a merge (never a rebase), the flow's base moves
to that main commit with one lead `flow.sync` event, the next gate runs on that base, and a squash of the reviewed
head on that main attests. attest reads the moved base only where the lead's flow.sync event holds it; a base moved
by hand, a sync event of another actor or of another base, and a gate of the old base for a head after the sync stay
refused. A real git repository in a temporary project; no network, no real key (a throwaway one, made here)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from test_receipt import keypair, public
from test_receipt_build import CONFIG, TASK, Records, ini_of

from teamlib import core, flow, flowend, state  # noqa: E402,F401  (flowend: the sync step, as bin/team loads it)
from support import isolate_wouf_env  # noqa: E402

TEAM = Path(__file__).resolve().parents[1] / ".agents" / "bin" / "team"
BRANCH = f"werkstatt/{TASK}"
# The gate runs for real on this computer: host mode, a gate command that passes.
SYNC_CONFIG = CONFIG.replace("mode = container", "mode = host").replace("gate = scripts/pre-gate.sh", "gate = true")
NO_SYNC = "no lead flow.sync event"
NO_STATE = "state.json holds no flow"


def setUpModule() -> None:
    isolate_wouf_env()


@unittest.skipUnless(shutil.which("git"), "needs git")
class SyncTest(Records):
    """A ready security flow on werkstatt/T-9 (worker, green gate, two approvals of its head), then main moves on."""

    def setUp(self) -> None:
        super().setUp()
        (self.team / "config.ini").write_text(SYNC_CONFIG)
        self.ini = ini_of(SYNC_CONFIG)
        self.git("config", "user.name", "Test Lead")
        self.git("config", "user.email", "lead@example.invalid")
        (self.folder / "brief.md").write_text("Task: T-9\nClass: security\nPaths: a.txt\nObjective: x\n")
        self.git("branch", BRANCH, self.reviewed)
        self.worker()
        self.gate()
        self.review(1)
        self.review(2)
        self.flow()
        self.main = self.commit({"b.txt": "main moved\n"}, "main moved on")

    # ------------------------------------------------------------ helpers

    def team_cli(self, *args: str, code: int = 0) -> subprocess.CompletedProcess:
        done = subprocess.run([sys.executable, str(TEAM), *args], capture_output=True, text=True, timeout=120,
                              env=dict(os.environ))
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done

    def rev(self, ref: str) -> str:
        return self.git("rev-parse", ref)

    def state(self) -> dict:
        return json.loads((self.folder / "state.json").read_text())

    def save(self, flow_state: dict) -> None:
        (self.folder / "state.json").write_text(json.dumps(flow_state))

    def events(self) -> list:
        lines = []
        for path in sorted((self.team / "events").glob("*.jsonl")):
            lines += [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        return lines

    def syncs(self) -> list:
        return [(e["actor"], e["task"], e["data"]) for e in self.events() if e["kind"] == "flow.sync"]

    def sync_event(self, actor: str, new: str, merge: str, old: str | None = None) -> None:
        data = {"task": TASK, "old": old or self.base, "new": new, "merge": merge}
        state.store().event_append("flow.sync", actor, TASK, data)

    def opts(self) -> dict:
        return flow.class_options(self.ini, "security")

    def next_gate(self) -> dict:
        """The flow's next step after the sync, run as team flow runs it: the real team gate on this computer."""
        current = self.state()
        act = flow.flow_next(current, self.opts(), {}, core.now())
        self.assertEqual(act, {"do": "gate"})
        calls, real = [], subprocess.run

        def spy(argv, **kwargs):
            calls.append(list(argv))
            return real(argv, **kwargs)

        with mock.patch.object(flow.subprocess, "run", spy):
            step = flow.flow_step(self.ini, current, act, self.folder, self.opts())
        self.gate_argv = next(argv for argv in calls if "gate" in argv)
        current["steps"].append(step)
        self.save(current)
        return step

    def hand_merge(self) -> str:
        """main merged into the flow's branch by hand (git merge, no --sync)."""
        self.git("checkout", "-q", BRANCH)
        self.git("merge", "-q", "--no-ff", "--no-edit", "main")
        self.git("checkout", "-q", "main")
        return self.rev(BRANCH)

    def reviewed_after(self, merge: str, first: int = 3) -> None:
        """Two approving reviews of merge, as the flow records them, and the flow ready on it."""
        current = self.state()
        self.steps = current["steps"]
        self.review(first, commit=merge)
        self.review(first + 1, commit=merge)
        self.save({**current, "steps": self.steps, "status": "ready", "head": merge})

    # ------------------------------------------------------------ the command

    def test_sync_merges_main_into_the_flow_branch_and_moves_the_base(self) -> None:
        before = len(self.events())
        self.team_cli("flow", TASK, "--sync")
        merge = self.rev(BRANCH)
        self.assertNotIn(merge, (self.reviewed, self.main))
        self.assertEqual(self.git("rev-list", "--parents", "-n", "1", merge).split()[1:], [self.reviewed, self.main])
        self.git("merge-base", "--is-ancestor", self.reviewed, merge)  # no rebase, no force: the old head stays
        self.assertEqual(self.git("show", f"{merge}:a.txt"), "two")
        self.assertEqual(self.git("show", f"{merge}:b.txt"), "main moved")
        self.assertEqual(self.state()["base"], self.main)
        self.assertEqual(self.rev("main"), self.main)
        events = self.events()
        self.assertEqual(len(events), before + 1)
        self.assertEqual(self.syncs(), [("lead", TASK, {"task": TASK, "old": self.base, "new": self.main,
                                                        "merge": merge})])
        self.assertEqual(events[-1]["kind"], "flow.sync")
        # The project's own checkout is untouched, and no temporary worktree is left behind.
        self.assertEqual(self.git("symbolic-ref", "HEAD"), "refs/heads/main")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.git("worktree", "list", "--porcelain").count("worktree "), 1)
        status = self.team_cli("flow", TASK, "--status", code=3)
        self.assertIn(f"base {self.main}", status.stdout)

    def test_the_next_gate_runs_with_the_synced_base(self) -> None:
        self.team_cli("flow", TASK, "--sync")
        merge = self.rev(BRANCH)
        step = self.next_gate()
        self.assertEqual(self.gate_argv[self.gate_argv.index("--base") + 1], self.main)
        self.assertEqual((step["outcome"], step["head"], step["base"]), ("green", merge, self.main))
        gate_json = json.loads((self.team / "env" / "gate" / TASK / "gate.json").read_text())
        self.assertEqual((gate_json["head"], gate_json["base"], gate_json["state"]), (merge, self.main, "green"))
        gates = [e["data"] for e in self.events() if e["kind"] == "flow.step" and e["data"].get("kind") == "gate"]
        self.assertEqual(gates[-1], {"kind": "gate", "status": "green", "head": merge, "base": self.main})

    @unittest.skipUnless(shutil.which("ssh-keygen"), "needs OpenSSH's ssh-keygen (8.7 or newer) for -Y sign")
    def test_a_synced_flow_squashed_on_that_main_attests_and_verifies(self) -> None:
        self.team_cli("flow", TASK, "--sync")
        merge = self.rev(BRANCH)
        self.next_gate()
        self.reviewed_after(merge)
        landed = self.squash(parent=self.main, of=merge)
        key = keypair(self.root / "keys" / "attest")
        (self.team / "config.ini").write_text(SYNC_CONFIG.replace(
            "[federation]\nname = werkstatt\n", f"[federation]\nname = werkstatt\nsigning_key = {key}\n"))
        make = ["attest", "make", TASK, "--reviewed", merge, "--landed", landed, "--repo", str(self.repo),
                "--pr", "7"]
        dry = self.team_cli(*make, "--dry-run")
        body = json.loads(dry.stdout)
        change = (body.get("predicate") or body)["change"]
        self.assertEqual((change["base"], change["reviewed"], change["landed"], change["merge"]),
                         (self.main, merge, landed, "squash"))
        self.team_cli(*make)
        self.assertTrue((self.team / "receipts" / f"{landed}.json").is_file())
        signers = self.root / "signers"
        signers.write_text(f'werkstatt namespaces="wouf-receipt-v1,wouf-receipt-v2" {public(key)}\n')
        self.team_cli("attest", "verify", landed, "--repo", str(self.repo), "--signers", str(signers))

    # ------------------------------------------------------------ refused as evidence

    def test_a_flow_that_did_not_sync_is_refused_as_today(self) -> None:
        merge = self.hand_merge()
        self.gate(head=merge)  # the gate of the merged head, on the flow's start base
        self.reviewed_after(merge)
        landed = self.squash(parent=self.main, of=merge)
        self.assertEqual(self.state()["base"], self.base)
        self.refused(landed, "squash: landed^1 is not change.base", reviewed=merge)

    def test_a_hand_edited_base_in_state_json_is_refused(self) -> None:
        merge = self.hand_merge()
        self.gate(head=merge, base=self.main)  # a gate on the new main, as a gate run by hand gives it
        self.reviewed_after(merge)
        self.save({**self.state(), "base": self.main})  # the base moved by hand
        landed = self.squash(parent=self.main, of=merge)
        self.assertIn(NO_SYNC, self.refused(landed, "change.base", reviewed=merge))
        self.sync_event("worker", self.main, merge)  # a sync event another actor wrote counts for nothing
        self.assertIn(NO_SYNC, self.refused(landed, "change.base", reviewed=merge))
        other = self.git("commit-tree", f"{self.main}^{{tree}}", "-p", self.base, "-m", "another main")
        self.sync_event("lead", other, merge)  # the lead's newest sync moved the base to another commit
        self.refused(landed, "the base the lead's events hold", reviewed=merge)
        self.sync_event("lead", self.main, self.reviewed)  # its merge is no merge of that base into the head
        self.refused(landed, "the merge of the newest lead flow.sync event", reviewed=merge)

    def test_a_gate_of_the_old_base_does_not_count_for_a_head_after_the_sync(self) -> None:
        self.team_cli("flow", TASK, "--sync")
        merge = self.rev(BRANCH)
        self.gate(head=merge, base=self.base)  # a gate on the merge, but with the start base
        self.reviewed_after(merge)
        self.save({**self.state(), "base": self.base})
        landed = self.squash(parent=self.base, of=merge)
        self.refused(landed, "the base the lead's events hold", reviewed=merge)

    def lead_closed(self, actor: str = "lead") -> None:
        """The event team flow TASK --close writes (here by actor)."""
        state.store().event_append("flow.step", actor, TASK, {"kind": "end", "status": "closed"})

    def test_a_closed_object_without_a_lead_closure_does_not_bypass_the_flow_base(self) -> None:
        # Review of T-32: "closed": {} added to a ready flow made attest read gate.json instead of the flow's base.
        merge = self.hand_merge()
        self.gate(head=merge, base=self.main)  # gate.json on the hand-made merge, on the new main
        self.reviewed_after(merge)
        landed = self.squash(parent=self.main, of=merge)
        self.save({**self.state(), "closed": {}})
        self.refused(landed, NO_STATE, reviewed=merge)
        self.lead_closed("worker")  # another actor's closure counts for nothing
        self.refused(landed, NO_STATE, reviewed=merge)
        self.lead_closed()
        state.store().event_append("flow.step", "lead", TASK, {"kind": "start", "status": "running"})
        self.refused(landed, NO_STATE, reviewed=merge)  # restarted since

    def test_a_closed_object_after_a_sync_does_not_count_an_old_base_gate(self) -> None:
        self.team_cli("flow", TASK, "--sync")
        merge = self.rev(BRANCH)
        self.gate(head=merge, base=self.base)  # gate.json on the merge, but with the start base
        self.reviewed_after(merge)
        landed = self.squash(parent=self.base, of=merge)
        self.save({**self.state(), "closed": {}})
        self.refused(landed, NO_STATE, reviewed=merge)

    def test_a_flow_closed_by_the_lead_is_still_history(self) -> None:
        merge = self.hand_merge()
        self.gate(head=merge, base=self.main)
        self.reviewed_after(merge)
        landed = self.squash(parent=self.main, of=merge)
        self.save({**self.state(), "status": "blocked"})
        self.team_cli("flow", TASK, "--close", "--reason", "the lead drives it by hand")
        self.assertEqual(self.build(landed, reviewed=merge)["change"]["base"], self.main)

    # ------------------------------------------------------------ round 4: the lead's events alone (Claude, 2026-12-18)
    # state.json is never evidence of a flow's lifecycle or base; the lead's event stream is. team flow writes the
    # start base into its start event; attest takes the newest lead event of the task among start, sync and close.

    def started(self, base: str | None = None) -> None:
        """The start event team flow writes, with the base the flow starts from."""
        state.store().event_append("flow.step", "lead", TASK, {"kind": "start", "status": "running",
                                                              "base": base or self.base})

    def test_a_new_flow_writes_its_start_base_into_its_start_event(self) -> None:
        brief = self.root / "new-brief.md"
        brief.write_text("Task: T-10\nClass: security\nPaths: a.txt\nObjective: x\n")
        with mock.patch.object(flow, "flow_dir", return_value=self.root / "flows" / "T-10"), \
                mock.patch.object(flow, "bot", return_value={}), mock.patch.object(flow, "run_flow", return_value=0):
            flow.cmd_flow(self.ini, ["T-10", "--brief", str(brief), "--repo", f"{self.repo}@main"])
        starts = [(e["actor"], e["data"]) for e in self.events() if e["kind"] == "flow.step" and e["task"] == "T-10"]
        self.assertEqual(starts, [("lead", {"kind": "start", "status": "running", "base": self.main})])

    def test_a_closed_flow_edited_back_to_retry_and_synced_does_not_count_an_old_base_gate(self) -> None:
        # Codex T-32.r5: closed by the lead, state.json's status edited back to retry, synced, then an old-base gate
        # and two approvals: attest accepted the old-base squash. The newest lead event is the sync: the base is its.
        self.started()
        self.save({**self.state(), "status": "blocked"})
        self.team_cli("flow", TASK, "--close", "--reason", "closed by the lead")
        self.save({**self.state(), "status": "retry"})  # only the status edited back; the closed object stays
        self.team_cli("flow", TASK, "--sync")
        merge = self.rev(BRANCH)
        self.gate(head=merge, base=self.base, event=False)  # gate.json of the old base, no flow.step event
        self.reviewed_after(merge)
        landed = self.squash(parent=self.base, of=merge)
        self.refused(landed, "the lead's events hold", reviewed=merge)

    def test_a_hand_made_merge_with_main_as_first_parent_is_refused(self) -> None:
        # Review2 T-32.r6: a hand-edited base plus a merge with main as its first parent put the new base on the
        # reviewed head's first-parent line. With a start event, the base is the start event's, never state.json's.
        self.started()
        self.git("checkout", "-q", "-b", "main-first", "main")
        self.git("merge", "-q", "--no-ff", "--no-edit", BRANCH)  # main is the merge's first parent
        merge = self.rev("HEAD")
        self.git("checkout", "-q", "main")
        self.git("branch", "-f", BRANCH, merge)
        self.gate(head=merge, base=self.main)
        self.reviewed_after(merge)
        self.save({**self.state(), "base": self.main})
        landed = self.squash(parent=self.main, of=merge)
        self.refused(landed, "the lead's events hold", reviewed=merge)

    def test_a_flow_with_a_start_event_attests_on_that_base_and_a_reopened_close_is_refused(self) -> None:
        self.started()
        landed = self.squash(parent=self.base, of=self.reviewed)
        self.assertEqual(self.build(landed)["change"]["base"], self.base)
        state.store().event_append("flow.step", "lead", TASK, {"kind": "end", "status": "blocked"})
        self.assertEqual(self.build(landed)["change"]["base"], self.base, "a blocked end is no close and no start")
        self.lead_closed()  # the lead closed it; state.json says it is still open (edited by hand)
        self.refused(landed, "the lead's events closed the flow")

    # ------------------------------------------------------------ round 5 (Claude, 2026-12-18): status and closed too

    def test_a_closed_status_while_the_lead_holds_the_flow_open_is_refused(self) -> None:
        # Codex T-32r7 (1): an open start event and state.json's status edited to closed (no closed object) passed.
        self.started()
        landed = self.squash(parent=self.base, of=self.reviewed)
        self.save({**self.state(), "status": "closed"})
        self.refused(landed, "the lead's events hold an open flow")

    def test_a_kept_closed_object_with_a_status_edited_back_is_refused(self) -> None:
        # Codex T-32r7 (1): the lead closed the flow, then state.json's status was edited to retry with the closed
        # object kept: it passed. While the events hold the flow closed, any status but closed refuses.
        self.started()
        landed = self.squash(parent=self.base, of=self.reviewed)
        self.save({**self.state(), "status": "blocked"})
        self.team_cli("flow", TASK, "--close", "--reason", "closed by the lead")
        self.assertEqual(self.build(landed)["change"]["base"], self.base, "closed and shown closed: history")
        for status in ("retry", "ready", "running"):
            with self.subTest(status=status):
                self.save({**self.state(), "status": status})  # the closed object stays
                self.refused(landed, "the lead's events closed the flow")

    def test_a_new_flow_whose_start_event_is_not_stored_does_not_start(self) -> None:
        # Review2 T-32r8: the start event is stored before state.json, as record_sync does; not stored, no flow.
        brief = self.root / "new-brief.md"
        brief.write_text("Task: T-10\nClass: security\nPaths: a.txt\nObjective: x\n")
        folder = self.root / "flows" / "T-10"
        broken = mock.Mock()
        broken.event_append.side_effect = OSError("the store cannot be written")
        with mock.patch.object(flow, "flow_dir", return_value=folder), \
                mock.patch.object(flow, "bot", return_value={}), \
                mock.patch.object(flow, "run_flow", return_value=0) as runs, \
                mock.patch.object(state, "store", return_value=broken), \
                contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit):
            flow.cmd_flow(self.ini, ["T-10", "--brief", str(brief), "--repo", f"{self.repo}@main"])
        self.assertIn("start event", err.getvalue())
        self.assertFalse((folder / "state.json").exists(), "no state.json without its start event")
        runs.assert_not_called()
        self.assertEqual([e for e in self.events() if e["task"] == "T-10"], [])

    def without_state(self, landed: str, merge: str) -> None:
        """Review of T-32 (r3): state.json replaced by {} or removed while the lead's events hold the open flow made
        attest build from gate.json alone. Either is refused as evidence, never read as no flow."""
        state.store().event_append("task.created", "lead", TASK, {"title": "Sync", "class": "security"})
        for emptied in (True, False):
            with self.subTest(state_json="{}" if emptied else "removed"):
                if emptied:
                    self.save({})
                else:
                    (self.folder / "state.json").unlink(missing_ok=True)
                # The flow's repository named as attest make takes it (--repo), as no state.json names it now.
                self.refused(landed, NO_STATE, reviewed=merge, **{"--repo": str(self.repo)})

    def test_an_emptied_or_removed_state_json_after_a_hand_merge_is_refused(self) -> None:
        merge = self.hand_merge()
        self.gate(head=merge, base=self.main)  # gate.json on the hand-made merge, on the new main
        self.reviewed_after(merge)
        landed = self.squash(parent=self.main, of=merge)
        self.without_state(landed, merge)

    def test_an_emptied_or_removed_state_json_after_a_sync_does_not_count_an_old_base_gate(self) -> None:
        self.team_cli("flow", TASK, "--sync")
        merge = self.rev(BRANCH)
        self.gate(head=merge, base=self.base)  # gate.json on the merge, but with the start base
        self.reviewed_after(merge)
        landed = self.squash(parent=self.base, of=merge)
        self.without_state(landed, merge)

    # ------------------------------------------------------------ refusals of --sync

    def unchanged(self, done: subprocess.CompletedProcess, before: tuple) -> None:
        self.assertEqual((self.rev(BRANCH), (self.folder / "state.json").read_bytes(), self.syncs()), before)
        self.assertEqual(self.git("symbolic-ref", "HEAD"), "refs/heads/main")
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.git("worktree", "list", "--porcelain").count("worktree "), 1)
        self.assertFalse((self.folder / "flow.lock").exists())
        self.assertEqual(len(done.stderr.strip().splitlines()) + len(done.stdout.strip().splitlines()), 1,
                         done.stdout + done.stderr)

    def snapshot(self) -> tuple:
        return self.rev(BRANCH), (self.folder / "state.json").read_bytes(), self.syncs()

    def test_sync_refuses_a_conflict_a_running_flow_and_a_closed_flow(self) -> None:
        self.commit({"a.txt": "main's own line\n"}, "main changes a.txt too")
        before = self.snapshot()
        done = self.team_cli("flow", TASK, "--sync", code=2)
        self.assertIn("a.txt", done.stderr)
        self.assertIn("conflict", done.stderr)
        for content in ("main's own line", "two"):
            self.assertNotIn(content, done.stdout + done.stderr)
        self.unchanged(done, before)
        self.git("update-ref", "refs/heads/main", self.main)  # main back to the commit without the conflict
        self.git("checkout", "-q", "-f", "main")
        ready = self.state()
        for status, code, word in (("running", 2, "running"), ("question", 2, "answer"), ("answered", 2, "answer")):
            with self.subTest(status=status):
                self.save({**ready, "status": status})
                before = self.snapshot()
                done = self.team_cli("flow", TASK, "--sync", code=code)
                self.assertIn(word, done.stderr)
                self.unchanged(done, before)
        with self.subTest("a live worker of an old status"):
            self.save({**ready, "pid": os.getpid()})
            before = self.snapshot()
            self.unchanged(self.team_cli("flow", TASK, "--sync", code=2), before)
        with self.subTest("a live lock"):
            self.save(ready)
            (self.folder / "flow.lock").write_text(json.dumps({"pid": os.getpid()}))
            before = self.snapshot()
            done = self.team_cli("flow", TASK, "--sync", code=2)
            self.assertIn("running", done.stderr)
            (self.folder / "flow.lock").unlink()
            self.unchanged(done, before)
        with self.subTest("closed"):
            closed = {"at": "2026-12-17T10:00:00+00:00", "reason": "landed elsewhere", "from": "ready"}
            self.save({**ready, "status": "closed", "closed": closed})
            before = self.snapshot()
            done = self.team_cli("flow", TASK, "--sync", code=6)
            self.assertIn("closed", done.stdout + done.stderr)
            self.unchanged(done, before)
        with self.subTest("a flow of team batch"):
            self.save({**ready, "batch": True})
            before = self.snapshot()
            self.assertIn("batch", self.team_cli("flow", TASK, "--sync", code=2).stderr)
            self.assertEqual(self.snapshot(), before)
        with self.subTest("other options"):
            self.save(ready)
            before = self.snapshot()
            self.assertIn("--sync", self.team_cli("flow", TASK, "--sync", "--retry", code=2).stderr)
            self.assertEqual(self.snapshot(), before)

    def test_sync_refuses_a_base_that_is_no_full_commit_id(self) -> None:
        # Review of T-32: a sync from base "bad" wrote an event attest dropped; the old base came back by hand.
        for bad in ("bad", self.base[:12], self.base.upper(), None):
            with self.subTest(base=bad):
                self.save({**self.state(), "base": bad})
                before = self.snapshot()
                done = self.team_cli("flow", TASK, "--sync", code=2)
                self.assertIn("40", done.stderr)
                self.unchanged(done, before)
        self.assertEqual(self.syncs(), [])

    def test_sync_that_cannot_store_its_event_changes_nothing(self) -> None:
        # Review of T-32: an unwritable event store left the branch merged and the base moved without a flow.sync.
        lock = self.team / "env" / ".state.lock"
        lock.unlink(missing_ok=True)
        lock.mkdir(parents=True)
        before = self.snapshot()
        done = self.team_cli("flow", TASK, "--sync", code=2)
        self.assertIn("flow.sync event was not stored", done.stderr)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.state()["base"], self.base)
        self.assertEqual(self.git("worktree", "list", "--porcelain").count("worktree "), 1)
        self.assertFalse((self.folder / "flow.lock").exists())
        lock.rmdir()
        merge = self.git("rev-list", "-n", "1", "--all", "--merges")
        self.assertEqual(merge, "")  # no ref holds a merge of main: no head an old-base gate could attest

    def test_sync_refuses_a_main_that_is_in_the_branch_already(self) -> None:
        self.team_cli("flow", TASK, "--sync")
        before = self.snapshot()
        done = self.team_cli("flow", TASK, "--sync", code=2)
        self.assertIn("nothing to take in", done.stderr)
        self.unchanged(done, before)


if __name__ == "__main__":
    unittest.main()

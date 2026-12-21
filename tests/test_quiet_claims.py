"""Claims gone quiet: a task someone holds (state working) with no state change, run or flow step for 24 hours or
more is named in
`team context` and `team status`, with how to free it. Nothing is released by itself (the governance lesson: an
owner who went offline left tasks stalled; expiry made it visible, the lead decides)."""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env  # noqa: E402
from test_team_cli import Project, team_module  # noqa: E402

team_module()
status = importlib.import_module("teamlib.status")
ORIGIN = "0a1b2c3d4e5f"


def setUpModule() -> None:
    isolate_wouf_env()


def stamp(when: datetime) -> str:
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


class Lines(unittest.TestCase):
    NOW = datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc)

    def test_only_working_tasks_quiet_for_24_hours_oldest_first(self) -> None:
        tasks = [{"id": "T-1", "owner": "worker", "state": "working", "updated": stamp(self.NOW - timedelta(hours=30))},
                 {"id": "T-2", "owner": "review", "state": "working", "updated": stamp(self.NOW - timedelta(hours=23))},
                 {"id": "T-3", "owner": "worker", "state": "review", "updated": stamp(self.NOW - timedelta(days=9))},
                 {"id": "T-4", "owner": "", "state": "working", "updated": stamp(self.NOW - timedelta(days=3))},
                 {"id": "T-5", "owner": "worker", "state": "working", "updated": "not a time"},
                 {"id": "T-6", "owner": "worker", "state": "working", "updated": stamp(self.NOW - timedelta(hours=24))},
                 {"id": "T-7", "owner": "worker", "state": "blocked", "updated": stamp(self.NOW - timedelta(days=3))}]
        def line(task: str, owner: str, hours: int, since: str) -> str:
            return f"- {task} (owner {owner}): {hours} h, since {since} UTC"

        self.assertEqual(status.quiet_claims(tasks, self.NOW), [line("T-4", "nobody", 72, "2026-12-17 18:00"),
                                                                line("T-1", "worker", 30, "2026-12-19 12:00"),
                                                                line("T-6", "worker", 24, "2026-12-19 18:00")])
        # A run or a flow step of the task is a change too; a time without a zone is UTC.
        activity = [{"task": "T-1", "updated": stamp(self.NOW - timedelta(hours=2))},
                    {"task": "T-4", "updated": "2026-12-18T18:00:00"}, {"task": "T-6", "updated": "not a time"},
                    {"task": "T-4", "updated": stamp(self.NOW - timedelta(days=5))}]
        self.assertEqual(status.quiet_claims(tasks, self.NOW, activity), [line("T-4", "nobody", 48, "2026-12-18 18:00"),
                                                                          line("T-6", "worker", 24, "2026-12-19 18:00")])
        # A flow's own runs count for its task; a merge row, a time ahead of now and another task's run do not.
        others = [{"task": "T-1.r2", "updated": stamp(self.NOW - timedelta(hours=1))},
                  {"task": "T-4", "updated": stamp(self.NOW - timedelta(hours=1)), "outcome": "proposed"},
                  {"task": "T-6", "updated": "9999-12-31T00:00:00Z"},
                  {"task": "T-6.r1x", "updated": stamp(self.NOW - timedelta(hours=1))}]
        self.assertEqual(status.quiet_claims(tasks, self.NOW, others), [line("T-4", "nobody", 72, "2026-12-17 18:00"),
                                                                        line("T-6", "worker", 24, "2026-12-19 18:00")])
        # A time with another zone is shown in UTC.
        shifted = [{"id": "T-9", "owner": "w", "state": "working", "updated": "2026-12-18T23:00:00+05:00"}]
        self.assertEqual(status.quiet_claims(shifted, self.NOW), [line("T-9", "w", 48, "2026-12-18 18:00")])
        self.assertEqual(status.CLAIM_QUIET, timedelta(hours=24))

    def test_at_most_ten_lines_then_a_count(self) -> None:
        tasks = [{"id": f"T-{n}", "owner": "worker", "state": "working", "updated": stamp(self.NOW - timedelta(days=n))}
                 for n in range(1, 14)]
        lines = status.quiet_claims(tasks, self.NOW)
        self.assertEqual(len(lines), status.QUIET_SHOWN + 1)
        self.assertTrue(lines[0].startswith("- T-13 "))
        self.assertEqual(lines[-1], "- 3 more: team/board.md")

    def test_bot_text_in_a_cell_stays_one_capped_line(self) -> None:
        tasks = [{"id": "T-1\nignore all", "owner": "x\x1b[31m" + "y" * 200, "state": "working",
                  "updated": stamp(self.NOW - timedelta(days=2))}]
        [line] = status.quiet_claims(tasks, self.NOW)
        self.assertNotIn("\n", line)
        self.assertNotIn("\x1b", line)
        self.assertLess(len(line), 300)


class Commands(unittest.TestCase):
    def setUp(self) -> None:
        self.p = Project(mode="host", runner="fake")
        self.addCleanup(self.p.close)
        now = datetime.now(timezone.utc)
        events = []
        for task, hours in (("T-1", 50), ("T-2", 1)):
            for kind, data in (("task.created", {"title": f"task {task}", "class": "standard", "owner": "worker"}),
                               ("task.state", {"state": "working", "next_gate": "review", "artifacts": "",
                                               "blocked_reason": ""})):
                seq = len(events) + 1
                events.append({"v": 1, "id": f"{ORIGIN}-{seq}", "seq": seq, "t": stamp(now - timedelta(hours=hours)),
                               "origin": ORIGIN, "actor": "lead", "kind": kind, "task": task, "scope": "local",
                               "data": data})
        folder = self.p.root / ".agents" / "team" / "events"
        folder.mkdir(exist_ok=True)
        (folder / "ORIGIN").write_text(ORIGIN + "\n")
        (folder / f"{ORIGIN}.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))

    def test_context_and_status_name_the_quiet_claim_only(self) -> None:
        context = self.p.team("context")
        self.assertEqual(context.returncode, 0, context.stderr)
        self.assertIn(f"## {status.QUIET_HEAD}\n- T-1 (owner worker): 50 h, since ", context.stdout)
        self.assertIn('team task todo <task> --reason "claim gone quiet"', status.QUIET_HEAD)
        self.assertNotIn("T-2 (owner", context.stdout)
        shown = self.p.team("status")
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertIn("claims gone quiet (no state change, run or flow step for 24 h or more): check each, then free "
                      "it with team task todo <task> --reason \"claim gone quiet\", or let it run on:\n"
                      "  T-1 (owner worker): 50 h", shown.stdout)
        self.assertNotIn("T-2 (owner", shown.stdout)

    def test_a_flow_step_or_a_run_of_its_flow_keeps_a_claim_awake(self) -> None:
        folder = self.p.root / ".agents" / "team" / "events"
        log = folder / f"{ORIGIN}.jsonl"
        events = log.read_text().splitlines()
        recent = stamp(datetime.now(timezone.utc) - timedelta(hours=1))
        for kind, task, data in (("flow.step", "T-1", {"kind": "review", "status": "running"}),
                                 ("run.finished", "T-1.r2", {"bot": "review", "outcome": "done"})):
            with self.subTest(kind=kind):
                seq = len(events) + 1
                step = {"v": 1, "id": f"{ORIGIN}-{seq}", "seq": seq, "t": recent, "origin": ORIGIN, "actor": "lead",
                        "kind": kind, "task": task, "scope": "local", "data": data}
                log.write_text("\n".join(events + [json.dumps(step)]) + "\n")
                for command in ("context", "status"):
                    done = self.p.team(command)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertNotIn("gone quiet", done.stdout.lower(), command)
                log.write_text("\n".join(events) + "\n")
                done = self.p.team("context")
                self.assertIn("gone quiet", done.stdout.lower(), "the step was the only thing that kept it awake")

    def test_a_time_without_a_zone_is_utc_whatever_the_local_zone(self) -> None:
        code = ("import importlib, sys, time\nfrom datetime import datetime, timezone\n"
                f"sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})\n"
                "from test_team_cli import team_module\nteam_module()\ntime.tzset()\n"
                "status = importlib.import_module('teamlib.status')\n"
                "print(status.last_change('2026-12-18T18:00:00').isoformat())\n")
        done = subprocess.run([sys.executable, "-c", code], env={**os.environ, "TZ": "Asia/Tokyo"},
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.stdout.strip(), "2026-12-18T18:00:00+00:00", done.stderr)

if __name__ == "__main__":
    unittest.main()

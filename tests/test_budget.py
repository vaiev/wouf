"""Token caps per run and per day (T-0027): [budget] in config.ini. Over the day's cap a run is not started (skipped,
the flow waits like a limit until the next UTC midnight); a run past per_run is marked over-budget and its flow
waits for the lead. Without [budget] nothing changes. Runs go through a fake engine."""

from __future__ import annotations

import contextlib
import functools
import io
import json
import sys
import tempfile
import time
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import isolate_wouf_env, wouf_env  # noqa: E402
from test_engine_calls import FAKE_ENGINE, MARKER  # noqa: E402
from test_flow_parts import team_module as flow_module  # noqa: E402
from test_team_cli import KEY, Project  # noqa: E402

BIN = Path(__file__).resolve().parents[1] / ".agents" / "bin"
sys.path.insert(0, str(BIN))
from teamlib import engine  # noqa: E402
from teamlib import stats  # noqa: E402

SIGN = '    print("WOUF Worker · T-1 · ready-for-review")\n'
# The fake engine's container prints the run's numbers as the usage step would, when the test gives them.
USAGE_ENGINE = FAKE_ENGINE.replace(SIGN, SIGN + '    if (state / "usage").exists():\n'
                                   '        print((state / "usage").read_text().strip())\n')
NOW = "2026-10-25T08:00:00+00:00"


def receipt(when: datetime, signal: str, cost: str, task: str = "T-9") -> str:
    return json.dumps({"t": when.isoformat(timespec="milliseconds"), "who": "lead", "task": task, "outcome": "done",
                       "signal": signal, "ref": "", "cost": cost}) + "\n"


def clock() -> datetime:
    """The test's "now" (UTC): today(), every midnight and day the tests compute, and the guard read this one."""
    return datetime.now(timezone.utc)


def today(**delta) -> datetime:
    start = clock().replace(hour=0, minute=0, second=0, microsecond=0)
    return start + timedelta(minutes=1, **delta)


def next_midnight() -> datetime:
    return clock().replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)


class DayTestCase(unittest.TestCase):
    """For a one_utc_day test, unittest's setUp is a no-op: the guard calls the real one inside its retry."""

    def run(self, result=None):
        if not getattr(getattr(self, self._testMethodName, None), "one_utc_day", False):
            return super().run(result)
        own = self.__dict__.get("setUp")
        self.day_set_up, self.setUp = self.setUp, lambda: None
        try:
            return super().run(result)
        finally:
            if own is None:
                del self.setUp
            else:
                self.setUp = own


def one_utc_day(body):
    """A test that reads "today" on both sides: in the test, by clock(), and in the run, by its own (real) clock,
    in a subprocess too. The UTC day is noted before setUp and after the body; when it changed, the attempt counts
    for nothing whatever its outcome, a failing setUp included: cleanups run, setUp runs again and the body runs
    again, once, its outcome as is. A failure within one UTC day is raised as is."""

    @functools.wraps(body)
    def guarded(self: DayTestCase) -> None:
        set_up = getattr(self, "day_set_up", None)
        if set_up is None:
            raise TypeError(f"{type(self).__name__} is not a DayTestCase: setUp is outside the guard")
        before, set_up_done = clock().date(), False
        try:
            set_up()
            set_up_done = True
            body(self)
        except Exception:
            if clock().date() == before:
                raise
        else:
            if clock().date() == before:
                return
        if set_up_done:
            self.tearDown()
        self.doCleanups()
        set_up()
        body(self)

    guarded.one_utc_day = True
    return guarded


def setUpModule() -> None:
    # No test of this module sees a WOUF_* of the caller; a test's own wouf_env(...) adds what it sets.
    isolate_wouf_env()


class TokensTodayTest(DayTestCase):
    """The day's sum from the lead's receipts: today's (UTC) only, per bot by the signal's first word."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.team = Path(tmp.name)
        (self.team / "logs").mkdir()
        env = wouf_env(WOUF_TEAM_DIR=str(self.team))
        env.start()
        self.addCleanup(env.stop)

    @one_utc_day
    def test_today_per_bot_and_all(self) -> None:
        (self.team / "logs" / "lead.jsonl").write_text(
            receipt(today(), "worker returned, branch wouf/T-9", "tokens=10/20/30/40")
            + receipt(today(), "review returned", "tokens=1/1/1/1")
            + receipt(today(), "worker via claude exit 1, see output.log", "tokens=unknown")
            + receipt(today(), "worker via claude strong default (container)", "")
            + receipt(today(days=-1), "worker returned", "tokens=1000/0/0/0")
            + "not json\n" + json.dumps(["a list"]) + "\n"
            + receipt(today(), "worker returned", "tokens=1/2/3/99999999999999"))
        self.assertEqual(engine.tokens_today(), 104)
        self.assertEqual(engine.tokens_today("worker"), 100)
        self.assertEqual(engine.tokens_today("review"), 4)
        self.assertEqual(engine.tokens_today("decide"), 0)

    def test_no_receipts_is_zero(self) -> None:
        self.assertEqual(engine.tokens_today(), 0)

    def test_the_per_run_mark(self) -> None:
        self.assertEqual(engine.over_run({"per_run": 100}, "50/50/0/1"), "101/100")
        self.assertIsNone(engine.over_run({"per_run": 100}, "50/50/0/0"), "at the cap is not past it")
        self.assertIsNone(engine.over_run({"per_run": 100}, "unknown"))
        self.assertIsNone(engine.over_run({"per_run": None}, "500/0/0/0"))
        self.assertEqual(engine.budget_mark("worker returned, branch b", "101/100"),
                         "worker over-budget 101/100 tokens, returned, branch b")
        self.assertEqual(engine.budget_mark("worker returned", None), "worker returned")

    def test_a_cap_that_is_not_a_number_is_refused(self) -> None:
        ini = engine.configparser.ConfigParser(interpolation=None)
        ini.read_string("[budget]\nper_day = 1000\nper_run =\nper_day.worker = 500\n")
        self.assertEqual(engine.budget_caps(ini), {"per_day": 1000, "per_day.worker": 500}, "empty is no cap")
        self.assertEqual(engine.budget_caps(engine.configparser.ConfigParser(interpolation=None)), {})
        for bad in ("per_day = 5k", "per_run = -1", "per_day.review = 1e6"):
            ini = engine.configparser.ConfigParser(interpolation=None)
            ini.read_string(f"[budget]\n{bad}\n")
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
                engine.budget_caps(ini)
            self.assertIn("a number of tokens", err.getvalue())


class BudgetRunTest(DayTestCase):
    """team run through a fake engine, with today's receipts written first."""

    def setUp(self) -> None:
        self.p = Project(mode="container", engine_name="fakeengine", runner="alpha")
        self.addCleanup(self.p.close)
        self.p.store_secret("ALPHA_KEY", MARKER)
        # The runner's CLI is claude: the run's numbers are read from its output.
        self.p.set("host_command = alpha-cli --safe", "host_command = claude --safe")
        self.state = Path(self.p.tmp.name) / "engine"
        self.state.mkdir()
        fake = self.p.bin / "fakeengine"
        fake.write_text(USAGE_ENGINE.format(python=sys.executable, state=str(self.state)))
        fake.chmod(0o755)
        self.team = self.p.root / ".agents" / "team"
        self.stage = self.team / "env" / "worker" / "tasks" / "T-1"
        (self.team / "logs").mkdir(exist_ok=True)

    def budget(self, text: str) -> None:
        self.p.config.write_text(self.p.config.read_text() + f"\n[budget]\n{text}\n")

    def spent(self, *rows: tuple) -> None:
        with (self.team / "logs" / "lead.jsonl").open("a") as log:
            for signal, cost in rows:
                log.write(receipt(today(), signal, cost))

    def run_worker(self):
        return self.p.team("run", "worker", "T-1", "--brief", str(self.p.brief), "--repo")

    def result(self) -> dict:
        return json.loads((self.stage / "result.json").read_text())

    def receipts(self) -> list:
        return [json.loads(line) for line in (self.team / "logs" / "lead.jsonl").read_text().splitlines()]

    def wait_receipt(self, **expected) -> dict:
        """Wait for this run's final receipt, including an in-progress JSONL write."""
        expected = {"task": "T-1", **expected}
        deadline = time.monotonic() + 10
        last = None
        while True:
            try:
                last = self.receipts()[-1]
            except (FileNotFoundError, IndexError, json.JSONDecodeError):
                pass  # The receipt may not exist yet or may still be getting written.
            if last is not None and all(last.get(key) == value for key, value in expected.items()):
                return last
            if time.monotonic() >= deadline:
                self.fail(f"Timed out waiting for receipt {expected!r}; last receipt: {last!r}")
            time.sleep(.05)

    def started(self) -> bool:
        calls = self.state / "calls.jsonl"
        return calls.exists() and any(json.loads(c)["argv"][0] == "start" for c in calls.read_text().splitlines())

    def assert_skipped(self, done, why: str) -> None:
        self.assertEqual(done.returncode, 4, done.stdout + done.stderr)
        self.assertFalse(self.started(), "the bot was not started")
        result = self.result()
        self.assertEqual((result["state"], result["error"]), ("skipped", why))
        self.assertEqual(result["until"], next_midnight().isoformat(timespec="seconds"))
        self.assertIn(why, done.stderr)
        shown = self.p.team("result", "worker", "T-1")
        self.assertEqual(shown.returncode, 4, shown.stdout + shown.stderr)
        self.assertIn(f"skipped T-1: {why}", shown.stderr)
        last = self.wait_receipt(outcome="limited")
        self.assertEqual((last["outcome"], last["cost"]), ("limited", ""), "no numbers: it is no run")
        self.assertIn(why, last["signal"])
        self.assertFalse((self.stage / "run.lock").exists())

    def test_no_budget_section_changes_nothing(self) -> None:
        (self.state / "usage").write_text("wouf-usage tokens=900000/0/0/1 skipped=0")
        self.spent(("worker returned", "tokens=9000000/0/0/0"))
        done = self.run_worker()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.result()["state"], "done")
        self.assertIsNone(self.result()["over_budget"])
        self.assertEqual(self.wait_receipt(signal="worker returned")["signal"], "worker returned")
        self.assertNotIn("budget", done.stdout + done.stderr)

    @one_utc_day
    def test_under_per_day_the_run_starts(self) -> None:
        self.budget("per_day = 1000")
        self.spent(("review returned", "tokens=100/200/300/399"))
        done = self.run_worker()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(self.started())
        self.assertEqual(self.result()["state"], "done")

    @one_utc_day
    def test_at_per_day_the_run_is_skipped(self) -> None:
        self.budget("per_day = 1000")
        self.spent(("review returned", "tokens=100/200/300/400"))
        self.assert_skipped(self.run_worker(), "over budget: 1000/1000 tokens today")

    @one_utc_day
    def test_over_per_day_the_run_is_skipped(self) -> None:
        self.budget("per_day = 1000")
        self.spent(("review returned", "tokens=100/200/300/400"), ("worker returned", "tokens=1/0/0/0"))
        self.assert_skipped(self.run_worker(), "over budget: 1001/1000 tokens today")

    @one_utc_day
    def test_yesterday_does_not_count(self) -> None:
        self.budget("per_day = 1000")
        with (self.team / "logs" / "lead.jsonl").open("a") as log:
            log.write(receipt(today(days=-1), "worker returned", "tokens=5000/0/0/0"))
        self.assertEqual(self.run_worker().returncode, 0)
        self.assertEqual(self.result()["state"], "done")

    @one_utc_day
    def test_a_bots_own_cap(self) -> None:
        self.budget("per_day = 100000\nper_day.worker = 500")
        self.spent(("review returned", "tokens=9000/0/0/0"))
        done = self.run_worker()
        self.assertEqual(done.returncode, 0, "another bot's tokens do not count against the worker's own cap")
        self.spent(("worker returned", "tokens=500/0/0/0"))
        (self.state / "calls.jsonl").unlink()
        self.assert_skipped(self.run_worker(), "over budget: 500/500 tokens today")

    def test_a_cap_that_is_not_a_number_stops_before_the_lock(self) -> None:
        self.budget("per_day = 1000\nper_day.review = lots")
        done = self.run_worker()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("[budget] per_day.review = lots: a number of tokens", done.stderr)
        self.assertFalse(self.started(), "the bot was not started")
        self.assertFalse((self.stage / "run.lock").exists(), "no stale lock")
        self.assertFalse((self.stage / "result.json").exists(), "no run was recorded")
        self.p.set("per_day.review = lots", "per_day.review = 5")
        self.assertEqual(self.run_worker().returncode, 0, "fixed, the next run starts at once")

    def test_per_run_marks_the_receipt_and_the_result(self) -> None:
        self.budget("per_run = 1000")
        (self.state / "usage").write_text("wouf-usage tokens=400/500/50/60 skipped=0")
        done = self.run_worker()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        result = self.result()
        self.assertEqual((result["state"], result["over_budget"]), ("done", "1010/1000"), "marked, not cut off")
        last = self.wait_receipt(signal="worker over-budget 1010/1000 tokens, returned")
        self.assertEqual(last["signal"], "worker over-budget 1010/1000 tokens, returned")
        self.assertEqual(last["cost"], "tokens=400/500/50/60")
        self.assertIn("over-budget: 1010/1000 tokens in this run", done.stderr)
        self.assertIn("over-budget", self.p.team("result", "worker", "T-1").stderr)
        # team stats still reads the bot from the marked receipt.
        self.assertEqual(stats_bots(self.team), [("worker", "T-1", 1010)])

    def test_at_per_run_no_mark(self) -> None:
        self.budget("per_run = 1010")
        (self.state / "usage").write_text("wouf-usage tokens=400/500/50/60 skipped=0")
        self.assertEqual(self.run_worker().returncode, 0)
        self.assertIsNone(self.result()["over_budget"])
        last = self.wait_receipt(signal="worker returned")
        self.assertEqual(last["signal"], "worker returned")


def stats_bots(team: Path) -> list:
    with wouf_env(WOUF_TEAM_DIR=str(team)):
        return stats.bot_runs(None)


class BudgetFlowTest(unittest.TestCase):
    """The flow: a skipped step waits like a limit until its reset, without a fallback; an over-budget step blocks."""

    def setUp(self) -> None:
        self.team = flow_module()
        self.opts = {"bot": "worker", "runner": None, "tier": "strong", "model": None, "effort": "medium",
                     "reviews": 1, "review_runners": [], "scout": False}

    def next(self, steps: list, at: str = NOW) -> dict:
        return self.team.flow_next({"steps": steps}, self.opts, {"claude": "codex"}, at)

    def test_a_skipped_step_waits_until_midnight_without_a_fallback(self) -> None:
        skipped = {"kind": "worker", "bot": "worker", "outcome": "skipped", "runner": "claude",
                   "until": "2026-10-26T00:00:00+00:00", "why": "over budget: 10/10 tokens today"}
        self.assertEqual(self.next([skipped]), {"end": "limited", "until": "2026-10-26T00:00:00+00:00",
                                                "why": "over budget: 10/10 tokens today"})
        # After the reset it runs again, on its own runner; once.
        self.assertEqual(self.next([skipped], "2026-10-26T00:00:01+00:00"), {"do": "worker"})

    def test_a_skipped_review_waits_too(self) -> None:
        steps = [{"kind": "worker", "outcome": "done", "status": "ready", "head": "h"},
                 {"kind": "gate", "outcome": "green", "head": "h"},
                 {"kind": "review", "index": 1, "outcome": "skipped", "until": "2026-10-26T00:00:00+00:00"}]
        self.assertEqual(self.next(steps)["end"], "limited")
        self.assertEqual(self.next(steps, "2026-10-27T00:00:00+00:00"), {"do": "review", "index": 1})

    def test_a_skipped_scout_does_not_hold_the_worker(self) -> None:
        self.assertEqual(self.next([{"kind": "scout", "outcome": "skipped", "until": "2026-10-26T00:00:00+00:00"}]),
                         {"do": "worker"})

    def test_per_run_blocks_the_flow(self) -> None:
        steps = [{"kind": "worker", "outcome": "done", "status": "ready", "head": "h", "over_budget": "1010/1000"}]
        self.assertEqual(self.next(steps), {"end": "blocked", "why": "over the per-run budget"})
        steps = [{**steps[0], "over_budget": None}, {"kind": "gate", "outcome": "green", "head": "h"}]
        self.assertEqual(self.next(steps)["do"], "review")
        steps.append({"kind": "review", "index": 1, "outcome": "done", "verdict": "approve", "head": "h",
                      "over_budget": "5/1"})
        self.assertEqual(self.next(steps), {"end": "blocked", "why": "over the per-run budget"})

    def test_the_step_takes_the_mark_and_the_reason_from_the_result(self) -> None:
        with tempfile.TemporaryDirectory() as folder, wouf_env(WOUF_TEAM_DIR=folder):
            module = self.team
            module.record = lambda *a, **k: None
            module.subprocess = type("NoRun", (), {"run": staticmethod(lambda *a, **k: None), "STDOUT": None})
            module.flow_brief = lambda *a: Path(folder) / "brief.md"
            module.head_of = lambda flow: "h"
            module.bot = lambda member: {"id": member, "name": "Worker"}
            stage = module.stage_of("worker", "T-1")
            stage.mkdir(parents=True)
            (stage / "run.json").write_text(json.dumps({"runner": "claude", "tier": "strong"}))
            ini = module.configparser.ConfigParser(interpolation=None)
            flow = {"task": "T-1", "steps": [], "repo": folder, "base": "b", "branch": "wouf/T-1", "class": "standard"}
            for result, expected in (
                    ({"state": "done", "over_budget": "1010/1000"}, {"over_budget": "1010/1000"}),
                    ({"state": "skipped", "until": "2026-10-26T00:00:00+00:00", "error": "over budget: 1/1 tokens today"},
                     {"why": "over budget: 1/1 tokens today", "until": "2026-10-26T00:00:00+00:00"})):
                (stage / "result.json").write_text(json.dumps(result))
                step = module.flow_step(ini, flow, {"do": "worker"}, Path(folder), {**self.opts, "bot": "worker"})
                for key, value in expected.items():
                    self.assertEqual(step[key], value)
                self.assertEqual(step["outcome"], result["state"])


class BudgetFlowEndToEndTest(DayTestCase):
    """team flow in host mode: over the day's budget the worker is not started and the flow ends limited."""

    @one_utc_day
    def test_the_flow_ends_limited_until_midnight(self) -> None:
        p = Project(mode="host", runner="fake")
        self.addCleanup(p.close)
        team = p.root / ".agents" / "team"
        (team / "env" / "worker").mkdir(parents=True)
        (team / "env" / "worker" / "fake-cli.sh").write_text("echo ran > out/ran.txt\n")
        p.store_secret("ALPHA_KEY", KEY)
        p.config.write_text(p.config.read_text() + "\n[budget]\nper_day = 10\n")
        (team / "logs").mkdir(exist_ok=True)
        (team / "logs" / "lead.jsonl").write_text(receipt(today(), "review returned", "tokens=5/5/0/0"))
        p.brief.write_text("Task: T-3\nClass: analysis\nObjective: x\n")
        done = p.team("flow", "T-3", "--brief", str(p.brief), "--repo", str(p.root))
        self.assertEqual(done.returncode, 4, done.stdout + done.stderr)
        state = json.loads((team / "flows" / "T-3" / "state.json").read_text())
        self.assertEqual((state["status"], state["until"]), ("limited", next_midnight().isoformat(timespec="seconds")))
        self.assertEqual(state["why"], "over budget: 10/10 tokens today")
        self.assertEqual([st["outcome"] for st in state["steps"]], ["skipped"], "one step, no fallback, no loop")
        self.assertFalse((team / "env" / "worker" / "tasks" / "T-3" / "out" / "ran.txt").exists())


class BudgetStatsTest(DayTestCase):
    """team stats: today's tokens against the caps, only when a cap is set."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.team, self.transcripts = root / "team", root / "transcripts"
        for folder in (self.team / "logs", self.transcripts, root / "events"):
            folder.mkdir(parents=True)
        env = wouf_env(WOUF_TEAM_DIR=str(self.team), WOUF_EVENTS_DIR=str(root / "events"))
        env.start()
        self.addCleanup(env.stop)
        (self.team / "logs" / "lead.jsonl").write_text(
            receipt(today(), "worker returned", "tokens=100/0/0/0")
            + receipt(today(), "review returned", "tokens=20/0/0/0")
            + receipt(today(days=-1), "worker returned", "tokens=5000/0/0/0"))

    def stats(self, *args: str) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(stats.cmd_stats(["--transcripts", str(self.transcripts), *args]), 0)
        return out.getvalue()

    @one_utc_day
    def test_today_against_the_caps(self) -> None:
        (self.team / "config.ini").write_text("[budget]\nper_run = 50\nper_day = 1000\nper_day.worker = 300\n")
        budget = json.loads(self.stats("--json"))["budget"]
        day = clock().date().isoformat()
        self.assertEqual(budget, {"day": day, "per_day": {"used": 120, "cap": 1000},
                                  "per_day.worker": {"used": 100, "cap": 300}, "per_run": 50})
        text = self.stats()
        self.assertIn(f"Budget today ({day} UTC), per_day: 120 of 1000 tokens", text)
        self.assertIn(f"Budget today ({day} UTC), per_day.worker: 100 of 300 tokens", text)
        self.assertIn("Budget per run: 50 tokens", text)

    def test_no_caps_no_lines(self) -> None:
        self.assertNotIn("budget", json.loads(self.stats("--json")))
        (self.team / "config.ini").write_text("[budget]\nper_run =\nper_day =\n")
        self.assertNotIn("budget", json.loads(self.stats("--json")))
        self.assertNotIn("Budget", self.stats())


class BeforeMidnight:
    """A clock for the test side: 23:59:59 UTC of the day before until `moved`, then the real time."""

    def __init__(self) -> None:
        self.moved = False
        self.then = (datetime.now(timezone.utc) - timedelta(days=1)).replace(hour=23, minute=59, second=59,
                                                                             microsecond=0)

    def __call__(self) -> datetime:
        return datetime.now(timezone.utc) if self.moved else self.then


class Rollover:
    """A clock that reads no real time: 23:59:59 UTC of the day before `day` until `moved`, then 00:00:01 of `day`."""

    def __init__(self, day: datetime) -> None:
        self.moved = False
        self.after = day.astimezone(timezone.utc).replace(hour=0, minute=0, second=1, microsecond=0)
        self.then = self.after - timedelta(seconds=2)

    def __call__(self) -> datetime:
        return self.after if self.moved else self.then


def counting_clock(now) -> type:
    """A stand-in for engine's datetime whose now() is `now()`; fromisoformat and the rest are datetime's."""

    class Counting(datetime):
        @classmethod
        def now(cls, tz=None) -> datetime:
            return now().astimezone(tz) if tz else now().replace(tzinfo=None)

    return Counting


class MidnightGuardTest(DayTestCase):
    """The tests that read "today" on both sides: written before 00:00 UTC and counted after, the receipts are
    yesterday's for the run. An attempt that crosses midnight counts for nothing and runs again from a fresh setUp;
    a failure within one UTC day is raised as is. The run uses the real clock, the test side BeforeMidnight."""

    NAME = "test_over_per_day_the_run_is_skipped"

    def across_midnight(self, case: BudgetRunTest) -> contextlib.AbstractContextManager:
        """Count the case's setUps and runs; its receipts are written at 23:59:59 of the day before, and the test
        side's clock is the real one from its first run on (the 2026-12-14 flake)."""
        fake = BeforeMidnight()
        set_up, run_worker = case.setUp, case.run_worker
        case.projects, case.runs = [], 0

        def counted_set_up() -> None:
            if case.projects:
                case.first_gone = not Path(case.projects[0].tmp.name).exists()
            set_up()
            case.projects.append(case.p)

        def moved_run_worker():
            fake.moved = True
            case.runs += 1
            return run_worker()

        case.setUp, case.run_worker = counted_set_up, moved_run_worker
        return mock.patch.object(sys.modules[__name__], "clock", fake)

    def test_across_midnight_the_unguarded_body_fails(self) -> None:
        case = BudgetRunTest(self.NAME)
        body = getattr(BudgetRunTest, self.NAME)
        body = getattr(body, "__wrapped__", body)
        with self.across_midnight(case):
            case.setUp()
            try:
                with self.assertRaises(AssertionError, msg="yesterday's receipts do not count: the run starts"):
                    body(case)
            finally:
                case.doCleanups()
        self.assertEqual(case.runs, 1)

    @one_utc_day
    def test_across_midnight_the_guarded_test_runs_again_from_a_fresh_set_up(self) -> None:
        case = BudgetRunTest(self.NAME)
        result = unittest.TestResult()
        with self.across_midnight(case):
            case.run(result)
        self.assertTrue(result.wasSuccessful(), result.failures + result.errors)
        self.assertEqual((len(case.projects), case.runs), (2, 2), "setUp and the body ran twice")
        self.assertIsNot(case.projects[0], case.projects[1])
        self.assertTrue(case.first_gone, "the first attempt's cleanups ran before the second setUp")

    @staticmethod
    def passing_case(fake: Rollover, move: bool) -> tuple[DayTestCase, list[str]]:
        """A guarded body that passes; it logs each setUp, body run and cleanup, and moves `fake` one day if told."""
        log: list[str] = []

        class Passing(DayTestCase):
            def setUp(self) -> None:
                log.append("setUp")
                self.addCleanup(log.append, "cleanup")

            @one_utc_day
            def test_passes(self) -> None:
                log.append("body")
                fake.moved = fake.moved or move

        return Passing("test_passes"), log

    def test_a_pass_across_midnight_runs_again_from_a_fresh_set_up(self) -> None:
        fake = Rollover(datetime.fromisoformat(NOW))
        case, log = self.passing_case(fake, move=True)
        result = unittest.TestResult()
        with mock.patch.object(sys.modules[__name__], "clock", fake):
            case.run(result)
        self.assertTrue(result.wasSuccessful(), result.failures + result.errors)
        self.assertEqual((log.count("setUp"), log.count("body")), (2, 2), "setUp and the body ran twice")
        self.assertEqual(log, ["setUp", "body", "cleanup", "setUp", "body", "cleanup"])

    def test_a_pass_within_one_day_runs_once(self) -> None:
        fake = Rollover(datetime.fromisoformat(NOW))
        case, log = self.passing_case(fake, move=False)
        result = unittest.TestResult()
        with mock.patch.object(sys.modules[__name__], "clock", fake):
            case.run(result)
        self.assertTrue(result.wasSuccessful(), result.failures + result.errors)
        self.assertEqual((log.count("setUp"), log.count("body")), (1, 1), "no second attempt")
        self.assertEqual(log, ["setUp", "body", "cleanup"])

    def test_a_failure_within_one_day_is_raised_as_is(self) -> None:
        case = TokensTodayTest("test_today_per_bot_and_all")
        set_up, case.set_ups = case.setUp, 0

        def counted_set_up() -> None:
            case.set_ups += 1
            set_up()

        case.setUp = counted_set_up
        result = unittest.TestResult()
        now = datetime.now(timezone.utc)
        with mock.patch.object(sys.modules[__name__], "clock", lambda: now), \
                mock.patch.object(engine, "tokens_today", return_value=0) as counted:
            case.run(result)
        self.assertEqual((len(result.failures), result.errors), (1, []), result.failures + result.errors)
        self.assertIn("0 != 104", result.failures[0][1])
        self.assertEqual((case.set_ups, counted.call_count), (1, 1), "no second attempt")

    def test_a_set_up_that_fails_across_midnight_runs_again(self) -> None:
        """setUp is inside the retry: an attempt whose setUp fails while the UTC date moves counts for nothing."""
        case = TokensTodayTest("test_today_per_bot_and_all")
        # Both sides read the same controlled clock, on a day that is not the real one: the retry runs wholly on
        # that day, whatever the real time does meanwhile (a side reading the real clock would count 0 != 104).
        fake, set_up, case.set_ups, case.teams = Rollover(datetime.fromisoformat(NOW)), case.setUp, 0, []

        def failing_once_set_up() -> None:
            case.set_ups += 1
            if case.teams:
                case.first_gone = not case.teams[0].exists()
            set_up()
            case.teams.append(case.team)
            if not fake.moved:
                fake.moved = True
                raise OSError("the first setUp fails across midnight")

        case.setUp = failing_once_set_up
        result = unittest.TestResult()
        with mock.patch.object(sys.modules[__name__], "clock", fake), \
                mock.patch.object(engine, "datetime", counting_clock(fake)):
            case.run(result)
        self.assertTrue(result.wasSuccessful(), result.failures + result.errors)
        self.assertEqual(case.set_ups, 2, "setUp ran again")
        self.assertTrue(case.first_gone, "the first attempt's cleanups ran before the second setUp")

    def test_a_set_up_that_fails_within_one_day_is_raised_as_is(self) -> None:
        case = TokensTodayTest("test_today_per_bot_and_all")
        set_up, case.set_ups = case.setUp, 0

        def failing_set_up() -> None:
            case.set_ups += 1
            set_up()
            raise OSError("setUp fails")

        case.setUp = failing_set_up
        result = unittest.TestResult()
        now = datetime.now(timezone.utc)
        with mock.patch.object(sys.modules[__name__], "clock", lambda: now):
            case.run(result)
        self.assertEqual((result.failures, len(result.errors)), ([], 1), result.failures + result.errors)
        self.assertIn("OSError: setUp fails", result.errors[0][1])
        self.assertEqual(case.set_ups, 1, "no second attempt")


if __name__ == "__main__":
    unittest.main()

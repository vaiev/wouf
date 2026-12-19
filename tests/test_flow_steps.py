"""A class's steps table (P03): `steps` and `rounds` in [class.<name>], and flow_next walking the table."""

from __future__ import annotations

import configparser
import importlib
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from support import isolate_wouf_env, wouf_env
from test_flow_parts import HEAD, NOW, SOURCE, gate, review, run, team_module

TABLES = {"mechanical": "worker gate review", "standard": "worker gate review",
          "complex": "scout worker gate review", "security": "scout worker gate review*2", "decision": "worker",
          "analysis": "worker", "plan": "scout worker"}
OLD = {"mechanical": (1, False), "standard": (1, False), "complex": (1, True), "security": (2, True),
       "decision": (0, False), "analysis": (0, False), "plan": (0, True)}


def table(text: str) -> list:
    steps = []
    for token in text.split():
        kind, _, count = token.partition("*")
        steps.append({"kind": kind, "count": int(count or 1)})
    return steps


def setUpModule() -> None:
    # No test of this module sees a WOUF_* of the caller; a test's own wouf_env(...) adds what it sets.
    isolate_wouf_env()


def ini_of(text: str = "") -> configparser.ConfigParser:
    ini = configparser.ConfigParser(interpolation=None)
    ini.read_string(text)
    return ini


class ClassStepsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.team = team_module()

    def options(self, text: str, name: str = "standard") -> dict:
        return self.team.class_options(ini_of(text), name)

    def refused(self, steps: str) -> str:
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(SystemExit):
            self.options(f"[class.docs]\ntier = strong\nsteps = {steps}\n", "docs")
        return err.getvalue()

    def test_every_built_in_class_has_its_table_and_keeps_reviews_and_scout(self) -> None:
        self.assertEqual({name: d["steps"] for name, d in self.team.CLASS_DEFAULTS.items()}, TABLES)
        for name in TABLES:
            with self.subTest(name=name):
                opts = self.team.class_options(ini_of(), name)
                self.assertEqual(opts["steps"], table(TABLES[name]))
                self.assertEqual((opts["reviews"], opts["scout"]), OLD[name])
                self.assertEqual(opts["rounds"], self.team.FLOW_ROUNDS)
        self.assertEqual(self.team.FLOW_ROUNDS, 2)

    def test_reviews_2_and_steps_review_2_are_the_same(self) -> None:
        by_reviews = self.options("[class.standard]\nreviews = 2\n")
        self.assertEqual(by_reviews, self.options("[class.standard]\nsteps = worker gate review*2\n"))
        self.assertEqual((by_reviews["reviews"], by_reviews["steps"]), (2, table("worker gate review*2")))

    def test_the_old_keys_render_into_the_table(self) -> None:
        self.assertEqual(self.options("[class.standard]\nscout = yes\n")["steps"], table("scout worker gate review"))
        self.assertEqual(self.options("[class.complex]\nreviews = 0\n", "complex")["steps"], table("scout worker"))
        self.assertEqual(self.options("[class.security]\nscout = no\n", "security")["steps"],
                         table("worker gate review*2"))
        docs = self.options("[class.docs]\ntier = strong\n", "docs")
        self.assertEqual((docs["steps"], docs["reviews"], docs["scout"]), (table("worker gate review"), 1, False))

    def test_steps_win_over_reviews_and_scout(self) -> None:
        opts = self.options("[class.standard]\nreviews = 1\nscout = yes\nsteps = worker gate review*3\n")
        self.assertEqual((opts["steps"], opts["reviews"], opts["scout"]), (table("worker gate review*3"), 3, False))
        opts = self.options("[class.complex]\nreviews = 2\nsteps = worker\n", "complex")
        self.assertEqual((opts["steps"], opts["reviews"], opts["scout"]), (table("worker"), 0, False))

    def test_steps_ignore_invalid_reviews_and_scout(self) -> None:
        opts = self.options("[class.standard]\nreviews = 4\nscout = maybe\nsteps = worker\n")
        self.assertEqual((opts["steps"], opts["reviews"], opts["scout"]), (table("worker"), 0, False))
        opts = self.options("[class.docs]\ntier = strong\nreviews = many\nsteps = scout worker gate review\n", "docs")
        self.assertEqual((opts["steps"], opts["reviews"], opts["scout"]), (table("scout worker gate review"), 1, True))

    def test_without_steps_invalid_reviews_and_scout_are_refused(self) -> None:
        for text, message in (("reviews = 4", "[class.standard] reviews"), ("reviews = many", "[class.standard] reviews"),
                              ("scout = maybe", "[class.standard] scout")):
            err = io.StringIO()
            with self.subTest(key=text), redirect_stderr(err), self.assertRaises(SystemExit):
                self.options(f"[class.standard]\n{text}\n")
            self.assertIn(message, err.getvalue())

    def test_the_grammar_accepts_preflights_a_worker_and_a_gate_with_reviews(self) -> None:
        for text in ("worker", "research worker", "scout research worker gate review*3", "worker gate review*1"):
            with self.subTest(steps=text):
                opts = self.options(f"[class.docs]\ntier = strong\nsteps = {text}\n", "docs")
                self.assertEqual([st["kind"] for st in opts["steps"]], [t.split("*")[0] for t in text.split()])

    def test_rounds(self) -> None:
        self.assertEqual(self.options("[class.standard]\nrounds = 3\n")["rounds"], 3)
        for bad in ("0", "many", "6"):
            with self.subTest(rounds=bad), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.options(f"[class.standard]\nrounds = {bad}\n")

    def test_an_unknown_token_is_refused(self) -> None:
        self.assertIn("[class.docs] steps", self.refused("worker lint"))

    def test_two_workers_are_refused(self) -> None:
        self.assertIn("[class.docs] steps", self.refused("worker worker gate review"))

    def test_review_without_gate_is_refused(self) -> None:
        self.assertIn("[class.docs] steps", self.refused("worker review"))

    def test_gate_before_worker_is_refused(self) -> None:
        self.assertIn("[class.docs] steps", self.refused("gate worker review"))

    def test_review_4_is_refused(self) -> None:
        self.assertIn("[class.docs] steps", self.refused("worker gate review*4"))

    def test_gate_without_review_is_refused(self) -> None:
        self.assertIn("[class.docs] steps", self.refused("worker gate"))

    def test_an_empty_steps_is_refused(self) -> None:
        self.assertIn("[class.docs] steps", self.refused(""))
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(SystemExit):
            self.options("[class.standard]\nreviews = 1\nsteps =\n")
        self.assertIn("[class.standard] steps", err.getvalue())


class FlowStepsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.team = team_module()

    def opts(self, text: str) -> dict:
        return self.team.class_options(ini_of("[class.docs]\ntier = strong\n" + text), "docs")

    def next(self, steps: list, opts: dict, fallbacks: dict | None = None) -> dict | list:
        return self.team.flow_next({"steps": steps}, opts, fallbacks or {}, NOW)

    def test_three_rounds_of_changes_block_with_rounds_3(self) -> None:
        opts = self.opts("steps = worker gate review\nrounds = 3\n")
        steps = []
        for round_ in range(3):
            steps += [run("worker"), gate("green")]
            self.assertEqual(self.next(steps, opts), {"do": "review", "index": 1, "runner": None})
            steps.append(review("changes", changes=["[change] x"]))
            if round_ < 2:
                self.assertEqual(self.next(steps, opts), {"do": "worker", "after": "review"})
        self.assertEqual(self.next(steps, opts), {"end": "blocked", "why": "3 review rounds without APPROVE"})

    def test_research_then_the_worker_then_ready(self) -> None:
        opts = {**self.opts("steps = research worker\n"), "research": True}
        self.assertEqual(self.next([], opts), {"do": "research"})
        research = run("research")
        self.assertEqual(self.next([research], opts), {"do": "worker"})
        worker = run("worker", status="ready", head=None, head_before=None)
        self.assertEqual(self.next([research, worker], opts), {"end": "ready"})

    def test_a_scout_outside_the_table_is_never_scheduled(self) -> None:
        opts = {**self.team.class_options(ini_of(), "complex"), "steps": table("worker gate review"), "scout": False}
        until = "2026-10-25T09:50:00+00:00"
        histories = [[], [run("scout")], [run("scout", "failed")], [run("scout", "skipped")],
                     [run("scout", "limited", until=until)], [run("scout", "limited", until=until, group=0)],
                     [run("scout", "limited", until="2026-10-25T07:00:00+00:00")],
                     [run("scout"), run("worker")], [run("scout"), run("worker"), gate("green")]]
        for steps in histories:
            for fallbacks in ({}, {"alpha": "beta"}):
                with self.subTest(steps=[st["kind"] + ":" + st["outcome"] for st in steps], fallbacks=fallbacks):
                    nxt = self.next(steps, opts, fallbacks)
                    acts = nxt if isinstance(nxt, list) else [nxt]
                    self.assertNotIn("scout", [act.get("do") for act in acts])
        self.assertEqual(self.next([run("scout", "limited", until=until)], opts, {"alpha": "beta"}),
                         {"do": "worker"})

    def test_the_table_decides_what_follows_the_worker(self) -> None:
        opts = self.opts("steps = worker\n")
        self.assertEqual(self.next([run("worker")], opts), {"end": "ready"})
        opts = self.opts("steps = worker gate review*2\n")
        steps = [run("worker"), gate("green"), review("approve")]
        self.assertEqual(self.next(steps, {**opts, "reviews": 1})["index"], 2, "the table's review*2 wins")

    def test_flow_next_walks_the_table_with_one_handler_per_kind(self) -> None:
        self.assertTrue({"scout", "research", "worker", "gate", "review"} <= set(self.team.STEP_HANDLERS))

    def test_flow_py_stays_within_1250_lines(self) -> None:
        text = (SOURCE / "bin" / "teamlib" / "flow.py").read_text(encoding="utf-8")
        self.assertLessEqual(len(text.splitlines()), 1250)

    def test_the_docs_describe_steps_and_rounds(self) -> None:
        root = SOURCE.parent
        for path in (SOURCE / "team" / "config.ini", SOURCE / "skills" / "dispatch.md", root / "docs" / "DESIGN.md",
                     root / "CHANGELOG.md"):
            with self.subTest(path=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertIn("steps", text)
                self.assertIn("rounds", text)
                self.assertIn("review*2", text)


class RefusedImportTest(unittest.TestCase):
    """T-3: a work step whose commits did not reach the flow's branch blocks the flow; it is never ready on the old
    head, so no gate and no review judge a head the bot did not deliver."""

    BUNDLE = "/team/env/worker/tasks/T-1/out/result.bundle"
    ERROR = (f"the commits did not reach branch wouf/T-1: not a fast-forward of wouf/T-1 (the bot rewrote or "
             f"reordered its history); they are in {BUNDLE}")

    def setUp(self) -> None:
        self.team = team_module()
        self.opts = {**self.team.class_options(ini_of(), "security"), "bot": "worker"}

    def step(self, kind: str, result: dict) -> dict:
        with tempfile.TemporaryDirectory() as folder, wouf_env(WOUF_TEAM_DIR=folder):
            module = self.team
            module.record = lambda *a, **k: None
            module.subprocess = type("NoRun", (), {"run": staticmethod(lambda *a, **k: None), "STDOUT": None})
            module.flow_brief = lambda *a: Path(folder) / "brief.md"
            module.head_of = lambda flow: HEAD
            module.bot = lambda member: {"id": member, "name": member.title()}
            ini = configparser.ConfigParser(interpolation=None)
            member = module.act_member(ini, {"do": kind}, self.opts)
            stage = module.stage_of(member, "T-1")
            stage.mkdir(parents=True)
            (stage / "run.json").write_text(json.dumps({"runner": "claude", "tier": "strong"}))
            (stage / "result.json").write_text(json.dumps(result))
            sign = f"{module.display(ini, module.bot(member))} · T-1 · ready-for-review"
            (stage / "output.log").write_text(f"{sign}\nEvidence: x\nQuestions: none\nFlags: none\n")
            flow = {"task": "T-1", "steps": [], "repo": folder, "base": "b", "branch": "wouf/T-1",
                    "class": "security"}
            return module.flow_step(ini, flow, {"do": kind}, Path(folder), self.opts)

    def next(self, steps: list) -> dict | list:
        return self.team.flow_next({"steps": steps}, self.opts, {}, NOW)

    def test_a_worker_whose_commits_did_not_reach_the_branch_blocks_the_flow(self) -> None:
        step = self.step("worker", {"state": "done", "error": self.ERROR})
        self.assertEqual((step["outcome"], step["status"]), ("done", "blocked"))
        for part in ("wouf/T-1", self.BUNDLE, "not a fast-forward"):
            self.assertIn(part, step["why"])
        self.assertEqual(self.next([run("scout"), step]), {"end": "blocked", "why": step["why"]})

    def test_a_bugfixer_whose_commits_did_not_reach_the_branch_blocks_the_flow(self) -> None:
        step = self.step("bugfixer", {"state": "done", "error": self.ERROR})
        self.assertEqual((step["outcome"], step["status"]), ("done", "blocked"))
        for part in ("wouf/T-1", self.BUNDLE, "not a fast-forward"):
            self.assertIn(part, step["why"])
        history = [run("scout"), run("worker"), gate("green"), review("changes", bugs=["[bug] x"]),
                   review("approve", 2)]
        self.assertEqual(self.next(history + [step]), {"end": "blocked", "why": step["why"]})

    def test_the_why_is_masked_and_capped(self) -> None:
        key = "sk-" + "ant-api03-" + "q" * 40
        step = self.step("worker", {"state": "done", "error": self.ERROR + "; " + key + " x" * 600})
        self.assertNotIn(key, step["why"])
        self.assertLessEqual(len(step["why"]), 500)

    def test_the_status_line_shows_the_reason(self) -> None:
        step = self.step("worker", {"state": "done", "error": self.ERROR})
        flow = {"task": "T-1", "branch": "wouf/T-1", "status": "blocked", "why": self.next([step])["why"]}
        line = self.team.flow_line(flow)
        self.assertTrue(line.startswith("blocked the commits did not reach branch wouf/T-1"), line)
        self.assertIn("not a fast-forward", line)

    # T-5: any result error of a done work step blocks (decision D-2: fail closed), not a list of known texts.
    COLLECT = "the results could not be collected from the container; no partial copy was kept"
    OTHERS = "the commits of side did not reach wouf/T-1--side; they are in /team/env/worker/tasks/T-1/out/other.bundle"

    def test_a_work_step_whose_results_were_not_collected_blocks_the_flow(self) -> None:
        history = [run("scout"), run("worker"), gate("green"), review("changes", bugs=["[bug] x"]),
                   review("approve", 2)]
        for kind, before in (("worker", [run("scout")]), ("bugfixer", history)):
            for error in (self.COLLECT, self.OTHERS, self.COLLECT + "; " + self.ERROR):
                with self.subTest(kind=kind, error=error[:30]):
                    step = self.step(kind, {"state": "done", "error": error})
                    self.assertEqual((step["outcome"], step["status"]), ("done", "blocked"))
                    self.assertEqual(step["why"], self.team.bot_text(error))
                    self.assertEqual(step["head"], HEAD)
                    self.assertEqual(self.next(before + [step]), {"end": "blocked", "why": step["why"]})

    def test_any_result_error_blocks_and_its_why_is_masked_and_capped(self) -> None:
        key = "sk-" + "ant-api03-" + "q" * 40
        for error in (self.COLLECT, self.OTHERS, "a new error no list names"):
            with self.subTest(error=error[:30]):
                step = self.step("worker", {"state": "done", "error": error + "; " + key + " x" * 600})
                self.assertEqual(step["status"], "blocked")
                self.assertTrue(step["why"].startswith(error), step["why"])
                self.assertNotIn(key, step["why"])
                self.assertLessEqual(len(step["why"]), 500)

    def test_the_status_line_shows_the_collect_reason(self) -> None:
        for error in (self.COLLECT, self.OTHERS):
            with self.subTest(error=error[:30]):
                step = self.step("worker", {"state": "done", "error": error})
                flow = {"task": "T-1", "branch": "wouf/T-1", "status": "blocked", "why": self.next([step])["why"]}
                line = self.team.flow_line(flow).splitlines()[0]
                self.assertEqual(line, f"blocked {error}")

    def test_a_worker_without_an_error_stays_ready_on_the_branch_head(self) -> None:
        step = self.step("worker", {"state": "done"})
        self.assertEqual((step["status"], step["head"]), ("ready", HEAD))
        self.assertNotIn("why", step)
        self.assertEqual(self.next([run("scout"), step]), {"do": "gate"})


class AnswerTest(unittest.TestCase):
    """T-7: --answer grants the extra fix round whatever order the parallel reviews were recorded in, and an answer
    that grants nothing exits 1 with its reason, starts nothing and leaves brief.md as it was."""

    LIMIT = "2 review rounds without APPROVE"

    def setUp(self) -> None:
        sys.path.insert(0, str(SOURCE / "bin"))
        self.flow = importlib.import_module("teamlib.flow")
        importlib.import_module("teamlib.flowend")
        team = tempfile.TemporaryDirectory()
        self.addCleanup(team.cleanup)
        env = wouf_env(WOUF_TEAM_DIR=team.name)
        env.start()
        self.addCleanup(env.stop)
        self.folder = Path(team.name) / "flows" / "T-1"
        self.folder.mkdir(parents=True)
        self.started = []
        for name, stub in (("run_flow", lambda ini, task: self.started.append("run") or 0),
                           ("lead_log", lambda *a: None)):
            patcher = mock.patch.object(self.flow, name, stub)
            patcher.start()
            self.addCleanup(patcher.stop)
        popen = mock.patch.object(self.flow.subprocess, "Popen", lambda *a, **k: self.started.append("detach")
                                  or mock.Mock())
        popen.start()
        self.addCleanup(popen.stop)

    def seed(self, cls: str, status: str, steps: list, **extra) -> None:
        (self.folder / "state.json").write_text(json.dumps({"task": "T-1", "class": cls, "status": status,
                                                            "steps": steps, "branch": "wouf/T-1", **extra}))
        (self.folder / "brief.md").write_text(f"Class: {cls}\nObjective: x\n")

    def answer(self, *flags: str) -> tuple:
        out = io.StringIO()
        with redirect_stdout(out):
            code = self.flow.cmd_flow(ini_of(), ["T-1", "--answer", "ANSWERNOTE", *flags])
        return code, out.getvalue(), json.loads((self.folder / "state.json").read_text())

    def parallel(self, *last: dict) -> list:
        first = [review("changes", 1, parallel=True), review("changes", 2, parallel=True, bot="review2")]
        return [run("scout"), run("worker"), gate("green"), *first, run("worker"), gate("green"), *last]

    def test_a_round_limit_with_parallel_reviews_gets_the_extra_round_in_either_order(self) -> None:
        changes, approve = review("changes", 1, parallel=True), review("approve", 2, parallel=True, bot="review2")
        for last in ((changes, approve), (approve, changes)):
            with self.subTest(order=[st["verdict"] for st in last]):
                self.started.clear()
                self.seed("security", "blocked", self.parallel(*last), why=self.LIMIT)
                code, _, state = self.answer()
                self.assertEqual((code, state["status"], state.get("extra_round")), (0, "answered", True))
                self.assertEqual(self.started, ["run"])
                self.assertIn("ANSWERNOTE", (self.folder / "brief.md").read_text())

    def test_a_single_review_round_with_changes_still_gets_the_extra_round(self) -> None:
        steps = [run("worker"), gate("green"), review("changes"), run("worker"), gate("green"), review("changes")]
        self.seed("standard", "blocked", steps, why=self.LIMIT)
        code, _, state = self.answer()
        self.assertEqual((code, state["status"], state.get("extra_round")), (0, "answered", True))
        self.assertEqual(self.started, ["run"])

    def test_an_answer_that_grants_nothing_exits_1_says_why_and_starts_nothing(self) -> None:
        rounds = [run("worker"), gate("green"), review("changes")] * 3
        cases = {"no changes": ("standard", "blocked", [run("worker"), gate("green"), review(None), review(None)],
                                {"why": "the review gave no verdict on the head twice"}),
                 "parallel approve": ("security", "blocked", self.parallel(
                     review("approve", 1, parallel=True, head="a"), review("approve", 2, parallel=True, head="b")),
                     {"why": "the reviews approved different heads"}),
                 "ready": ("standard", "ready", [run("worker"), gate("green"), review("approve")], {"head": HEAD}),
                 "extra used": ("standard", "blocked", rounds, {"why": "3 review rounds without APPROVE",
                                                               "extra_round": True})}
        for name, (cls, status, steps, extra) in cases.items():
            for flags in ((), ("--detach",)):
                with self.subTest(case=name, flags=flags):
                    self.started.clear()
                    self.seed(cls, status, steps, **extra)
                    before = (self.folder / "state.json").read_bytes(), (self.folder / "brief.md").read_bytes()
                    code, out, _ = self.answer(*flags)
                    self.assertEqual(code, 1)
                    self.assertEqual(len(out.strip().splitlines()), 1, out)
                    self.assertIn("no round", out)
                    self.assertNotIn("runs in the background", out)
                    self.assertEqual(self.started, [])
                    after = (self.folder / "state.json").read_bytes(), (self.folder / "brief.md").read_bytes()
                    self.assertEqual(after, before)

    def test_a_work_step_with_questions_or_blocked_runs_again_with_the_answer(self) -> None:
        for kind, status, flow_status in (("worker", "questions", "question"), ("worker", "blocked", "blocked"),
                                          ("bugfixer", "blocked", "blocked")):
            with self.subTest(kind=kind, status=status):
                self.started.clear()
                self.seed("standard", flow_status, [run("worker"), run(kind, status=status)], why="which file?")
                code, _, state = self.answer()
                self.assertEqual((code, state["status"], state["steps"][-1]["status"]), (0, "answered", "answered"))
                self.assertNotIn("extra_round", state)
                self.assertEqual(self.started, ["run"])
                self.assertIn("ANSWERNOTE", (self.folder / "brief.md").read_text())


if __name__ == "__main__":
    unittest.main()

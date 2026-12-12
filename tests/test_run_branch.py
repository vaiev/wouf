"""Commits a bot made outside its task branch are kept (T-0041): other branches and a detached HEAD come back as
<result branch>--<name>, and a run whose task branch has no new commits but other branches do needs attention."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest

from test_team_cli import Project

COMMIT = "echo \"$1\" >> file.txt && git commit -q -am \"$1\"\n"


class RunBranchTest(unittest.TestCase):
    def setUp(self) -> None:
        self.p = Project(mode="host", runner="fake")
        self.addCleanup(self.p.close)
        self.worker = self.p.root / ".agents" / "team" / "env" / "worker"
        self.worker.mkdir(parents=True)

    def run_bot(self, script: str, *ref: str) -> subprocess.CompletedProcess:
        (self.worker / "fake-cli.sh").write_text(
            "#!/bin/sh\nc() {\n" + COMMIT + "}\ncd repo\n" + script + "cd ..\necho 'WOUF Worker · T-1 · ready-for-review'\n")
        return self.p.team("run", "worker", "T-1", "--brief", str(self.p.brief), "--repo", *ref)

    def result(self) -> dict:
        return json.loads((self.worker / "tasks" / "T-1" / "result.json").read_text())

    def branches(self) -> list[str]:
        return self.p.git("branch", "--list", "wouf/*", "--format=%(refname:short)").split()

    def receipt(self) -> str:
        return subprocess.run([sys.executable, str(self.p.root / ".agents" / "bin" / "log"), "task", "T-1"],
                              capture_output=True, text=True, env=self.p.env).stdout

    def test_commits_only_on_another_branch_are_kept_and_need_attention(self) -> None:
        run = self.run_bot("git checkout -q -b atlas/T-0019-15r\nc other\n")
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        result = self.result()
        self.assertEqual(result["state"], "needs-attention")
        self.assertIsNone(result["branch"])
        self.assertEqual(result["kept"], ["wouf/T-1--atlas-T-0019-15r"])
        self.assertIn("atlas/T-0019-15r", result["reason"])
        self.assertEqual(self.branches(), ["wouf/T-1--atlas-T-0019-15r"])
        self.assertEqual(self.p.git("log", "-1", "--format=%s", "wouf/T-1--atlas-T-0019-15r").strip(), "other")
        self.assertIn("wouf/T-1--atlas-T-0019-15r", run.stdout + run.stderr)
        self.assertIn("atlas/T-0019-15r", self.receipt())
        again = self.p.team("result", "worker", "T-1")
        self.assertIn("wouf/T-1--atlas-T-0019-15r", again.stdout + again.stderr)
        self.assertIn("needs attention", again.stdout + again.stderr)

    def test_commits_on_both_keep_both_and_stay_done(self) -> None:
        run = self.run_bot("c mine\ngit checkout -q -b side\nc aside\n")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        result = self.result()
        self.assertEqual((result["state"], result["branch"]), ("done", "wouf/T-1"))
        self.assertEqual(result["kept"], ["wouf/T-1--side"])
        self.assertEqual(self.branches(), ["wouf/T-1", "wouf/T-1--side"])
        self.assertEqual(self.p.git("log", "-1", "--format=%s", "wouf/T-1").strip(), "mine")
        self.assertEqual(self.p.git("log", "-1", "--format=%s", "wouf/T-1--side").strip(), "aside")
        self.assertIn("wouf/T-1--side", run.stdout + run.stderr)

    def test_commits_on_a_detached_head_are_kept(self) -> None:
        run = self.run_bot("git checkout -q --detach\nc loose\n")
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        result = self.result()
        self.assertEqual(result["state"], "needs-attention")
        self.assertEqual(result["kept"], ["wouf/T-1--detached"])
        self.assertIn("detached", result["reason"])
        self.assertEqual(self.p.git("log", "-1", "--format=%s", "wouf/T-1--detached").strip(), "loose")

    def test_commits_on_the_local_base_branch_are_kept(self) -> None:
        run = self.run_bot("git checkout -q base\nc moved\n")
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        result = self.result()
        self.assertEqual((result["state"], result["branch"]), ("needs-attention", None))
        self.assertEqual(result["kept"], ["wouf/T-1--base"])
        self.assertIn("base", result["reason"])
        self.assertEqual(self.p.git("log", "-1", "--format=%s", "wouf/T-1--base").strip(), "moved")

    def test_a_task_branch_on_a_moved_base_comes_back_whole(self) -> None:
        run = self.run_bot("git checkout -q base\nc first\ngit checkout -q -B task/T-1 base\nc second\n")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        result = self.result()
        self.assertEqual((result["state"], result["branch"]), ("done", "wouf/T-1"))
        self.assertEqual(self.p.git("log", "-2", "--format=%s", "wouf/T-1").split(), ["second", "first"])

    def test_commits_on_a_renamed_task_branch_are_kept(self) -> None:
        run = self.run_bot("git branch -m task/T-1 atlas/T-0019-15r\nc other\n")
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        result = self.result()
        self.assertEqual((result["state"], result["branch"]), ("needs-attention", None))
        self.assertEqual(result["kept"], ["wouf/T-1--atlas-T-0019-15r"])
        self.assertIn("atlas/T-0019-15r", result["reason"])
        self.assertEqual(self.p.git("log", "-1", "--format=%s", "wouf/T-1--atlas-T-0019-15r").strip(), "other")

    def test_commits_after_deleting_the_task_branch_are_kept(self) -> None:
        run = self.run_bot("git checkout -q -b side\ngit branch -D task/T-1\nc other\n")
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        result = self.result()
        self.assertEqual((result["state"], result["branch"]), ("needs-attention", None))
        self.assertEqual(result["kept"], ["wouf/T-1--side"])
        self.assertEqual(self.p.git("log", "-1", "--format=%s", "wouf/T-1--side").strip(), "other")

    def test_a_rewritten_history_leaves_the_branch_and_names_the_cause(self) -> None:
        # T-3: the bot rewrote its history; the import is refused and says why, the branch is never forced.
        first = self.run_bot("c one\nc two\n")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        refs = self.p.git("for-each-ref", "--format=%(refname) %(objectname)")
        before = self.p.git("rev-parse", "wouf/T-1").strip()
        run = self.run_bot("git reset -q --hard HEAD~1\nc rewritten\n", "wouf/T-1")
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        result = self.result()
        self.assertEqual((result["state"], result["branch"]), ("done", None))
        bundle = self.worker / "tasks" / "T-1" / "out" / "result.bundle"
        self.assertIn("the commits did not reach branch wouf/T-1: not a fast-forward of wouf/T-1", result["error"])
        self.assertIn(str(bundle), result["error"])
        self.assertTrue(bundle.is_file(), "the bundle is kept")
        self.assertEqual(self.p.git("rev-parse", "wouf/T-1").strip(), before, "the branch stays where it was")
        self.assertEqual(self.p.git("for-each-ref", "--format=%(refname) %(objectname)"), refs, "no ref is added")
        self.assertIn("not a fast-forward", run.stdout + run.stderr)

    def test_a_refused_import_keeps_other_branches_out_of_the_repository(self) -> None:
        # T-3b: a refused task import also leaves other.bundle unimported; both bundles stay, no ref is added.
        first = self.run_bot("c one\nc two\n")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        refs = self.p.git("for-each-ref", "--format=%(refname) %(objectname)")
        run = self.run_bot("git reset -q --hard HEAD~1\nc rewritten\ngit checkout -q -b side\nc aside\n", "wouf/T-1")
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        result = self.result()
        self.assertEqual((result["branch"], result["kept"]), (None, []))
        self.assertIn("not a fast-forward of wouf/T-1", result["error"])
        out = self.worker / "tasks" / "T-1" / "out"
        self.assertTrue((out / "result.bundle").is_file(), "the task bundle is kept")
        self.assertTrue((out / "other.bundle").is_file(), "the side bundle is kept")
        self.assertEqual(self.p.git("for-each-ref", "--format=%(refname) %(objectname)"), refs, "no ref is added")

    def test_a_refused_import_adds_no_tag_from_the_bundle(self) -> None:
        # T-3c: the bot's own bundle carries its rewritten task branch and a tag on that head (without refs/wouf/start
        # the sandbox's bundle step fails, so this bundle stays); the refused import must not store the tag.
        first = self.run_bot("c one\nc two\n")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        refs = self.p.git("for-each-ref", "--format=%(refname) %(objectname)")
        run = self.run_bot("git reset -q --hard HEAD~1\nc rewritten\ngit tag v9.9\n"
                           "git bundle create ../out/result.bundle task/T-1 --tags >/dev/null 2>&1\n"
                           "git update-ref -d refs/wouf/start\n", "wouf/T-1")
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        result = self.result()
        bundle = self.worker / "tasks" / "T-1" / "out" / "result.bundle"
        heads = subprocess.run(["git", "bundle", "list-heads", str(bundle)], capture_output=True, text=True).stdout
        self.assertIn("refs/tags/v9.9", heads, "the bundle carries the tag")
        self.assertIn("the commits did not reach branch wouf/T-1: not a fast-forward of wouf/T-1", result["error"])
        self.assertIn(str(bundle), result["error"])
        self.assertTrue(bundle.is_file(), "the bundle is kept")
        self.assertEqual(self.p.git("for-each-ref", "--format=%(refname) %(objectname)"), refs, "no ref is added")

    def test_a_successful_import_adds_no_tag_from_the_bundle(self) -> None:
        # T-5: the bot's own bundle carries its task branch and a lightweight and an annotated tag on its head (without
        # refs/wouf/start the sandbox's bundle step fails, so this bundle stays); the import takes the commits, no tag.
        run = self.run_bot("c one\nc two\ngit tag v9.9\ngit tag -a -m release v9.8\n"
                           "git bundle create ../out/result.bundle task/T-1 --tags >/dev/null 2>&1\n"
                           "git update-ref -d refs/wouf/start\n")
        bundle = self.worker / "tasks" / "T-1" / "out" / "result.bundle"
        heads = subprocess.run(["git", "bundle", "list-heads", str(bundle)], capture_output=True, text=True).stdout
        for tag in ("refs/tags/v9.9", "refs/tags/v9.8"):
            self.assertIn(tag, heads, "the bundle carries the tag")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual((self.result()["state"], self.result()["branch"]), ("done", "wouf/T-1"))
        self.assertEqual(self.p.git("log", "-2", "--format=%s", "wouf/T-1").split(), ["two", "one"])
        self.assertEqual(self.p.git("for-each-ref", "refs/tags"), "", "no tag is added")

    def test_no_commits_stays_done(self) -> None:
        run = self.run_bot("git checkout -q -b empty\n")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        result = self.result()
        self.assertEqual((result["state"], result["branch"], result["kept"]), ("done", None, []))
        self.assertEqual(self.branches(), [])


if __name__ == "__main__":
    unittest.main()

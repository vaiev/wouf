"""Commits a bot made outside its task branch are kept (T-0041): other branches and a detached HEAD come back as
<result branch>--<name>, and a run whose task branch has no new commits but other branches do needs attention."""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
import unittest

from test_flow_parts import SOURCE
from test_team_cli import Project

COMMIT = "echo \"$1\" >> file.txt && git commit -q -am \"$1\"\n"
# A hand-made other.bundle: each argument is <object>=<ref name>, so a branch may name any object (git refuses to
# write a non-commit to refs/heads, the bundle format does not); without refs/wouf/start the sandbox's step fails.
CRAFT = ("b() {\n{ echo '# v2 git bundle'\n"
         "for r in \"$@\"; do echo \"$(git rev-parse \"${r%%=*}\") ${r#*=}\"; done; echo\n"
         "for r in \"$@\"; do git rev-parse \"${r%%=*}\"; done | git pack-objects --revs --stdout -q\n"
         "} > ../out/other.bundle\ngit update-ref -d refs/wouf/start\n}\n")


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

    def test_kept_other_branches_add_no_tag_from_the_bundle(self) -> None:
        # T-11: the bot's own other.bundle carries a side branch and a lightweight and an annotated tag on its head
        # (without refs/wouf/start the sandbox's bundle steps fail, so its bundles stay); the side branch is kept,
        # no tag (keep_others fetches with --no-tags), and the tag refs are ignored, named, never an error (T-12).
        run = self.run_bot("c mine\ngit bundle create ../out/result.bundle task/T-1 >/dev/null 2>&1\n"
                           "git checkout -q -b side\nc aside\ngit tag v9.9\ngit tag -a -m release v9.8\n"
                           "git bundle create ../out/other.bundle side --tags >/dev/null 2>&1\n"
                           "git update-ref -d refs/wouf/start\n")
        bundle = self.worker / "tasks" / "T-1" / "out" / "other.bundle"
        heads = subprocess.run(["git", "bundle", "list-heads", str(bundle)], capture_output=True, text=True).stdout
        for tag in ("refs/tags/v9.9", "refs/tags/v9.8", "refs/heads/side"):
            self.assertIn(tag, heads, "the bundle carries the branch and the tag")
        result = self.result()
        self.assertEqual((result["state"], result["branch"]), ("done", "wouf/T-1"), run.stdout + run.stderr)
        self.assertEqual(result["kept"], ["wouf/T-1--side"])
        self.assertIsNone(result["error"])
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(sorted(result["ignored"]), ["refs/tags/v9.8", "refs/tags/v9.9"])
        self.assertEqual(self.p.git("log", "-1", "--format=%s", "wouf/T-1--side").strip(), "aside")
        self.assertEqual(self.p.git("for-each-ref", "refs/tags"), "", "no tag is added")
        self.assertEqual(self.branches(), ["wouf/T-1", "wouf/T-1--side"])
        line = "team: ignored in WOUF Worker's other.bundle (only branches are taken): "
        self.assertIn(line + ", ".join(result["ignored"]) + "\n", run.stdout + run.stderr)
        self.assertIn(", ignored " + ", ".join(result["ignored"]), self.receipt())

    def test_kept_other_branches_alone_add_no_tag_from_the_bundle(self) -> None:
        # T-11: no new commits on the task branch (no result.bundle), only on a tagged side branch.
        run = self.run_bot("git checkout -q -b side\nc aside\ngit tag v9.9\ngit tag -a -m release v9.8\n"
                           "git bundle create ../out/other.bundle side --tags >/dev/null 2>&1\n"
                           "git update-ref -d refs/wouf/start\n")
        bundle = self.worker / "tasks" / "T-1" / "out" / "other.bundle"
        heads = subprocess.run(["git", "bundle", "list-heads", str(bundle)], capture_output=True, text=True).stdout
        for tag in ("refs/tags/v9.9", "refs/tags/v9.8", "refs/heads/side"):
            self.assertIn(tag, heads, "the bundle carries the branch and the tag")
        self.assertFalse((self.worker / "tasks" / "T-1" / "out" / "result.bundle").exists(), "no result.bundle")
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        result = self.result()
        self.assertEqual((result["state"], result["branch"]), ("needs-attention", None))
        self.assertEqual(result["kept"], ["wouf/T-1--side"])
        self.assertIsNone(result["error"])
        self.assertEqual(result["reason"], "no new commits on its task branch, only on side (kept as wouf/T-1--side)")
        self.assertEqual(self.p.git("log", "-1", "--format=%s", "wouf/T-1--side").strip(), "aside")
        self.assertEqual(self.p.git("for-each-ref", "refs/tags"), "", "no tag is added")
        self.assertEqual(self.branches(), ["wouf/T-1--side"])

    def test_an_other_bundle_of_tags_only_keeps_nothing_and_stays_done(self) -> None:
        # T-12: other.bundle holds a lightweight and an annotated tag and no branch: nothing is kept, no ref of any
        # kind is added, no error, and the run is not made red by the ignored tags alone.
        run = self.run_bot("c tagged\ngit tag v9.9\ngit tag -a -m release v9.8\ngit reset -q --hard HEAD~1\n"
                           "git bundle create ../out/other.bundle --tags >/dev/null 2>&1\n"
                           "git update-ref -d refs/wouf/start\n")
        bundle = self.worker / "tasks" / "T-1" / "out" / "other.bundle"
        heads = subprocess.run(["git", "bundle", "list-heads", str(bundle)], capture_output=True, text=True).stdout
        self.assertEqual(sorted(line.split()[1] for line in heads.splitlines()), ["refs/tags/v9.8", "refs/tags/v9.9"])
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        result = self.result()
        self.assertEqual((result["state"], result["branch"], result["kept"]), ("done", None, []))
        self.assertIsNone(result["error"])
        self.assertIsNone(result["reason"])
        self.assertEqual(sorted(result["ignored"]), ["refs/tags/v9.8", "refs/tags/v9.9"])
        self.assertEqual(self.p.git("for-each-ref", "refs/heads/wouf/T-1--*", "refs/tags"), "", "no ref is added")
        self.assertEqual(self.branches(), [])
        line = "team: ignored in WOUF Worker's other.bundle (only branches are taken): refs/tags/v9."
        self.assertIn(line, run.stderr)

    def test_kept_other_branches_add_no_note_and_no_remote_ref_from_the_bundle(self) -> None:
        # T-12: other.bundle carries a side branch, a notes ref and a remote-tracking ref: only the branch is taken.
        run = self.run_bot("c mine\ngit bundle create ../out/result.bundle task/T-1 >/dev/null 2>&1\n"
                           "git checkout -q -b side\nc aside\ngit notes add -m note HEAD\n"
                           "git update-ref refs/remotes/origin/main HEAD\n"
                           "git bundle create ../out/other.bundle side refs/notes/commits refs/remotes/origin/main "
                           ">/dev/null 2>&1\ngit update-ref -d refs/wouf/start\n")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        result = self.result()
        self.assertEqual((result["state"], result["branch"], result["kept"]), ("done", "wouf/T-1", ["wouf/T-1--side"]))
        self.assertIsNone(result["error"])
        self.assertEqual(sorted(result["ignored"]), ["refs/notes/commits", "refs/remotes/origin/main"])
        self.assertEqual(self.p.git("for-each-ref", "refs/notes", "refs/remotes", "refs/tags"), "", "no ref is added")
        self.assertEqual(self.branches(), ["wouf/T-1", "wouf/T-1--side"])

    def test_ignored_tags_with_a_non_utf8_byte_or_a_line_separator_are_named_whole(self) -> None:
        # T-12 review: a tag name with a byte that is no UTF-8 (\377) and one with U+2028 (a line separator to
        # str.splitlines, not to git): the listing is read byte for byte and split on LF only.
        run = self.run_bot("c mine\ngit bundle create ../out/result.bundle task/T-1 >/dev/null 2>&1\n"
                           "git checkout -q -b side\nc aside\ngit tag \"v$(printf '\\377')\"\n"
                           "git tag \"v$(printf '\\342\\200\\250')x\"\n"
                           "git bundle create ../out/other.bundle side --tags >/dev/null 2>&1\n"
                           "git update-ref -d refs/wouf/start\n")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        result = self.result()
        self.assertEqual((result["state"], result["branch"], result["kept"]), ("done", "wouf/T-1", ["wouf/T-1--side"]))
        self.assertIsNone(result["error"])
        self.assertEqual(sorted(result["ignored"]), ["refs/tags/v\u2028x", "refs/tags/v\udcff"])
        self.assertEqual(self.p.git("for-each-ref", "refs/tags"), "", "no tag is added")
        line = "team: ignored in WOUF Worker's other.bundle (only branches are taken): "
        self.assertIn(line, run.stderr)
        self.assertIn("refs/tags/v\\u2028x", run.stderr)
        self.assertIn("refs/tags/v\\udcff", run.stderr)

    def test_a_kept_branch_name_is_escaped_and_cut_in_the_reason(self) -> None:
        # T-12 review: the branch's name as the reason says it: a bidi control escaped, cut to 60 characters.
        run = self.run_bot("git checkout -q -b \"side$(printf '\\342\\200\\256')" + "x" * 80 + "\"\nc aside\n")
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        result = self.result()
        shown = ("side\\u202e" + "x" * 80)[:60]
        self.assertEqual(result["reason"], f"no new commits on its task branch, only on {shown} "
                                           f"(kept as {result['kept'][0]})")
        self.assertNotIn("\u202e", run.stdout + run.stderr + self.receipt())

    def refs(self) -> set[str]:
        return set(self.p.git("for-each-ref", "--format=%(refname)").splitlines())

    def test_a_branch_to_an_annotated_tag_is_ignored_and_the_run_stays_done(self) -> None:
        # T-14: other.bundle names a side branch and a branch (refs/heads/v1) that points to an annotated tag object;
        # the side branch is kept, v1 is ignored and named like a tag: no error, no branch, no tag, nothing left over.
        before = self.refs()
        run = self.run_bot(CRAFT + "c mine\ngit bundle create ../out/result.bundle task/T-1 >/dev/null 2>&1\n"
                           "git checkout -q -b side\nc aside\ngit tag -a -m release v1\n"
                           "b side=refs/heads/side v1=refs/heads/v1\n")
        bundle = self.worker / "tasks" / "T-1" / "out" / "other.bundle"
        heads = subprocess.run(["git", "bundle", "list-heads", str(bundle)], capture_output=True, text=True).stdout
        self.assertEqual([line.split()[1] for line in heads.splitlines()], ["refs/heads/side", "refs/heads/v1"])
        result = self.result()
        self.assertIsNone(result["error"], run.stdout + run.stderr)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual((result["state"], result["branch"], result["kept"]), ("done", "wouf/T-1", ["wouf/T-1--side"]))
        self.assertIsNone(result["reason"])
        self.assertEqual(result["ignored"], ["refs/heads/v1"])
        self.assertEqual(self.p.git("log", "-1", "--format=%s", "wouf/T-1").strip(), "mine")
        self.assertEqual(self.p.git("log", "-1", "--format=%s", "wouf/T-1--side").strip(), "aside")
        self.assertEqual(self.refs(), before | {"refs/heads/wouf/T-1", "refs/heads/wouf/T-1--side"}, "no other ref")
        line = "team: ignored in WOUF Worker's other.bundle (only branches are taken): refs/heads/v1\n"
        self.assertIn(line, run.stdout + run.stderr)
        self.assertIn(", ignored refs/heads/v1", self.receipt())

    def test_a_branch_to_an_annotated_tag_alone_keeps_nothing_and_stays_done(self) -> None:
        # T-14: no new commits on the task branch (no result.bundle), only a branch to an annotated tag: nothing is
        # kept, so there is no reason to need attention; the run stays done, v1 is ignored and named.
        before = self.refs()
        run = self.run_bot(CRAFT + "c tagged\ngit tag -a -m release v1\ngit reset -q --hard HEAD~1\n"
                           "b v1=refs/heads/v1\n")
        self.assertFalse((self.worker / "tasks" / "T-1" / "out" / "result.bundle").exists(), "no result.bundle")
        result = self.result()
        self.assertIsNone(result["error"], run.stdout + run.stderr)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual((result["state"], result["branch"], result["kept"]), ("done", None, []))
        self.assertIsNone(result["reason"])
        self.assertEqual(result["ignored"], ["refs/heads/v1"])
        self.assertEqual(self.refs(), before, "no ref is added")
        self.assertIn("team: ignored in WOUF Worker's other.bundle (only branches are taken): refs/heads/v1\n",
                      run.stderr)

    def test_a_branch_to_a_tree_or_a_blob_and_a_detached_head_to_a_tag_are_ignored(self) -> None:
        # T-14: branches that point to a tree and to a blob, and a detached HEAD that points to an annotated tag,
        # next to a side branch: only the side branch is kept; the three are ignored, in the bundle's order.
        before = self.refs()
        run = self.run_bot(CRAFT + "c mine\ngit bundle create ../out/result.bundle task/T-1 >/dev/null 2>&1\n"
                           "git checkout -q -b side\nc aside\ngit tag -a -m release v1\n"
                           "blob=$(echo blob | git hash-object -w --stdin)\n"
                           "b 'side^{tree}'=refs/heads/tree side=refs/heads/side \"$blob\"=refs/heads/blob "
                           "v1=refs/wouf/detached\n")
        result = self.result()
        self.assertIsNone(result["error"], run.stdout + run.stderr)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual((result["state"], result["branch"], result["kept"]), ("done", "wouf/T-1", ["wouf/T-1--side"]))
        self.assertEqual(result["ignored"], ["refs/heads/tree", "refs/heads/blob", "refs/wouf/detached"])
        self.assertEqual(self.refs(), before | {"refs/heads/wouf/T-1", "refs/heads/wouf/T-1--side"}, "no other ref")

    def test_a_refused_commit_branch_still_sets_the_error_and_leaves_no_temporary_ref(self) -> None:
        # T-14: wouf/T-1--side already exists on an unrelated commit, so the side branch is no fast-forward of it: the
        # fetch fails as before (error, exit 1, the branch stays) and no temporary ref (refs/wouf/incoming) is left.
        tree = self.p.git("rev-parse", "HEAD^{tree}").strip()
        other = self.p.git("-c", "user.name=t", "-c", "user.email=t@t", "commit-tree", tree, "-m", "other").strip()
        self.p.git("branch", "wouf/T-1--side", other)
        before = self.refs()
        run = self.run_bot("c mine\ngit checkout -q -b side\nc aside\n")
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        result = self.result()
        self.assertEqual((result["state"], result["branch"], result["kept"]), ("done", "wouf/T-1", []))
        self.assertTrue(result["error"].startswith("the commits of side did not reach wouf/T-1--side; "), result)
        self.assertNotIn("ignored", result)
        self.assertEqual(self.p.git("rev-parse", "wouf/T-1--side").strip(), other, "the branch is never forced")
        self.assertEqual(self.refs(), before | {"refs/heads/wouf/T-1"}, "no other ref")

    def test_no_commits_stays_done(self) -> None:
        run = self.run_bot("git checkout -q -b empty\n")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        result = self.result()
        self.assertEqual((result["state"], result["branch"], result["kept"]), ("done", None, []))
        self.assertEqual(self.branches(), [])

    # T-81: the line about binary files leaves out out/result.bundle, the bundle WOUF makes, once its commits are in.

    def test_an_imported_bundle_alone_gives_no_binary_line(self) -> None:
        run = self.run_bot("c mine\n")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertEqual(self.result()["branch"], "wouf/T-1")
        self.assertNotIn("binary files", run.stdout + run.stderr)
        again = self.p.team("result", "worker", "T-1")
        self.assertNotIn("binary files", again.stdout + again.stderr)

    def test_other_binary_files_keep_their_line_without_the_bundle(self) -> None:
        run = self.run_bot("c mine\nprintf '\\377\\376bin' > ../out/data.bin\n")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("team: 1 binary files of WOUF Worker were scanned as bytes; keys and registered values in them "
                      "were masked, the rest is unchanged: out/data.bin\n", run.stderr)
        self.assertNotIn("result.bundle", run.stderr.split("binary files", 1)[1].split("\n", 1)[0])

    def test_a_key_masked_in_the_bundle_header_is_still_said(self) -> None:
        # The header names the start commit with its subject, which git does not check: the masked bundle still
        # imports, so the run names it among the masked binary files.
        plain = "plain-header-bytes-8131"
        self.p.store_secret("ALPHA_KEY", plain)
        self.p.git("commit", "-q", "--allow-empty", "-m", f"start {plain}")
        run = self.run_bot("c mine\n")
        self.assertEqual(self.result()["branch"], "wouf/T-1", run.stdout + run.stderr)
        self.assertIn("team: 1 binary files of WOUF Worker were scanned as bytes; keys and registered values in them "
                      "were masked, the rest is unchanged: out/result.bundle\n", run.stderr)
        again = self.p.team("result", "worker", "T-1")
        self.assertIn("out/result.bundle", again.stdout + again.stderr)

    def test_an_older_record_without_bundle_masked_still_names_the_bundle(self) -> None:
        # Review of T-81: a result.json written before bundle_masked existed has no such field; the bundle is left
        # out of the line only when the field is present and false, so such a record still names it.
        plain = "plain-older-bytes-8131"
        self.p.store_secret("ALPHA_KEY", plain)
        self.p.git("commit", "-q", "--allow-empty", "-m", f"start {plain}")
        run = self.run_bot("c mine\n")
        self.assertEqual(self.result()["branch"], "wouf/T-1", run.stdout + run.stderr)
        path = self.worker / "tasks" / "T-1" / "result.json"
        record = json.loads(path.read_text())
        del record["bundle_masked"]
        path.write_text(json.dumps(record))
        again = self.p.team("result", "worker", "T-1")
        self.assertIn("team: 1 binary files of WOUF Worker were scanned as bytes; keys and registered values in them "
                      "were masked, the rest is unchanged: out/result.bundle\n", again.stderr)

    def test_a_key_masked_in_the_bundle_is_still_said(self) -> None:
        # Uncompressed, the commit's bytes stand in the bundle as written: the value is masked there, the masked
        # pack no longer imports, and the run names the bundle among the masked binary files and in the error.
        plain = "plain-bundle-bytes-8131"
        self.p.store_secret("ALPHA_KEY", plain)
        run = self.run_bot(f"git config pack.compression 0\necho {plain} > note.txt\ngit add note.txt\n"
                           "git commit -q -m note\n")
        out = run.stdout + run.stderr
        result = self.result()
        self.assertIsNone(result["branch"])
        self.assertIn("the commits did not reach branch wouf/T-1", result["error"])
        self.assertNotIn(plain.encode(), (self.worker / "tasks" / "T-1" / "out" / "result.bundle").read_bytes())
        self.assertIn("team: 1 binary files of WOUF Worker were scanned as bytes; keys and registered values in them "
                      "were masked, the rest is unchanged: out/result.bundle\n", run.stderr)
        self.assertNotIn(plain, out)

    def test_a_key_masked_in_the_bundle_of_a_commit_git_has_is_still_said(self) -> None:
        # Review of T-81: git already holds the bot's commit, so the fetch succeeds without reading the masked pack.
        # The masking is recorded during collection, and the run still names the bundle.
        plain = "plain-known-bytes-8131"
        self.p.store_secret("ALPHA_KEY", plain)
        same = "export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t " \
               "GIT_AUTHOR_DATE=2026-01-01T00:00:00Z GIT_COMMITTER_DATE=2026-01-01T00:00:00Z\n"
        commit = f"echo {plain} > note.txt\ngit add note.txt\ngit commit -q -m note\n"
        start = self.p.git("rev-parse", "HEAD").strip()
        subprocess.run(["sh", "-c", same + "git checkout -q -b known\n" + commit + f"git checkout -q {start}\n"],
                       cwd=self.p.root, check=True, capture_output=True)
        run = self.run_bot("git config pack.compression 0\n" + same + commit)
        self.assertEqual(self.result()["branch"], "wouf/T-1", run.stdout + run.stderr)
        self.assertNotIn(plain.encode(), (self.worker / "tasks" / "T-1" / "out" / "result.bundle").read_bytes())
        self.assertTrue(self.result()["bundle_masked"])
        self.assertIn("team: 1 binary files of WOUF Worker were scanned as bytes; keys and registered values in them "
                      "were masked, the rest is unchanged: out/result.bundle\n", run.stderr)
        again = self.p.team("result", "worker", "T-1")
        self.assertIn("out/result.bundle", again.stdout + again.stderr)


class IgnoredRefsOutputTest(unittest.TestCase):
    """T-12: how team run, team result and the receipt name the refs of other.bundle that were not taken."""

    def setUp(self) -> None:
        sys.path.insert(0, str(SOURCE / "bin"))
        self.engine = importlib.import_module("teamlib.engine")

    def test_ignored_refs_are_escaped_cut_and_capped(self) -> None:
        refs = ["refs/tags/v\u202e1\x1b[31m", "refs/tags/" + "x" * 80, "refs/notes/commits", "HEAD",
                "refs/remotes/origin/main", "refs/tags/v9.8", "refs/tags/v9.9"]
        shown = ("refs/tags/v\\u202e1\\x1b[31m, refs/tags/" + "x" * 50 + ", refs/notes/commits, HEAD, "
                 "refs/remotes/origin/main and 2 more")
        result = {"kept": ["wouf/T-1--side"], "state": "done", "ignored": refs}
        self.assertEqual(self.engine.others_lines("worker", result), [
            "team: worker's commits outside its task branch were kept on wouf/T-1--side",
            "team: ignored in worker's other.bundle (only branches are taken): " + shown])
        others = {"kept": ["wouf/T-1--side"], "reason": None, "ignored": refs}
        self.assertEqual(self.engine.others_signal("worker", "wouf/T-1", others),
                         "worker returned, branch wouf/T-1, also kept wouf/T-1--side, ignored " + shown)
        others = {"kept": [], "reason": "no new commits", "ignored": refs[5:]}
        self.assertEqual(self.engine.others_signal("worker", None, others),
                         "worker needs attention: no new commits, ignored refs/tags/v9.8, refs/tags/v9.9")

    def test_a_failed_branch_is_escaped_and_cut_in_the_error(self) -> None:
        # T-12 review: a fetch that fails names the bot's branch escaped and cut to 60 characters, never raw.
        import tempfile
        from pathlib import Path
        core = importlib.import_module("teamlib.core")
        with tempfile.TemporaryDirectory() as tmp:
            repo, name = Path(tmp) / "r", "side\u202e" + "x" * 80
            for args in (["init", "-q", str(repo)], ["-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
                                                     "commit", "-q", "--allow-empty", "-m", "one"],
                         ["-C", str(repo), "branch", name]):
                subprocess.run(["git", *args], check=True, capture_output=True)
            (Path(tmp) / "out").mkdir()
            subprocess.run(["git", "-C", str(repo), "bundle", "create", str(Path(tmp) / "out" / "other.bundle"),
                            name], check=True, capture_output=True)
            (Path(tmp) / "out" / "result.bundle").write_text("")
            failed = subprocess.CompletedProcess([], 1, "", "")
            git = lambda *a, **k: failed if a[0] == "fetch" else core.git(*a, **k)  # noqa: E731
            others = importlib.import_module("teamlib.others")
            result = others.keep_others({"stage": tmp, "repo_dir": str(repo), "branch": "wouf/T-1"}, git)
        self.assertEqual(result["kept"], [])
        shown = ("side\\u202e" + "x" * 80)[:60]
        self.assertTrue(result["error"].startswith(f"the commits of {shown} did not "), result["error"])
        self.assertNotIn("\u202e", result["error"])

    def test_nothing_ignored_says_nothing(self) -> None:
        for ignored in ({}, {"ignored": []}):
            result = {"kept": ["wouf/T-1--side"], "state": "needs-attention", "reason": "why", **ignored}
            self.assertEqual(self.engine.others_lines("worker", result), [
                "team: worker's commits outside its task branch were kept on wouf/T-1--side",
                "team: needs attention: why"])
            others = {"kept": ["wouf/T-1--side"], "reason": None, **ignored}
            self.assertEqual(self.engine.others_signal("worker", "wouf/T-1", others),
                             "worker returned, branch wouf/T-1, also kept wouf/T-1--side")


if __name__ == "__main__":
    unittest.main()

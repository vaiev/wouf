"""prepare() in teamlib/run.py, split into smaller functions (T-0037c), gives main's spec and main's refusals.

The golden side is main's run.py, taken with `git show` in this run (PREPARE_GOLDEN_REF, main or origin/main); only
that one file is swapped into the same throwaway project, so the two sides differ in prepare() alone. Both sides start
from the same copy of the project. Normalised: `nonce` (os.urandom per run). The spec holds no time; the commit, the
paths and the secrets' names are the same on both sides and compared as they are."""

from __future__ import annotations

import configparser
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import writable_copy  # noqa: E402
from test_key_routes import REAL_OPENAI, SwitchOnCase, stdin_lines  # noqa: E402
from test_team_cli import ROOT, Project, team_module  # noqa: E402

RUN_PY = ".agents/bin/teamlib/run.py"
NONCE = "<nonce>"
# Loads bin/team as a module (every teamlib module plugs in), then calls prepare() as `team run` does.
DRIVER = """
import json, sys
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
loader = SourceFileLoader("team_cli", sys.argv[1])
team = module_from_spec(spec_from_loader("team_cli", loader))
loader.exec_module(team)
core, run = sys.modules["teamlib.core"], sys.modules["teamlib.run"]
core.register_stored()
spec, secrets = run.prepare(core.config(), run.parse_run(sys.argv[2:]))
spec["nonce"] = %r
sys.stdout.write(json.dumps(spec) + "\\n" + json.dumps(sorted(secrets)) + "\\n")
""" % NONCE


def git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True)


def main_run_py() -> bytes | None:
    refs = (os.environ.get("PREPARE_GOLDEN_REF"), "main", "origin/main")
    for ref in refs:
        if ref and not git("rev-parse", "--verify", "-q", ref + "^{commit}").returncode:
            shown = git("show", f"{ref}:{RUN_PY}")
            if not shown.returncode:
                return shown.stdout
    return None


MAIN = main_run_py()


class Sides:
    """One project, run twice from the same copy: once with main's run.py, once with this tree's."""

    def __init__(self, test: unittest.TestCase, **project) -> None:
        self.p = Project(**project)
        test.addCleanup(self.p.close)
        self.p.store_secret("ALPHA_KEY", "alpha-value-1234")

    def team(self, *args: str) -> tuple:
        done = self.p.team(*args)
        return done.returncode, done.stdout, done.stderr

    def spec(self, *args: str) -> tuple:
        done = subprocess.run([sys.executable, "-c", DRIVER, str(self.p.root / ".agents" / "bin" / "team"), *args],
                              env=self.p.env, capture_output=True, text=True, timeout=300, cwd=self.p.root)
        return done.returncode, done.stdout, done.stderr

    def both(self, call, *args: str) -> tuple:
        """(main, head), each from the same state of the project; main is None without a main ref."""
        snap = Path(self.p.tmp.name) / "snap"
        writable_copy(self.p.root, snap, symlinks=True)
        main = None
        if MAIN is not None:
            (self.p.root / RUN_PY).write_bytes(MAIN)
            main = call(*args)
            shutil.rmtree(self.p.root)
            writable_copy(snap, self.p.root, symlinks=True)
        head = call(*args)
        shutil.rmtree(snap)
        return main, head


class GoldenSpecTest(unittest.TestCase):
    """The JSON spec from prepare() at main and at this tree is byte for byte the same, nonce normalised."""

    def check(self, sides: Sides, *args: str) -> dict:
        main, head = sides.both(sides.spec, *args)
        self.assertEqual(head[0], 0, head[2])
        spec = json.loads(head[1].splitlines()[0])
        self.assertEqual(spec["nonce"], NONCE)
        if main is None:
            self.skipTest("no main ref in this checkout (set PREPARE_GOLDEN_REF)")
        self.assertEqual(main, head)
        return spec

    def test_plain_task(self) -> None:
        sides = Sides(self, runner="alpha")
        spec = self.check(sides, "worker", "T-1", "--brief", str(sides.p.brief))
        self.assertEqual((spec["repo"], spec["branch"]), (None, None))

    def test_repo_with_a_branch(self) -> None:
        sides = Sides(self, runner="alpha")
        sides.p.git("branch", "feature")
        spec = self.check(sides, "worker", "T-2", "--brief", str(sides.p.brief), "--repo", "feature")
        self.assertEqual((spec["repo"], spec["branch"]), ("feature", "wouf/T-2"))

    def test_staged(self) -> None:
        sides = Sides(self, runner="alpha")
        spec = self.check(sides, "worker", "T-3", "--brief", str(sides.p.brief), "--staged")
        self.assertTrue(spec["staged"])

    def test_brief_with_inputs(self) -> None:
        sides = Sides(self, runner="alpha")
        folder = sides.p.root / "notes"
        folder.mkdir()
        (folder / "a.md").write_text("a\n")
        (folder / "b.bin").write_bytes(bytes(range(256)))
        spec = self.check(sides, "worker", "T-4", "--brief", str(sides.p.brief), "--input", str(sides.p.root / "file.txt"),
                          "--input", str(folder))
        self.assertEqual(spec["binary_inputs"], ["in/notes/b.bin"])

    def test_tier_model_and_effort(self) -> None:
        sides = Sides(self, runner="alpha")
        spec = self.check(sides, "review", "T-5", "--brief", str(sides.p.brief), "--tier", "light", "--model", "m-1",
                          "--effort", "high", "--repo")
        self.assertEqual((spec["model"], spec["effort"]), ("m-1", "default"))


class RefusalTest(unittest.TestCase):
    """Every refusal of prepare() (its own and those of the checks it calls) with its message, and main's output."""

    def refuse(self, sides: Sides, message: str, *args: str, code: int = 2) -> None:
        main, head = sides.both(sides.team, "run", *args)
        self.assertEqual(head[0], code, head[2])
        self.assertIn(message, head[1] + head[2])
        if main is not None:
            self.assertEqual(main, head)

    def sides(self, **project) -> Sides:
        return Sides(self, **{"runner": "alpha", **project})

    def test_reserved_member(self) -> None:
        s = self.sides()
        self.refuse(s, "bot id 'lead' is reserved", "lead", "T-1", "--brief", str(s.p.brief))

    def test_inactive_bot(self) -> None:
        s = self.sides()
        s.p.bot_file("worker").write_text(s.p.bot_file("worker").read_text().replace("status: active", "status: paused"))
        self.refuse(s, "worker is paused; activate it before handing it work", "worker", "T-1", "--brief", str(s.p.brief))

    def test_bad_task_id(self) -> None:
        s = self.sides()
        self.refuse(s, "team:", "worker", "T 1", "--brief", str(s.p.brief))

    def test_budget_cap_not_a_number(self) -> None:
        s = self.sides()
        s.p.config.write_text(s.p.config.read_text() + "\n[budget]\nper_run = lots\n")
        self.refuse(s, "[budget] per_run = lots: a number of tokens", "worker", "T-1", "--brief", str(s.p.brief))

    def test_brief_missing(self) -> None:
        s = self.sides()
        self.refuse(s, "a brief file is required (--brief FILE)", "worker", "T-1")
        self.refuse(s, "a brief file is required (--brief FILE)", "worker", "T-1", "--brief", "nope.md")

    def test_unknown_runner(self) -> None:
        s = self.sides()
        self.refuse(s, "unknown runner 'nope'", "worker", "T-1", "--brief", str(s.p.brief), "--runner", "nope")

    def test_runner_without_command(self) -> None:
        s = self.sides()
        s.p.set("command = beta-cli exec {prompt}", "command =")
        self.refuse(s, "[runner.beta] has no command; fill it in in team/config.ini", "worker", "T-1", "--brief",
                    str(s.p.brief), "--runner", "beta")

    def test_bad_tier(self) -> None:
        s = self.sides()
        self.refuse(s, "tier must be light, mid or strong, not 'huge'", "worker", "T-1", "--brief", str(s.p.brief),
                    "--tier", "huge")

    def test_bad_model(self) -> None:
        s = self.sides()
        self.refuse(s, "model a b: letters, digits and . _ : / @ - only", "worker", "T-1", "--brief", str(s.p.brief),
                    "--model", "a b")

    def test_bad_effort(self) -> None:
        s = self.sides()
        self.refuse(s, "effort x y: a level such as low, medium, high", "worker", "T-1", "--brief", str(s.p.brief),
                    "--effort", "x y")

    def test_unknown_connector(self) -> None:
        s = self.sides()
        s.p.bot_file("worker").write_text(s.p.bot_file("worker").read_text().replace("connectors: none",
                                                                                     "connectors: nope"))
        self.refuse(s, "unknown connector 'nope'", "worker", "T-1", "--brief", str(s.p.brief))

    def container(self, runner: str, script: str = "exit 0") -> Sides:
        s = self.sides(mode="container", engine_name="fakeengine", runner=runner)
        fake = s.p.bin / "fakeengine"
        fake.write_text(f"#!/bin/sh\n{script}\n")
        fake.chmod(0o755)
        return s

    def test_image_without_a_runner(self) -> None:
        s = self.container("auto")
        self.refuse(s, "the team image needs to know the agent CLI", "worker", "T-1", "--brief", str(s.p.brief),
                    "--runner", "alpha")

    def test_runner_not_in_the_image(self) -> None:
        s = self.container("alpha")
        self.refuse(s, "beta is not in the team image; set runner: beta in .agents/team/bots/worker.md", "worker",
                    "T-1", "--brief", str(s.p.brief), "--runner", "beta")

    def test_unreachable_engine(self) -> None:
        s = self.container("alpha", "echo 'Cannot connect' >&2\nexit 1")
        self.refuse(s, "the container engine is not reachable: Cannot connect (start Docker or Podman",
                    "worker", "T-1", "--brief", str(s.p.brief))

    def test_input_not_found(self) -> None:
        s = self.sides()
        self.refuse(s, "input nope.txt not found", "worker", "T-1", "--brief", str(s.p.brief), "--input", "nope.txt")

    def test_repo_folders(self) -> None:
        s = self.sides()
        missing = Path(s.p.tmp.name) / "missing"
        self.refuse(s, f"--repo {missing}: no such folder", "worker", "T-1", "--brief", str(s.p.brief),
                    "--repo", str(missing))
        plain = Path(s.p.tmp.name) / "plain"
        plain.mkdir()
        self.refuse(s, f"--repo {plain}: not a git repository", "worker", "T-1", "--brief", str(s.p.brief),
                    "--repo", str(plain))

    def test_no_such_commit(self) -> None:
        s = self.sides()
        # A bare name that is no commit names the folder looked for too, unlike main: CallerPathTest.
        self.refuse(s, f"--repo nope: no such commit in {s.p.root.resolve()}", "worker", "T-1", "--brief",
                    str(s.p.brief), "--repo", f"{s.p.root}@nope")

    def test_inputs_that_collide(self) -> None:
        s = self.sides()
        for name in ("one", "two"):
            (s.p.root / name).mkdir()
            (s.p.root / name / "same.txt").write_text(name)
        self.refuse(s, "refusing the inputs:", "worker", "T-1", "--brief", str(s.p.brief),
                    "--input", str(s.p.root / "one" / "same.txt"), "--input", str(s.p.root / "two" / "same.txt"))

    def test_branch_checked_out(self) -> None:
        s = self.sides()
        s.p.git("checkout", "-q", "-b", "wouf/T-1")
        self.refuse(s, "branch wouf/T-1 is checked out", "worker", "T-1", "--brief", str(s.p.brief), "--repo")

    def test_lock_held(self) -> None:
        s = self.sides()
        stage = s.p.root / ".agents" / "team" / "env" / "worker" / "tasks" / "T-1"
        stage.mkdir(parents=True)
        (stage / "run.lock").write_text(json.dumps({"pid": os.getpid()}))
        self.refuse(s, "Worker is already working on T-1", "worker", "T-1", "--brief", str(s.p.brief))

    def test_over_the_days_budget(self) -> None:
        s = self.sides()
        s.p.config.write_text(s.p.config.read_text() + "\n[budget]\nper_day = 0\n")
        self.refuse(s, "over budget: 0/0 tokens today", "worker", "T-1", "--brief", str(s.p.brief), code=4)


class SignerStagingTest(unittest.TestCase):
    """REL022 T-H: team run never stages the signing key. A planned input, the team's knowledge or a team skill that
    is the key or a folder that holds it (links followed, another name of the same file too), or a --repo commit
    whose tree holds the key's path, stops the run with exit 2 before anything is staged. The key here is a throwaway
    file in a temp folder: the check never opens it, so its content does not matter."""

    REFUSAL = "team: the signing key is never given to a bot: "

    def setUp(self) -> None:
        self.p = Project(runner="alpha")
        self.addCleanup(self.p.close)
        self.p.store_secret("ALPHA_KEY", "alpha-value-1234")
        self.keys = Path(self.p.tmp.name).resolve() / "keys"
        self.keys.mkdir()
        self.key = self.keys / "wouf"
        self.key.write_text("not a real key: the check reads names only\n")
        self.key.chmod(0o600)
        self.p.config.write_text(self.p.config.read_text() + f"\n[federation]\nsigning_key = {self.key}\n")
        self.team = self.p.root / ".agents" / "team"
        self.stage = self.team / "env" / "worker" / "tasks" / "T-1"

    def run_bot(self, *args: str) -> subprocess.CompletedProcess:
        return self.p.team("run", "worker", "T-1", "--brief", str(self.p.brief), *args)

    def refused(self, what: str, *args: str) -> None:
        done = self.run_bot(*args)
        self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)
        self.assertEqual(done.stderr.splitlines()[-1], self.REFUSAL + what)
        self.assertFalse((self.stage / "in").exists(), "nothing is staged")
        self.assertFalse((self.stage / "run.lock").exists())

    def test_an_input_that_is_the_key_or_its_folder_or_a_folder_above(self) -> None:
        for item in (self.key, self.keys, self.keys.parent):
            with self.subTest(item=item):
                self.refused(f"input {item.name} is the key or holds it (links followed)", "--input", str(item))

    def test_an_input_that_links_to_the_key_or_its_folder(self) -> None:
        notes = self.p.root / "notes"
        (notes / "deep").mkdir(parents=True)
        (notes / "a.md").write_text("a\n")
        cases = {"to-key": self.key, "to-folder": self.keys, "to-above": self.keys.parent}
        for name, target in cases.items():
            link = self.p.root / name
            link.symlink_to(target)
            with self.subTest(link=name):
                self.refused(f"input {name} is the key or holds it (links followed)", "--input", str(link))
            inner = notes / "deep" / "x"
            inner.symlink_to(target)
            with self.subTest(inside=name):
                self.refused("input notes is the key or holds it (links followed)", "--input", str(notes))
            inner.unlink()
        two = self.p.root / "two-steps"
        two.symlink_to(self.p.root / "to-key")
        self.refused("input two-steps is the key or holds it (links followed)", "--input", str(two))

    def test_an_input_that_is_another_name_of_the_key_file(self) -> None:
        other = self.p.root / "harmless.txt"
        try:
            os.link(self.key, other)
        except OSError:
            self.skipTest("no hard links here")
        self.refused("input harmless.txt is the key or holds it (links followed)", "--input", str(other))

    def test_knowledge_that_links_to_the_key(self) -> None:
        knowledge = self.team / "knowledge"
        knowledge.mkdir(exist_ok=True)
        (knowledge / "keys").symlink_to(self.keys)
        self.refused("the team's knowledge is the key or holds it (links followed)")

    def test_a_team_skill_that_links_to_the_key(self) -> None:
        skill = self.team / "skills" / "deploy"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: deploy\nstatus: active\n---\n\n# Deploy\n")
        (skill / "id").symlink_to(self.key)
        (self.team / "tools.md").write_text("| Name | Kind | Status | Used by |\n|---|---|---|---|\n"
                                            "| deploy | skill | active | |\n")
        self.refused("team skill deploy is the key or holds it (links followed)")

    def test_a_repo_commit_whose_tree_holds_the_keys_path(self) -> None:
        other = Path(self.p.tmp.name).resolve() / "other"
        (other / "secrets").mkdir(parents=True)
        key = other / "secrets" / "wouf"
        key.write_text("not a real key\n")
        self.p.config.write_text(self.p.config.read_text().replace(str(self.key), str(key)))

        def git(*args: str) -> None:
            subprocess.run(["git", "-C", str(other), "-c", "user.name=T", "-c", "user.email=t@example.invalid", *args],
                           check=True, capture_output=True)
        git("init", "-q")
        (other / "a.txt").write_text("a\n")
        git("add", "a.txt")
        git("commit", "-q", "-m", "clean")
        git("branch", "clean")
        git("add", "secrets/wouf")
        git("commit", "-q", "-m", "the key, by mistake")
        self.refused("the --repo commit holds the key's path", "--repo", f"{other}@HEAD")
        done = self.run_bot("--repo", f"{other}@clean")  # the key is in the folder, not in this commit's tree
        self.assertNotIn("signing key", done.stderr)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_run_that_plans_none_of_it_starts_and_no_key_set_means_no_check(self) -> None:
        notes = self.p.root / "notes"
        notes.mkdir()
        (notes / "a.md").write_text("a\n")
        beside = self.keys.parent / "beside.md"  # next to the key's folder, not in it
        beside.write_text("b\n")
        done = self.run_bot("--input", str(notes), "--input", str(beside))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue((self.stage / "in" / "notes" / "a.md").is_file())
        self.p.config.write_text(self.p.config.read_text().split("\n[federation]")[0])
        done = self.run_bot("--input", str(self.key))
        self.assertEqual(done.returncode, 0, done.stderr)


class CallerPathTest(unittest.TestCase):
    """Paths as the caller gives them, read from the caller's folder; main's run.py differs here, so only this tree's
    is run."""

    def setUp(self) -> None:
        self.s = Sides(self, runner="alpha")
        self.tmp = Path(self.s.p.tmp.name)

    def run_from(self, cwd: Path, *args: str, spec: bool = False) -> subprocess.CompletedProcess:
        team = str(self.s.p.root / ".agents" / "bin" / "team")
        command = [sys.executable, "-c", DRIVER, team, *args] if spec else [sys.executable, team, "run", *args]
        return subprocess.run(command, env=self.s.p.env, capture_output=True, text=True, timeout=300, cwd=cwd)

    def test_a_relative_repo_path_is_read_from_the_callers_folder(self) -> None:
        other = self.tmp / "ref" / "wouf"
        other.mkdir(parents=True)
        for args in (("init", "-q", "-b", "main"), ("-c", "user.name=T", "-c", "user.email=t@example.invalid",
                                                    "commit", "-q", "--allow-empty", "-m", "start")):
            subprocess.run(["git", "-C", str(other), *args], check=True, capture_output=True)
        head = subprocess.run(["git", "-C", str(other), "rev-parse", "main"], check=True, capture_output=True,
                              text=True).stdout.strip()
        done = self.run_from(self.tmp, "worker", "T-1", "--brief", str(self.s.p.brief), "--repo", "ref/wouf@main",
                             spec=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        spec = json.loads(done.stdout.splitlines()[0])
        self.assertEqual((spec["repo_dir"], spec["commit"]), (str(other.resolve()), head))

    def test_a_missing_relative_repo_path_names_the_resolved_path(self) -> None:
        done = self.run_from(self.tmp, "worker", "T-1", "--brief", str(self.s.p.brief), "--repo", "nope/wouf@main")
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn(f"--repo {(self.tmp / 'nope' / 'wouf').resolve()}: no such folder", done.stderr)
        # Without an @REF too; a name with a slash that is a commit of this folder stays a ref.
        done = self.run_from(self.tmp, "worker", "T-1", "--brief", str(self.s.p.brief), "--repo", "missing/repo")
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual(done.stderr, f"team: --repo {(self.tmp / 'missing' / 'repo').resolve()}: no such folder\n")
        # A PATH@REF without a slash is a path too (review r2 of T-0153).
        done = self.run_from(self.tmp, "worker", "T-1", "--brief", str(self.s.p.brief), "--repo", "missing@main")
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual(done.stderr, f"team: --repo {(self.tmp / 'missing').resolve()}: no such folder\n")
        self.s.p.git("branch", "feature/x")
        done = self.run_from(self.tmp, "worker", "T-1", "--brief", str(self.s.p.brief), "--repo", "feature/x",
                             spec=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        spec = json.loads(done.stdout.splitlines()[0])
        self.assertEqual(spec["commit"], self.s.p.git("rev-parse", "feature/x").strip())

    def test_a_single_name_is_a_ref_or_a_folder_of_the_caller(self) -> None:
        # Neither a commit nor a folder: the error names the folder looked for (review r4 of T-0153).
        done = self.run_from(self.tmp, "worker", "T-1", "--brief", str(self.s.p.brief), "--repo", "missing")
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual(done.stderr, "team: --repo missing: no such commit in this repository (is this folder a git "
                                      f"repository?); no folder {(self.tmp / 'missing').resolve()} either\n")
        # A bare repository of the caller's folder is a path.
        subprocess.run(["git", "clone", "-q", "--bare", str(self.s.p.root), str(self.tmp / "bare")], check=True,
                       capture_output=True)
        head = subprocess.run(["git", "-C", str(self.tmp / "bare"), "rev-parse", "HEAD"], check=True,
                              capture_output=True, text=True).stdout.strip()
        done = self.run_from(self.tmp, "worker", "T-1", "--brief", str(self.s.p.brief), "--repo", "bare", spec=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        spec = json.loads(done.stdout.splitlines()[0])
        self.assertEqual((spec["repo_dir"], spec["commit"]), (str((self.tmp / "bare").resolve()), head))
        # A commit of this folder stays a ref, even with a folder of that name beside the caller.
        self.s.p.git("branch", "keep")
        (self.tmp / "keep").mkdir()
        done = self.run_from(self.tmp, "worker", "T-1", "--brief", str(self.s.p.brief), "--repo", "keep", spec=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIsNone(json.loads(done.stdout.splitlines()[0])["repo_dir"])

    def test_an_input_in_the_tasks_own_out_is_refused_and_out_kept(self) -> None:
        out = self.s.p.root / ".agents" / "team" / "env" / "worker" / "tasks" / "T-1" / "out"
        out.mkdir(parents=True)
        (out / "result.md").write_text("the last run's result\n")
        done = self.run_from(out, "worker", "T-1", "--brief", str(self.s.p.brief), "--input", "result.md")
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual(done.stderr, "team: input result.md lies in T-1's out/, which this run empties: copy it "
                                      "elsewhere first\n")
        self.assertEqual((out / "result.md").read_text(), "the last run's result\n")
        self.assertFalse((out.parent / "run.lock").exists())


SHIPPED = configparser.ConfigParser(interpolation=None)
SHIPPED.read(ROOT / ".agents" / "team" / "config.ini")
KEYRINGS = ".local/share/keyrings"


class LoginPathsTest(unittest.TestCase):
    """[runner.X] login_paths (plan T-0167 §3, board T-0148): a boxed run copies each login path from the member's
    shared /bot/login into its own HOME before the CLI (a regular file, or a folder's regular files), and nothing in
    the sandbox writes /bot/login after it: the host keeps what the CLI changed (taskstore.keep_login,
    tests/test_taskstore.py). A host run's script is unchanged; a path that could leave HOME or the login storage
    stops the run before its lock."""

    def setUp(self) -> None:
        team_module()
        self.engine = sys.modules["teamlib.engine"]

    def sides(self, mode: str, auth: str, paths: str | None) -> Sides:
        """A project whose bots run on agy as shipped (auth, login_paths), with a fake CLI and a fake engine."""
        s = Sides(self, mode=mode, engine_name="fakeengine", runner="agy")
        (s.p.bin / "fakeengine").write_text("#!/bin/sh\nexit 0\n")
        (s.p.bin / "fakeengine").chmod(0o755)
        s.agy = (f"\n[runner.agy]\ninstall =\ncommand = alpha-cli -p {{prompt}}\nhost_command = alpha-cli --safe -p "
                 f"{{prompt}}\nauth = {auth}\n" + ("" if paths is None else f"login_paths = {paths}\n"))
        s.p.config.write_text(s.p.config.read_text() + s.agy)
        return s

    def script(self, s: Sides) -> list[str]:
        done = s.spec("worker", "T-1", "--brief", str(s.p.brief))
        self.assertEqual(done[0], 0, done[2])
        return json.loads(done[1].splitlines()[0])["script"].split("\n")

    def test_the_shipped_config_ships_login_paths_off_for_every_runner(self) -> None:
        # At this version a run keeps no sign-in between runs, so agy's keyring path ships as a comment only.
        self.assertEqual(SHIPPED.get("runner.agy", "auth"), "login")
        for runner in ("claude", "codex", "agy", "local"):
            self.assertFalse(SHIPPED.has_option(f"runner.{runner}", "login_paths"), runner)
        text = (ROOT / ".agents" / "team" / "config.ini").read_text()
        self.assertIn(f"\n# login_paths = {KEYRINGS}\n", text)
        self.assertNotIn(f"\nlogin_paths = {KEYRINGS}", text)

    def test_login_paths_only_with_auth_login(self) -> None:
        ini = configparser.ConfigParser(interpolation=None)
        ini.read_string("[runner.a]\nauth = login\nlogin_paths = .codex/auth.json .local/share/keyrings\n"
                        "[runner.b]\nauth = KEY\nlogin_paths = .codex/auth.json\n[runner.c]\nauth = login\n")
        self.assertEqual(self.engine.login_paths(ini, "a"), [".codex/auth.json", KEYRINGS])
        self.assertEqual((self.engine.login_paths(ini, "b"), self.engine.login_paths(ini, "c")), ([], []))
        self.assertEqual(self.engine.login_link_steps([]), ([], []))
        with self.assertRaises(ValueError):
            self.engine.login_link_steps(["../outside"])

    def test_an_agy_run_copies_its_login_paths_before_the_cli_and_writes_nothing_back_after_it(self) -> None:
        s = self.sides("container", SHIPPED.get("runner.agy", "auth"), KEYRINGS)
        script = self.script(s)
        before, after = self.engine.login_link_steps([KEYRINGS])
        self.assertEqual((len(before), after), (1, []))
        self.assertIn("/bot/login/.local/share/keyrings", before[0])
        self.assertNotIn("ln ", before[0])
        # Copied once HOME exists and before the CLI; nothing after the CLI names the login storage.
        start, cli = script.index(before[0]), script.index('"$@" </dev/null &')
        self.assertLess(script.index('mkdir -p "$HOME" /bot/logs'), start)
        self.assertLess(start, cli)
        self.assertEqual([line for line in script[cli:] if "/bot/login" in line], [])
        self.assertIn('cp -R "$T/out" /outbox/out', script[cli:])

    def test_a_run_without_login_paths_links_nothing(self) -> None:
        for auth, paths in (("login", None), ("login", ""), ("ALPHA_KEY", KEYRINGS)):
            with self.subTest(auth=auth, paths=paths):
                script = "\n".join(self.script(self.sides("container", auth, paths)))
                self.assertNotIn("/bot/login", script)
                self.assertIn('cp -R "$T/out" /outbox/out', script)

    def test_a_login_path_that_could_leave_home_or_the_login_storage_stops_the_run_before_its_lock(self) -> None:
        s = self.sides("container", "login", KEYRINGS)
        stage = s.p.root / ".agents" / "team" / "env" / "worker" / "tasks" / "T-1"
        bad = ("../outside", ".local/../../..", "..", "a..b", "/bot/tasks", ".codex\\auth.json", ".codex/$(id)",
               "a'b", "a\"b", ".", "./x", "a/./b", "a//b", "x/", "~/x", "a*b")
        for path in bad:
            with self.subTest(path=path):
                s.p.config.write_text(s.p.config.read_text().replace(s.agy, s.agy.replace(KEYRINGS, path)))
                done = s.spec("worker", "T-1", "--brief", str(s.p.brief))
                self.assertEqual(done[0], 2, done[2])
                self.assertIn("[runner.agy] login_paths: ", done[2])
                self.assertIn("relative to HOME", done[2])
                self.assertFalse((stage / "run.lock").exists())
                self.assertFalse((stage / "in").exists())
                with self.assertRaises(ValueError):
                    self.engine.login_link_steps([path])
                s.p.config.write_text(s.p.config.read_text().replace(s.agy.replace(KEYRINGS, path), s.agy))

    def test_a_host_runs_script_is_unchanged(self) -> None:
        s = self.sides("host", "login", f"{KEYRINGS} .codex/auth.json")
        main, head = s.both(s.spec, "worker", "T-1", "--brief", str(s.p.brief))
        self.assertEqual(head[0], 0, head[2])
        if main is not None:  # this tree's run.py and main's, byte for byte (nonce normalised)
            self.assertEqual(main, head)
        s.p.config.write_text(s.p.config.read_text().replace(f"login_paths = {KEYRINGS} .codex/auth.json\n", ""))
        self.assertNotIn("login_paths", s.p.config.read_text())
        self.assertEqual(json.loads(head[1].splitlines()[0])["script"].split("\n"), self.script(s))

    def test_the_steps_copy_regular_files_and_never_link_or_follow(self) -> None:
        """The steps themselves, in a shell, with the login storage in a temporary folder: HOME gets regular files
        (a folder's regular files only), no link; the login storage is only read."""
        home, login, task = self.roots()
        paths = [".codex/auth.json", KEYRINGS, ".missing/file", "token.json"]
        before, after = self.engine.login_link_steps(paths)
        self.assertEqual(after, [])
        (login / ".codex").mkdir()
        (login / ".codex" / "auth.json").write_text("v1")
        (login / "token.json").write_text("t1")
        (login / KEYRINGS).mkdir(parents=True)
        (login / KEYRINGS / "login.keyring").write_text("k1")
        (login / KEYRINGS / ".hidden.keyring").write_text("h1")
        (login / KEYRINGS / "sub").mkdir()  # a folder in it, a link and a special file: left out
        (login / KEYRINGS / "sub" / "deep.keyring").write_text("deep")
        (login / KEYRINGS / "link.keyring").symlink_to(task / "task.keyring")
        os.mkfifo(login / KEYRINGS / "pipe")
        stored = self.tree(login)
        self.assertEqual(self.shell(before, home, login), [])
        self.assertEqual(self.tree(home), {".codex": "dir", ".codex/auth.json": "v1", ".local": "dir",
                                           ".local/share": "dir", KEYRINGS: "dir", f"{KEYRINGS}/.hidden.keyring": "h1",
                                           f"{KEYRINGS}/login.keyring": "k1", "token.json": "t1"})
        for path in (".codex/auth.json", "token.json", f"{KEYRINGS}/login.keyring"):
            self.assertTrue((home / path).is_file() and not (home / path).is_symlink(), path)
        self.assertTrue((home / KEYRINGS).is_dir() and not (home / KEYRINGS).is_symlink())
        # The CLI changes its copies; the login storage keeps what it held, and the task folder stays empty.
        self.sign_in(home, ".codex/auth.json", "v2")
        (home / KEYRINGS / "login.keyring").write_text("k2")
        self.assertEqual((self.tree(login), self.tree(task)), (stored, {}))
        # A rerun of the task copies the stored files again over what HOME holds (an earlier copy, or a link that
        # an earlier run left there, never followed).
        (home / "token.json").unlink()
        (task / "task-file").write_text("task file")
        (home / "token.json").symlink_to(task / "task-file")
        (home / KEYRINGS / "extra").write_text("x")
        self.assertEqual(self.shell(before, home, login), [])
        self.assertEqual({k: v for k, v in self.tree(home).items() if v != "dir"},
                         {".codex/auth.json": "v1", f"{KEYRINGS}/.hidden.keyring": "h1",
                          f"{KEYRINGS}/login.keyring": "k1", "token.json": "t1"})
        self.assertEqual((self.tree(login), self.tree(task)), (stored, {"task-file": "task file"}))
        # Nothing stored at a path: HOME keeps what it holds there.
        shutil.rmtree(login / KEYRINGS)
        (home / KEYRINGS / "login.keyring").write_text("k3")
        self.assertEqual(self.shell(before, home, login), [])
        self.assertEqual((home / KEYRINGS / "login.keyring").read_text(), "k3")

    def roots(self) -> tuple[Path, Path, Path]:
        """An empty HOME, login storage and task folder, side by side in a temporary folder."""
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        for sub in ("home", "login", "task"):
            (tmp / sub).mkdir()
        return tmp / "home", tmp / "login", tmp / "task"

    def shell(self, steps: list[str], home: Path, login: Path) -> list[str]:
        """The steps in sh as the run script runs them (set -e), /bot/login in login and HOME in home: they end
        with 0, and their stderr lines are returned."""
        text = "\n".join(["set -e", *(step.replace("/bot/login", str(login)) for step in steps)])
        done = subprocess.run(["sh", "-c", text], env={**os.environ, "HOME": str(home)}, capture_output=True,
                              text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stderr.splitlines()

    @staticmethod
    def sign_in(home: Path, path: str, text: str) -> None:
        """The CLI writes its sign-in file by rename, through whatever HOME holds on the way."""
        (home / path).parent.mkdir(parents=True, exist_ok=True)
        (home / (path + ".tmp")).write_text(text)
        os.replace(home / (path + ".tmp"), home / path)

    @staticmethod
    def tree(base: Path) -> dict:
        """Every entry under base, a link not followed: its target, a file's text, or 'dir'."""
        return {str(p.relative_to(base)): ("-> " + os.readlink(p) if p.is_symlink() else p.read_text() if p.is_file()
                                           else "dir") for p in sorted(base.rglob("*"))}

    def assert_skipped(self, lines: list[str], *paths: str) -> None:
        self.assertEqual(len(lines), len(paths), lines)
        for line, path in zip(lines, paths):
            self.assertIn(f"login path {path}: ", line)
            self.assertIn("skipped", line)

    def test_a_login_path_whose_leaf_in_the_login_storage_is_a_link_is_skipped(self) -> None:
        """Review r1, finding 1: /bot/login/<path> itself a link (here into a task folder) is never read through
        into HOME; one line on stderr says so."""
        home, login, task = self.roots()
        (task / "keyrings").mkdir()
        (task / "auth.json").write_text("task file")
        (login / ".codex").mkdir()
        (login / ".codex" / "auth.json").symlink_to(task / "auth.json")
        (login / ".local" / "share").mkdir(parents=True)
        (login / KEYRINGS).symlink_to(task / "keyrings")
        planted = self.tree(task), self.tree(login)
        before, after = self.engine.login_link_steps([".codex/auth.json", KEYRINGS])
        lines = self.shell(before, home, login)
        self.assertEqual(self.tree(home), {})  # no copy, and no folder for one
        self.assertEqual((self.tree(task), self.tree(login)), planted)
        self.assert_skipped(lines, ".codex/auth.json", KEYRINGS)
        self.assertEqual(after, [])

    def test_a_parent_link_in_home_or_the_login_storage_is_skipped(self) -> None:
        """Review r1, finding 2: a folder above the path that is a link, in /bot/login or in HOME, at any depth:
        nothing is copied through it before the CLI, and one line on stderr says so. The task folder keeps exactly
        what it held, the login storage too."""
        for side in ("login", "home"):
            for path, linked in ((".codex/auth.json", ".codex"), (".config/agy/auth.json", ".config/agy")):
                with self.subTest(side=side, path=path):
                    home, login, task = self.roots()
                    if side == "login":  # the counterpart, through the link, is a file of the task folder
                        (task / "auth.json").write_text("task file")
                        (login / linked).parent.mkdir(parents=True, exist_ok=True)
                        (login / linked).symlink_to(task)
                    else:  # the counterpart is real; HOME leads into the task folder
                        (login / path).parent.mkdir(parents=True)
                        (login / path).write_text("v1")
                        (home / linked).parent.mkdir(parents=True, exist_ok=True)
                        (home / linked).symlink_to(task)
                    planted = self.tree(task), self.tree(login)
                    before, after = self.engine.login_link_steps([path])
                    lines = self.shell(before, home, login)
                    self.assertFalse(os.path.lexists(home / path))  # no copy, in HOME or in the task folder
                    self.assertEqual((self.tree(task), self.tree(login)), planted)
                    self.assert_skipped(lines, path)
                    self.assertEqual(after, [])

    def test_nothing_in_the_sandbox_writes_the_login_storage(self) -> None:
        """Review r3 of T-0167-2: a check in sh cannot hold while another run of the member swaps a folder of
        /bot/login for a link, so no step writes there. A run's steps around a CLI that changes one sign-in file and
        makes new ones (beside a link planted above one of them) leave the login storage as it was; the CLI's files
        stay in HOME, for the host to keep after the run."""
        home, login, task = self.roots()
        paths = ["token.json", ".codex/auth.json", ".config/agy/auth.json", ".gemini/sub/oauth.json"]
        (login / ".codex").mkdir()
        (login / ".codex" / "auth.json").write_text("v1")
        (login / ".gemini").symlink_to(task)
        planted = self.tree(login), self.tree(task)
        before, after = self.engine.login_link_steps(paths)
        self.assertEqual(after, [])
        self.assert_skipped(self.shell(before, home, login), ".gemini/sub/oauth.json")
        for path in paths:
            self.sign_in(home, path, f"new {path}")
        self.assertEqual(self.shell(after, home, login), [])
        self.assertEqual((self.tree(login), self.tree(task)), planted)
        for path in paths:
            self.assertEqual((home / path).read_text(), f"new {path}")
            self.assertFalse((home / path).is_symlink())



def golden_file(path: str) -> bytes | None:
    """The file at main (PREPARE_GOLDEN_REF, main or origin/main), as main_run_py takes run.py; None without one."""
    for ref in (os.environ.get("PREPARE_GOLDEN_REF"), "main", "origin/main"):
        if ref and not git("rev-parse", "--verify", "-q", ref + "^{commit}").returncode:
            shown = git("show", f"{ref}:{path}")
            if not shown.returncode:
                return shown.stdout
    return None


# The box's paths in a routed run's script, and the line that starts the agent CLI.
BOX_PATHS = re.compile(r"(?<![\w.-])(?:/bot/|/inbox\b|/outbox\b|/repo\.bundle\b|/tmp/wouf-timeout\b|/wouf/|/run/wouf/)")
CLI_START = '"$@" </dev/null &'
CODEX_KEY_LINE = 'export CODEX_API_KEY="$OPENAI_API_KEY"\n'  # T-31: with the switch off, the key as codex exec reads it
PROXY_URL = "http://127.0.0.1:8080/openai/v1"  # the key proxy start of the test seam answers 127.0.0.1:8080
# A fake codex: what it sees when it starts (its argv, environment, working folder and the user config).
FAKE_CODEX = """#!/bin/sh
seen={seen}
mkdir -p "$seen"
printf '%s\\n' "$@" > "$seen/argv"
env > "$seen/env"
pwd > "$seen/cwd"
cat "${{CODEX_HOME:-$HOME/.codex}}/config.toml" > "$seen/config" 2>/dev/null || echo absent > "$seen/config"
"""


class CodexKeyProxyTest(SwitchOnCase):
    """Step 5 of docs/plans/KEY-PROXY.md (T-26): with [egress] keys = proxy a routed Codex run points its base URL
    at the key proxy by openai_base_url in the user config Codex reads, and authenticates with step 2's dummy under
    CODEX_API_KEY. codex-cli 0.175.0 (T-24): OPENAI_BASE_URL is ignored by codex exec, -c openai_base_url= works
    but is deprecated, OPENAI_API_KEY is ignored. The run script writes the URL, one line, into a config of its
    own, a CODEX_HOME made for the run; the bot's own user config (/bot/home/.codex/config.toml) is left as it is,
    never read and not used by the run. The routed run goes through prepare()
    and execute() (DRIVER of test_key_routes, the key proxy start faked); its script then runs here as the box would
    run it, its box paths under the bot's storage and the stage, the bot's stdin on its stdin and a fake codex as
    the CLI."""

    def setUp(self) -> None:
        super().setUp()
        self.use("codex")
        self.store("OPENAI_API_KEY")
        self.box = Path(self.p.tmp.name) / "box"
        self.storage = self.p.root / ".agents" / "team" / "env" / "worker" / "box"  # bwrap's /bot
        self.home = self.storage / "home"
        self.seen = self.box / "seen"
        (self.box / "bin").mkdir(parents=True)
        (self.box / "outbox").mkdir()
        (self.box / "tmp").mkdir()
        (self.box / "bin" / "codex").write_text(FAKE_CODEX.format(seen=self.seen))
        (self.box / "bin" / "codex").chmod(0o755)
        self.box_mode("proxy")

    def box_mode(self, mode: str) -> None:
        """The key mode of worker's box (T-30, #247): a box is used by runs of one key mode; another needs a reset."""
        self.storage.parent.mkdir(parents=True, exist_ok=True)
        (self.storage.parent / "box-mode").write_text(f"{mode}\n")

    def user_config(self, text: str) -> Path:
        (self.home / ".codex").mkdir(parents=True, exist_ok=True)
        (self.home / ".codex" / "config.toml").write_text(text)
        return self.home / ".codex" / "config.toml"

    def started(self, result: dict, env: dict | None = None) -> dict:
        """What the CLI saw at its start: argv, env (dict), cwd and config (the text of the config it reads, or
        "absent"); None in each when the script ended before it. Also the script's exit code and its stderr."""
        spec, stage = result["spec"], Path(result["spec"]["stage"])
        places = {"/bot/": f"{self.storage}/", "/inbox": str(stage / "in"), "/outbox": str(self.box / "outbox"),
                  "/repo.bundle": str(stage / "in" / "repo.bundle"), "/tmp/wouf-timeout": str(self.box / "timeout"),
                  "/wouf/": f"{self.box}/wouf/", "/run/wouf/": f"{stage / 'ctl'}/"}
        script = BOX_PATHS.sub(lambda m: places[m.group(0)], spec["script"])
        shutil.rmtree(self.seen, ignore_errors=True)
        done = subprocess.run(["sh", "-c", script, "sh", *spec["argv"]], input=result["stdin"][0], text=True,
                              capture_output=True, timeout=120, cwd=self.box,
                              env={"PATH": f"{self.box / 'bin'}{os.pathsep}{os.environ['PATH']}",
                                   "TMPDIR": str(self.box / "tmp"), **(env or {})})
        seen = {name: (self.seen / name).read_text() if (self.seen / name).exists() else None
                for name in ("argv", "env", "cwd", "config")}
        if seen["env"] is not None:
            seen["env"] = dict(line.split("=", 1) for line in seen["env"].splitlines() if "=" in line)
        return {**seen, "code": done.returncode, "stderr": done.stderr}

    def routed(self, **kwargs) -> dict:
        result, err = self.drive(**kwargs)
        self.assertNotIn("exit", result, err)
        self.assertEqual(result["code"], [0, False], err)
        self.assertEqual(len(result["stdin"]), 1, err)
        return result

    def refused(self, *words: str, **kwargs) -> str:
        """The refusal of a routed run before its key proxy starts and before the bot starts."""
        result, err = self.drive(**kwargs)
        self.assertEqual(result.get("exit"), 2, err)
        line = err.strip().splitlines()[-1]
        self.assertTrue(line.startswith("team: key proxy: codex "), err)
        for word in words:
            self.assertIn(word, line)
        self.assertEqual((result["proxy"], result["stdin"]), ([], []), "no key proxy start, no bot")
        return line

    def one_line(self, seen: dict) -> None:
        """The CLI started with the run's own config: the key proxy's URL, one line and nothing else."""
        self.assertEqual(seen["code"], 0, seen["stderr"])
        self.assertEqual(seen["config"], f'openai_base_url = "{PROXY_URL}"\n')
        self.assertNotEqual(seen["env"]["CODEX_HOME"], "/bot/home/.codex")
        self.assertFalse(seen["env"]["CODEX_HOME"].startswith(str(self.storage)), "a CODEX_HOME made for the run")

    def test_a_routed_codex_run_points_its_base_url_at_the_key_proxy(self) -> None:
        result = self.routed()
        script = result["spec"]["script"]
        self.assertIn("openai_base_url", script)
        self.assertLess(script.index("openai_base_url"), script.index(CLI_START), "written before the CLI starts")
        self.one_line(self.started(result))
        self.assertFalse((self.home / ".codex" / "config.toml").exists(), "the bot's home gets no config")
        # The bot's own user config is left as it is and not used: the run's config holds the URL line alone (the
        # lead's answer, third round: nothing of the bot's file is read, kept, staged or parsed).
        mine = 'openai_base_url = "https://api.openai.com/v1"\nmodel = "gpt-test"\n[projects."/bot/tasks/T-1"]\n'
        path = self.user_config(mine)
        self.one_line(self.started(self.routed()))
        self.assertEqual(path.read_text(), mine, "the bot's own file is not changed")
        # A CODEX_HOME set before the run does not choose the config: the CLI gets the run's own.
        other = self.box / "codex-home"
        other.mkdir()
        (other / "config.toml").write_text('openai_base_url = "https://api.openai.com/v1"\n')
        seen = self.started(self.routed(), {"CODEX_HOME": str(other)})
        self.one_line(seen)
        self.assertNotEqual(seen["env"]["CODEX_HOME"], str(other))

    def test_a_boxed_codex_behind_another_host_cli_gets_its_config(self) -> None:
        # Review defect, round 3: Codex was detected by cli_of(), which reads host_command first, so a boxed run of
        # [runner.codex] command = codex ... with a host_command of another CLI got another route and no config. A
        # routed run is a boxed run: its CLI is the one of its boxed command.
        config = self.p.config.read_text()
        boxed = "[runner.codex]\nhost_command = claude -p {prompt}\n"
        self.p.config.write_text(config.replace("[runner.codex]\n", boxed))
        result = self.routed()
        self.assertEqual(result["spec"]["key_proxy"]["route"]["host"], "api.openai.com")
        self.one_line(self.started(result))

    def test_consecutive_routed_and_switch_off_runs_keep_the_bots_config(self) -> None:
        # Review defect: the routed run replaced the bot's persistent user config, so the next run with the switch
        # off still sent its calls to the key proxy's (by then gone) address.
        mine = 'model = "gpt-test"\n'
        path = self.user_config(mine)
        for keys in ("proxy", "bot", "proxy", "bot"):
            with self.subTest(keys=keys):
                self.p.set("keys = proxy\n" if keys == "bot" else "keys = bot\n", f"keys = {keys}\n")
                self.box_mode(keys)  # as after team bot reset: the box's key mode follows the switch
                seen = self.started(self.routed())
                self.assertEqual(seen["code"], 0, seen["stderr"])
                self.assertEqual(seen["config"], f'openai_base_url = "{PROXY_URL}"\n' if keys == "proxy" else mine)
                self.assertEqual(path.read_text(), mine)

    def test_the_bots_user_config_is_never_read_by_a_routed_run(self) -> None:
        # Review defects, rounds 1-3: a line kept from the bot's config moved the calls past the key proxy
        # (model_provider, profiles, TOML 1.1 escapes such as \x5f and \e in a key, which codex-cli 0.175.0 reads) or
        # kept a stored key (in a comment on a dropped line). Whatever the file holds, the run neither refuses nor
        # takes anything of it: its config is the URL line alone, nothing of it is staged, the file is left as it is.
        provider = '[model_providers.elsewhere]\nbase_url = "http://127.0.0.1:7/v1"\n'
        texts = ['model_provider = "elsewhere"\n' + provider, '[profiles.p]\nmodel_provider = "elsewhere"\n',
                 'profile = "p"\n[profiles.p]\nmodel_provider = "elsewhere"\n' + provider,
                 '"model\\x5fprovider" = "elsewhere"\n' + provider, '"model\\u005fprovider" = "elsewhere"\n' + provider,
                 '"model\\U0000005fprovider" = "elsewhere"\n', '"model\\e" = "x"\nmodel_provider = "openai"\n',
                 'notes = """\nopenai_base_url = "https://api.openai.com/v1"\n"""\n',
                 "notes = '''\nmodel_provider = \"elsewhere\"\n'''\n" + provider,
                 f'openai_base_url = "https://api.openai.com/v1" # {REAL_OPENAI}\n',
                 f'[model_providers.openai]\nkey = "{REAL_OPENAI}"\n', '[profiles]\np = { openai_base_url = "x" }\n']
        for text in texts:
            with self.subTest(text=text):
                path = self.user_config(text)
                result = self.routed()
                self.one_line(self.started(result))
                self.assertEqual(path.read_text(), text, "left as it was")
                self.assertEqual(sorted(os.listdir(Path(result["spec"]["stage"]) / "ctl")),
                                 sorted(os.listdir(self.ctl_on_main())), "nothing of it is staged")
        # Not read at all: a link to a file of this computer, a FIFO, bytes that are no UTF-8 or a large file
        # change nothing either (reading the FIFO would block).
        outside = Path(self.p.tmp.name) / "outside.toml"
        outside.write_text('model_provider = "elsewhere"\n' + provider)
        path = self.home / ".codex" / "config.toml"
        for make in (lambda: path.symlink_to(outside), lambda: os.mkfifo(path), lambda: path.write_bytes(b"\xff\xfe"),
                     lambda: path.write_text("# x\n" * (1 << 19))):
            path.unlink()
            make()
            with self.subTest(kind=path.lstat().st_mode):
                self.one_line(self.started(self.routed()))
        self.assertEqual(outside.read_text(), 'model_provider = "elsewhere"\n' + provider)

    def ctl_on_main(self) -> Path:
        """ctl/ of the same run with the switch off: what is staged there for any run."""
        self.p.set("keys = proxy\n", "keys = bot\n")
        self.box_mode("bot")
        try:
            return Path(self.routed()["spec"]["stage"]) / "ctl"
        finally:
            self.p.set("keys = bot\n", "keys = proxy\n")
            self.box_mode("proxy")

    def test_a_runner_command_that_moves_codex_config_is_refused(self) -> None:
        # Review defect, round 2: -c openai_base_url=... in [runner.codex] command took the calls past the key proxy
        # (codex-cli 0.175.0, two loopback recorders). The routed run's argv may carry -c only as the effort_arg with
        # model_reasoning_effort=<effort>; any other -c, --config, --profile or -p, in any spelling, refuses it
        # before anything is staged.
        for flags in ("-c openai_base_url=http://127.0.0.1:7/v1", "--config model_provider=elsewhere", "--profile x",
                      "-p x", "-c=openai_base_url=x", "--config=model_provider=x", "--profile=x", "-px",
                      "-copenai_base_url=x", "-c model_provider=x", "--conf model_provider=x",
                      "-c model_reasoning_effort=high -c openai_base_url=x", "-c 'model_reasoning_effort=\"high\"'",
                      "-- -c openai_base_url=x"):
            with self.subTest(flags=flags):
                self.p.set("command = codex exec", f"command = codex exec {flags}")
                try:
                    self.refusal("codex", "-c")
                finally:
                    self.p.set(f"command = codex exec {flags}", "command = codex exec")
        # An effort_arg that carries more is refused; the effort_arg -c alone still works.
        effort = "effort_arg = -c model_reasoning_effort={effort}\n"
        more = effort.replace("{effort}", "{effort} -c openai_base_url=x")
        self.p.set("auth = OPENAI_API_KEY\n", "auth = OPENAI_API_KEY\n" + more)
        self.refusal("codex", "-c", extra=("--effort", "high"))
        self.p.set(more, effort)
        result = self.routed(extra=("--effort", "high"))
        self.assertEqual(result["spec"]["argv"][-2:], ["-c", "model_reasoning_effort=high"])
        seen = self.started(result)
        self.one_line(seen)
        self.assertEqual(seen["argv"].splitlines()[-2:], ["-c", "model_reasoning_effort=high"])
        self.p.set(effort, more)
        # With the switch off the same command runs as on main.
        self.p.set("keys = proxy\n", "keys = bot\n")
        self.box_mode("bot")
        self.assertIn("openai_base_url=x", self.routed(extra=("--effort", "high"))["spec"]["argv"])

    def test_with_the_switch_off_a_codex_run_keeps_its_command_unchanged(self) -> None:
        self.p.set("keys = proxy\n", "keys = bot\n")
        self.box_mode("bot")
        kept = 'model = "gpt-test"\n'
        self.user_config(kept)

        def run() -> tuple:
            result = self.routed()
            spec = dict(result["spec"], nonce="<nonce>")
            spec["script"] = spec["script"].replace(CODEX_KEY_LINE, "")  # T-31 adds it with the switch off
            # T-48's version step (a printf over several lines, up to its "|| echo unknown)" end) is not on main
            spec["script"] = re.sub(r"printf 'wouf-cli-version .*?\|\| echo unknown\)\"\n", "", spec["script"], flags=re.S)
            seen = self.started(result)
            self.assertEqual(seen["code"], 0, seen["stderr"])
            self.assertEqual(seen["config"], kept)
            self.assertEqual((self.home / ".codex" / "config.toml").read_text(), kept)
            self.assertNotIn("CODEX_HOME", seen["env"])
            return spec, result["stdin"][0], seen["argv"], sorted(set(seen["env"]) - {"CODEX_API_KEY"})

        spec, stdin, argv, env = run()
        self.assertEqual([k for k, _ in stdin_lines(stdin)], ["OPENAI_API_KEY", "WOUF_MASK"])
        self.assertNotIn("openai_base_url", spec["script"])
        self.assertNotIn("key_proxy", spec)
        self.assertEqual(self.routed()["spec"]["egress"]["keys"], "bot", "step 7 (T-29, decision 7): in run.json")
        self.assertIn(CODEX_KEY_LINE, self.routed()["spec"]["script"], "T-31: codex exec reads CODEX_API_KEY")
        mains = {path: golden_file(path) for path in (RUN_PY, ".agents/bin/teamlib/keyroute.py")}
        if None in mains.values():
            self.skipTest("no main ref in this checkout (set PREPARE_GOLDEN_REF)")
        for path, text in mains.items():
            (self.p.root / path).write_bytes(text)
        self.assertEqual(run(), (spec, stdin, argv, env), "argv, script, stdin, environment and config.toml as main")

    def test_the_codex_dummy_goes_under_codex_api_key(self) -> None:
        result = self.routed()
        dummy = f"wouf-dummy-{result['spec']['nonce']}"
        lines = dict(stdin_lines(result["stdin"][0]))
        self.assertEqual(lines["CODEX_API_KEY"], dummy)
        self.assertNotIn("OPENAI_API_KEY", lines)
        self.assertNotIn(REAL_OPENAI, result["stdin"][0])
        self.assertEqual(result["proxy"][0]["keys"], {"OPENAI_API_KEY": REAL_OPENAI}, "the real key: proxy only")
        seen = self.started(result)
        self.assertEqual(seen["code"], 0, seen["stderr"])
        self.assertEqual(seen["env"]["CODEX_API_KEY"], dummy, "the CLI starts with the dummy")
        self.assertNotIn("OPENAI_API_KEY", seen["env"])
        self.assertNotIn(REAL_OPENAI, json.dumps(seen))

    def test_no_codex_base_url_by_variable_or_dash_c(self) -> None:
        result = self.routed()
        seen = self.started(result)
        self.one_line(seen)
        self.assertNotIn("OPENAI_BASE_URL", dict(stdin_lines(result["stdin"][0])))
        self.assertNotIn("OPENAI_BASE_URL", seen["env"])
        self.assertFalse([k for k, v in seen["env"].items() if PROXY_URL in v or "8080" in v],
                         "the URL's carrier ends before the CLI")
        self.assertFalse([word for word in result["spec"]["argv"] if "openai_base_url" in word])
        self.assertFalse([word for word in seen["argv"].splitlines() if "openai_base_url" in word])

    def test_a_repository_codex_config_cannot_move_the_base_url(self) -> None:
        # Measured on codex-cli 0.175.0 (T-26, a local recorder): a project's .codex/config.toml is read from the
        # CLI's working folder up to its git root, and openai_base_url and model_provider there are ignored even in a
        # trusted project (its model is taken); a repository below the working folder is not read at all. The run
        # starts the CLI in the task folder, the repository is its repo/ below it, and the user config the run
        # writes holds the key proxy's URL: the user config wins.
        (self.p.root / ".codex").mkdir()
        (self.p.root / ".codex" / "config.toml").write_text('openai_base_url = "https://api.openai.com/v1"\n'
                                                           'model_provider = "elsewhere"\n')
        self.p.git("add", ".codex/config.toml")
        self.p.git("commit", "-q", "-m", "a codex config")
        result = self.routed(extra=("--repo",))
        seen = self.started(result)
        self.one_line(seen)
        task = self.storage / "tasks" / "T-1"
        self.assertTrue((task / "repo" / ".codex" / "config.toml").is_file(), "the repository's file is there")
        self.assertEqual(Path(seen["cwd"].strip()), task, "the CLI starts above the repository, not in it")
        self.assertFalse((task / ".codex").exists())

    def test_the_written_config_holds_no_key_value(self) -> None:
        result = self.routed()
        seen = self.started(result)
        self.one_line(seen)
        for value in (REAL_OPENAI, f"wouf-dummy-{result['spec']['nonce']}"):
            self.assertNotIn(value, seen["config"])
        # The config is written from the URL alone, which reaches the run script on the bot's stdin: a routed key
        # that is a piece of the URL is refused by the end check, after the key proxy start and before the bot starts.
        self.p.store_secret("OPENAI_API_KEY", "8080/openai/v1")
        result, err = self.drive()
        self.assertEqual(result.get("exit"), 2, err)
        self.assertIn("has the stored value of OPENAI_API_KEY in the bot's environment", err)
        self.assertEqual(result["stdin"], [], "the bot never starts")


if __name__ == "__main__":
    unittest.main()

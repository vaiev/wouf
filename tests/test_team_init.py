"""team init (T-61): an unpacked pack puts itself into a folder with no agent CLI, git, network or model, as INSTALL.md
steps 1 and 2 do, never replacing a file, writing through a link or leaving half a copy behind."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import writable_copy  # noqa: E402
from test_install_smoke import fenced_block  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
INSTALL = (ROOT / "INSTALL.md").read_text(encoding="utf-8")
URL = "https://github.com/vaiev/wouf.git"
LINE = "This folder runs an agent team. Every agent session reads .agents/START.md first."
MANIFEST = ".agents/team/.pack-files"
GIT_ID = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
          "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}


def tree(root: Path) -> dict:
    """Every entry below root: a file's bytes and executable bit, a link's target, a folder as None."""
    found = {}
    for top, dirs, names in os.walk(root):
        for name in dirs + names:
            path = Path(top) / name
            rel = path.relative_to(root).as_posix()
            if path.is_symlink():
                found[rel] = ("link", os.readlink(path))
            elif path.is_dir():
                found[rel] = None
            else:
                found[rel] = (path.read_bytes(), bool(path.stat().st_mode & 0o111))
    return found


# The shell block of INSTALL.md step 1 until 0.2.5, kept here as the reference team init is compared with.
STEP_1_UNTIL_0_2_5 = """(
  pack=$(mktemp -d "${TMPDIR:-/tmp}/wouf-pack.XXXXXX") &&
  trap 'rm -rf "$pack"' EXIT &&
  git clone --depth 1 https://github.com/vaiev/wouf.git "$pack/repo" &&
  (cd "$pack/repo" && find .agents -path .agents/team -prune -o -type f -print | sort) |
    while IFS= read -r f; do [ -e "$f" ] || printf '%s\\n' "$f"; done > "$pack/files" &&
  cp -Rn "$pack/repo/.agents" . &&
  cp "$pack/files" .agents/team/.pack-files
)
"""


class InitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        # The source is a git commit of this pack, as a clone or an unpacked release holds it: git add honours the
        # pack's .gitignore, so runtime files of this checkout never reach the source.
        work = base / "work"
        writable_copy(ROOT / ".agents", work / ".agents", ignore=shutil.ignore_patterns("__pycache__"))
        for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "pack"]):
            subprocess.run(["git", *args], cwd=work, env={**os.environ, **GIT_ID}, check=True, capture_output=True)
        cls.bare = base / "pack.git"
        subprocess.run(["git", "clone", "-q", "--bare", str(work), str(cls.bare)], check=True, capture_output=True)
        cls.src = base / "src"
        subprocess.run(["git", "clone", "-q", str(cls.bare), str(cls.src)], check=True, capture_output=True)
        cls.src_tree = tree(cls.src / ".agents")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="wouf-init-"))
        self.addCleanup(shutil.rmtree, self.base, ignore_errors=True)
        self.dir = self.base / "project"
        self.dir.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("WOUF_", "GIT_", "PYTHON"))}
        self.env.update(WOUF_SECRET_BACKEND="file", WOUF_SECRET_DIR=str(self.base / "secrets"), LC_ALL="C")

    def tearDown(self):
        # team init reads the pack and never writes into it, bytecode included.
        self.assertEqual(tree(self.src / ".agents"), self.src_tree, "team init changed the pack it ran from")

    def init(self, *args, pack: Path | None = None, cwd: Path | None = None, env: dict | None = None):
        team = (pack or self.src) / ".agents" / "bin" / "team"
        done = subprocess.run([sys.executable, str(team), "init", *args], cwd=cwd or self.base, capture_output=True,
                              text=True, env=env or self.env, timeout=120)
        return done.returncode, done.stdout, done.stderr

    def install_md(self, into: Path) -> None:
        """INSTALL.md step 1 as it was written up to 0.2.5 (STEP_1_UNTIL_0_2_5), from the same source, in into:
        installs made that way and installs made by team init hold the same files and the same manifest."""
        script = STEP_1_UNTIL_0_2_5
        self.assertIn(URL, script)
        self.assertEqual(fenced_block(INSTALL, "1."), "")  # since T-65 step 1 names install.sh and team init
        scratch = self.base / "scratch"
        scratch.mkdir(exist_ok=True)
        subprocess.run(["bash", "-eu", "-c", script.replace(URL, f"file://{self.bare}")], cwd=into, check=True,
                       capture_output=True, env={**self.env, "TMPDIR": str(scratch)})

    # ---- what it writes

    def test_a_fresh_folder_gets_what_install_md_step_1_gives_it(self):
        code, out, err = self.init(str(self.dir))
        self.assertEqual(code, 0, out + err)
        other = self.base / "by-install-md"
        other.mkdir()
        self.install_md(other)
        mine, theirs = tree(self.dir / ".agents"), tree(other / ".agents")
        self.assertEqual(sorted(mine), sorted(theirs))
        self.assertEqual(mine, theirs)
        self.assertEqual((self.dir / MANIFEST).read_bytes(), (other / MANIFEST).read_bytes())
        self.assertNotIn(".agents/team/", (self.dir / MANIFEST).read_text())
        self.assertNotIn("kept:", out)
        self.assertEqual(out.rstrip("\n").splitlines()[-1], f"next: cd {shlex.quote(str(self.dir))} && .agents/bin/team setup")

    def test_files_that_were_there_are_kept_named_and_left_out_of_the_manifest(self):
        for into in (self.dir, self.base / "by-install-md"):
            (into / ".agents" / "skills").mkdir(parents=True)
            (into / ".agents" / "rules.md").write_text("our own rules\n")
            (into / ".agents" / "mytool.sh").write_text("my own tool\n")
            (into / ".agents" / "skills" / "custom.md").write_text("our own skill\n")
        code, out, err = self.init(str(self.dir))
        self.assertEqual(code, 0, out + err)
        self.install_md(self.base / "by-install-md")
        self.assertEqual(tree(self.dir / ".agents"), tree(self.base / "by-install-md" / ".agents"))
        self.assertEqual((self.dir / ".agents" / "rules.md").read_text(), "our own rules\n")
        self.assertIn("kept: .agents/rules.md", out)
        self.assertNotIn("mytool", out)
        self.assertNotIn(".agents/rules.md\n", (self.dir / MANIFEST).read_text())
        self.assertLess(out.index("kept: .agents/rules.md"), out.index("next: cd "))

    def test_the_folder_defaults_to_the_current_one(self):
        code, out, err = self.init(cwd=self.dir)
        self.assertEqual(code, 0, out + err)
        self.assertTrue((self.dir / ".agents" / "START.md").is_file())

    def test_it_needs_no_git_and_writes_no_bytecode(self):
        bin_dir = self.base / "bin"
        bin_dir.mkdir()
        (bin_dir / "python3").symlink_to(sys.executable)
        code, out, err = self.init(str(self.dir), env={**self.env, "PATH": str(bin_dir)})
        self.assertEqual(code, 0, out + err)
        self.assertTrue((self.dir / ".agents" / "bin" / "team").is_file())
        self.assertFalse(any("__pycache__" in name for name in tree(self.dir)))

    def test_runtime_files_of_the_source_team_stay_behind(self):
        pack = self.base / "pack"
        shutil.copytree(self.src, pack, symlinks=True)
        team = pack / ".agents" / "team"
        for name, text in (("env/worker/storage/notes", "a bot's own data\n"), (".salt", "hmac key\n"),
                           ("logs/lead.jsonl", "{}\n"), ("events/1.json", "{}\n"), ("bots/.env", "A=b\n"),
                           ("logs/.index.sqlite", "cache\n"), ("bots/worker.env", "A=b\n")):
            (team / name).parent.mkdir(parents=True, exist_ok=True)
            (team / name).write_text(text)
        code, out, err = self.init(str(self.dir), pack=pack)
        self.assertEqual(code, 0, out + err)
        got = tree(self.dir / ".agents" / "team")
        for name in ("env/worker", ".salt", "logs/lead.jsonl", "events", "bots/.env", "logs/.index.sqlite",
                     "bots/worker.env"):
            self.assertNotIn(name, got)
        self.assertIn("env/README.md", got)
        self.assertIn("logs/README.md", got)

    def test_an_installed_team_is_not_a_pack_to_init_from(self):
        pack = self.base / "pack"
        shutil.copytree(self.src, pack, symlinks=True)
        (pack / MANIFEST).write_text(".agents/START.md\n")
        code, out, err = self.init(str(self.dir), pack=pack)
        self.assertEqual(code, 1, out + err)
        self.assertIn("installed team", err)
        self.assertEqual(tree(self.dir), {})

    def test_a_pack_with_a_name_for_keys_or_bot_data_is_refused(self):
        for name in (".agents/connectors/auth.json", ".agents/skills/keys/note.md", ".agents/bots/.env.local",
                     ".agents/skills/deploy.key", ".agents/skills/cert.pem", ".agents/skills/storage/x.md",
                     ".agents/skills/logins/x.md"):
            with self.subTest(name=name):
                pack = self.base / ("pack-" + name.replace("/", "-"))
                shutil.copytree(self.src, pack, symlinks=True)
                (pack / name).parent.mkdir(parents=True, exist_ok=True)
                (pack / name).write_text("x\n")
                code, out, err = self.init(str(self.dir), pack=pack)
                self.assertEqual(code, 1, out + err)
                self.assertIn(name, err)
                self.assertEqual(tree(self.dir), {})

    def test_a_working_teams_data_in_the_packs_team_folder_is_refused(self):
        for name in ("team/flows/T-1/state.json", "team/receipts/r1", "team/keys/id_ed25519", "team/logins/auth.json",
                     "team/storage/bot1/token", "team/secrets/API_TOKEN", "team/auth.json"):
            with self.subTest(name=name):
                pack = self.base / ("pack-" + name.replace("/", "-"))
                shutil.copytree(self.src, pack, symlinks=True)
                (pack / ".agents" / name).parent.mkdir(parents=True, exist_ok=True)
                (pack / ".agents" / name).write_text("x\n")
                code, out, err = self.init(str(self.dir), pack=pack)
                self.assertEqual(code, 1, out + err)
                self.assertIn(".agents/team/" + name.split("/")[1], err)
                self.assertEqual(tree(self.dir), {})

    def test_a_fifo_in_the_pack_is_refused_without_waiting_on_it(self):
        pack = self.base / "pack"
        shutil.copytree(self.src, pack, symlinks=True)
        os.mkfifo(pack / ".agents" / "skills" / "pipe.md")
        code, out, err = self.init(str(self.dir), pack=pack)
        self.assertEqual(code, 1, out + err)
        self.assertIn(".agents/skills/pipe.md is not a regular file", err)
        self.assertEqual(tree(self.dir), {})

    def test_a_pack_file_holding_a_key_like_value_is_refused(self):
        pack = self.base / "pack"
        shutil.copytree(self.src, pack, symlinks=True)
        (pack / ".agents" / "skills" / "leak.md").write_text("example: AKIAIOSFODNN7EXAMPLE\n")
        code, out, err = self.init(str(self.dir), pack=pack)
        self.assertEqual(code, 1, out + err)
        self.assertIn(".agents/skills/leak.md holds a stored secret value", err)
        self.assertEqual(tree(self.dir), {})

    def test_bytecode_in_the_pack_stays_behind(self):
        pack = self.base / "pack"
        shutil.copytree(self.src, pack, symlinks=True)
        (pack / ".agents" / "bin" / "teamlib" / "__pycache__").mkdir()
        (pack / ".agents" / "bin" / "teamlib" / "__pycache__" / "core.cpython-39.pyc").write_bytes(b"\0")
        (pack / ".agents" / "skills" / "stray.pyc").write_bytes(b"\0")
        code, out, err = self.init(str(self.dir), pack=pack)
        self.assertEqual(code, 0, out + err)
        self.assertFalse(any("pyc" in name or "__pycache__" in name for name in tree(self.dir / ".agents")))

    def test_a_link_in_the_pack_is_refused(self):
        pack = self.base / "pack"
        shutil.copytree(self.src, pack, symlinks=True)
        (pack / ".agents" / "skills" / "elsewhere.md").symlink_to("/etc/hostname")
        code, out, err = self.init(str(self.dir), pack=pack)
        self.assertEqual(code, 1, out + err)
        self.assertIn(".agents/skills/elsewhere.md is a link", err)
        self.assertEqual(tree(self.dir), {})

    # ---- adapters

    def test_agents_md_gets_the_team_line_once_and_keeps_its_text(self):
        (self.dir / "AGENTS.md").write_bytes(b"# Our rules\nBe kind.")
        code, out, err = self.init(str(self.dir))
        self.assertEqual(code, 0, out + err)
        self.assertEqual((self.dir / "AGENTS.md").read_text(), f"# Our rules\nBe kind.\n{LINE}\n")
        self.assertFalse((self.dir / "CLAUDE.md").exists() or (self.dir / "GEMINI.md").exists())
        other = self.base / "other"
        other.mkdir()
        (other / "AGENTS.md").write_text(f"x\n{LINE}\n")
        code, out, err = self.init(str(other))
        self.assertEqual(code, 0, out + err)
        self.assertEqual((other / "AGENTS.md").read_text(), f"x\n{LINE}\n")
        # The line inside a longer line is not the line; a CRLF file gets a CRLF line.
        third = self.base / "third"
        third.mkdir()
        (third / "AGENTS.md").write_bytes(f"Note: {LINE} (quoted)\r\n".encode())
        code, out, err = self.init(str(third), "--adapter", "claude", "--adapter", "claude")
        self.assertEqual(code, 0, out + err)
        self.assertEqual((third / "AGENTS.md").read_bytes(), f"Note: {LINE} (quoted)\r\n{LINE}\r\n".encode())
        self.assertEqual((third / "CLAUDE.md").read_text(), "@AGENTS.md\n")

    def test_the_users_own_text_is_never_rewritten_or_masked(self):
        # A documentation example key: init adds its line at the end and leaves every byte before it alone.
        ours = b"# Rules\nexample key: AKIAIOSFODNN7EXAMPLE\n"
        for name in ("AGENTS.md", "CLAUDE.md"):
            (self.dir / name).write_bytes(ours)
        code, out, err = self.init(str(self.dir), "--adapter", "claude")
        self.assertEqual(code, 0, out + err)
        self.assertEqual((self.dir / "AGENTS.md").read_bytes(), ours + LINE.encode() + b"\n")
        self.assertEqual((self.dir / "CLAUDE.md").read_bytes(), ours + b"@AGENTS.md\n")

    def test_an_adapter_file_with_a_second_name_is_refused(self):
        elsewhere = self.base / "shared.md"
        elsewhere.write_text("# shared\n")
        os.link(elsewhere, self.dir / "AGENTS.md")
        code, out, err = self.init(str(self.dir))
        self.assertEqual(code, 1, out + err)
        self.assertIn("AGENTS.md has another name (a hard link)", err)
        self.assertEqual(elsewhere.read_text(), "# shared\n")
        self.assertEqual(sorted(tree(self.dir)), ["AGENTS.md"])

    def test_adapters_for_claude_and_gemini_and_the_settings_left_to_the_human(self):
        (self.dir / "CLAUDE.md").write_text("# Notes\nSee @AGENTS.md first.\n")
        (self.dir / "GEMINI.md").write_text("# Notes\n")
        code, out, err = self.init(str(self.dir), "--adapter", "claude", "--adapter", "gemini")
        self.assertEqual(code, 0, out + err)
        self.assertEqual((self.dir / "AGENTS.md").read_text(), f"{LINE}\n")
        self.assertEqual((self.dir / "CLAUDE.md").read_text(), "# Notes\nSee @AGENTS.md first.\n")
        self.assertEqual((self.dir / "GEMINI.md").read_text(), "# Notes\n@AGENTS.md\n")
        self.assertFalse((self.dir / ".claude").exists())
        for want in (fenced_block(INSTALL, "2.", "json", 1), fenced_block(INSTALL, "2.", "json", 2)):
            self.assertTrue(want.strip() and json.loads(want))
            self.assertIn(want.strip(), out)
        fresh = self.base / "fresh"
        fresh.mkdir()
        code, out, err = self.init(str(fresh), "--adapter", "claude")
        self.assertEqual(code, 0, out + err)
        self.assertEqual((fresh / "CLAUDE.md").read_text(), "@AGENTS.md\n")
        self.assertFalse((fresh / "GEMINI.md").exists())

    def test_an_unknown_adapter_or_option_is_a_usage_error(self):
        for args in (["--adapter", "cursor"], ["--adapter"], ["--force"], [str(self.dir), str(self.dir)]):
            with self.subTest(args=args):
                code, out, err = self.init(*args, cwd=self.dir)
                self.assertEqual(code, 2, out + err)
                self.assertIn("usage: team init", err)
                self.assertEqual(tree(self.dir), {})

    # ---- refusals: nothing written

    def test_a_folder_with_a_team_is_refused(self):
        (self.dir / ".agents").mkdir()
        (self.dir / ".agents" / "START.md").write_text("ours\n")
        before = tree(self.dir)
        code, out, err = self.init(str(self.dir))
        self.assertEqual(code, 1, out + err)
        self.assertIn("this folder has the team: use team update", err)
        self.assertEqual(tree(self.dir), before)

    def test_the_pack_and_the_folder_must_not_overlap(self):
        pack = self.base / "pack"
        shutil.copytree(self.src, pack, symlinks=True)
        inside = pack / "sub"
        inside.mkdir()
        before = tree(pack)
        for target in (pack, inside):
            with self.subTest(target=target.name):
                code, out, err = self.init(str(target), pack=pack)
                self.assertEqual(code, 2, out + err)
                self.assertEqual(tree(pack), before)
        self.assertEqual(tree(self.dir), {})

    def test_a_release_unpacked_inside_the_folder_installs_and_stays_as_it_is(self):
        pack = self.dir / "wouf-release"
        shutil.copytree(self.src, pack, symlinks=True)
        before = tree(pack)
        code, out, err = self.init(cwd=self.dir, pack=pack)
        self.assertEqual(code, 0, out + err)
        self.assertTrue((self.dir / ".agents" / "START.md").is_file())
        self.assertEqual(tree(pack), before)
        self.assertNotIn("wouf-release", (self.dir / MANIFEST).read_text())

    def test_a_folder_that_is_not_there_is_refused(self):
        code, out, err = self.init(str(self.base / "missing"))
        self.assertEqual(code, 2, out + err)
        self.assertFalse((self.base / "missing").exists())

    def test_links_on_the_way_are_refused_and_nothing_is_written_through_them(self):
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "rules.md").write_text("outside\n")
        cases = {
            ".agents": lambda d: (d / ".agents").symlink_to(outside),
            ".agents/skills": lambda d: ((d / ".agents").mkdir(), (d / ".agents" / "skills").symlink_to(outside)),
            ".agents/rules.md": lambda d: ((d / ".agents").mkdir(),
                                           (d / ".agents" / "rules.md").symlink_to(outside / "rules.md")),
            "AGENTS.md": lambda d: (d / "AGENTS.md").symlink_to(outside / "rules.md"),
            "CLAUDE.md": lambda d: (d / "CLAUDE.md").symlink_to(outside / "rules.md"),
        }
        for name, make in cases.items():
            with self.subTest(link=name):
                target = self.base / ("t-" + name.replace("/", "-"))
                target.mkdir()
                make(target)
                before, outside_before = tree(target), tree(outside)
                code, out, err = self.init(str(target), "--adapter", "claude")
                self.assertEqual(code, 1, out + err)
                self.assertIn(name, err)
                self.assertEqual(tree(target), before)
                self.assertEqual(tree(outside), outside_before)

    def test_a_file_where_a_folder_belongs_is_refused(self):
        (self.dir / ".agents").mkdir()
        (self.dir / ".agents" / "skills").write_text("a file, not a folder\n")
        before = tree(self.dir)
        code, out, err = self.init(str(self.dir))
        self.assertEqual(code, 1, out + err)
        self.assertIn("refused: .agents/skills is not a folder; nothing was written", err)
        self.assertEqual(tree(self.dir), before)

    def test_a_folder_or_a_manifest_where_a_pack_file_belongs_is_refused_before_any_write(self):
        for rel, why in ((".agents/rules.md", ".agents/rules.md is not a regular file"),
                         (MANIFEST, f"{MANIFEST} is there already")):
            with self.subTest(rel=rel):
                root = self.base / ("p-" + rel.replace("/", "-"))
                (root / rel).parent.mkdir(parents=True)
                (root / rel).mkdir() if rel.endswith("rules.md") else (root / rel).write_text("x\n")
                before = tree(root)
                code, out, err = self.init(str(root))
                self.assertEqual(code, 1, out + err)
                self.assertIn(f"refused: {why}; nothing was written", err)
                self.assertEqual(tree(root), before)

    def test_a_copy_that_fails_half_way_removes_what_it_made(self):
        (self.dir / "AGENTS.md").write_text("# ours\n")
        (self.dir / ".agents").mkdir()
        (self.dir / ".agents" / "mine.md").write_text("mine\n")
        before = tree(self.dir)
        driver = (
            "import errno, sys\n"
            "from importlib.machinery import SourceFileLoader\n"
            "from importlib.util import module_from_spec, spec_from_loader\n"
            "loader = SourceFileLoader('wouf_team', sys.argv[1])\n"
            "module = module_from_spec(spec_from_loader('wouf_team', loader))\n"
            "loader.exec_module(module)\n"
            "from teamlib import init\n"
            "real, calls = init.write_new, []\n"
            "def failing(*args):\n"
            "    calls.append(args)\n"
            "    if len(calls) == int(sys.argv[3]):\n"
            "        raise KeyboardInterrupt() if sys.argv[4] == 'ctrl-c' else OSError(errno.ENOSPC, 'No space left')\n"
            "    return real(*args)\n"
            "init.write_new = failing\n"
            "try:\n"
            "    init.do_init([sys.argv[2], '--adapter', 'claude'])\n"
            "except SystemExit as stop:\n"
            "    sys.exit(stop.code)\n"
        )
        team = str(self.src / ".agents" / "bin" / "team")
        files = sum(1 for entry in self.src_tree.values() if entry is not None)
        # Inside the pack copy; after it, at CLAUDE.md (AGENTS.md has its line by then); Ctrl-C inside the copy.
        for nth, how in ((40, "full"), (files + 2, "full"), (40, "ctrl-c")):
            with self.subTest(nth=nth, how=how):
                done = subprocess.run([sys.executable, "-I", "-B", "-c", driver, team, str(self.dir), str(nth), how],
                                      capture_output=True, text=True, env=self.env, timeout=120)
                self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
                if how == "full":
                    self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                    self.assertIn("No space left", done.stderr)
                self.assertEqual(tree(self.dir), before)

    def test_a_link_put_on_the_way_while_it_runs_is_not_followed_and_undo_stays_inside(self):
        # Another writer in the folder swaps .agents/skills for a link to a folder of its choosing right after
        # init wrote skills/_template.md; the next write there fails, and undo removes nothing through the link.
        driver = (
            "import errno, os, sys\n"
            "from importlib.machinery import SourceFileLoader\n"
            "from importlib.util import module_from_spec, spec_from_loader\n"
            "loader = SourceFileLoader('wouf_team', sys.argv[1])\n"
            "module = module_from_spec(spec_from_loader('wouf_team', loader))\n"
            "loader.exec_module(module)\n"
            "from teamlib import init\n"
            "real, root, outside, swapped = init.write_new, sys.argv[2], sys.argv[3], []\n"
            "def racing(base, rel, *rest):\n"
            "    if swapped and sys.argv[4] == 'fail':\n"
            "        raise OSError(errno.ENOSPC, 'No space left')\n"
            "    real(base, rel, *rest)\n"
            "    if rel == '.agents/skills/_template.md':\n"
            "        skills = os.path.join(root, '.agents', 'skills')\n"
            "        os.rename(skills, skills + '.moved')\n"
            "        os.symlink(outside, skills)\n"
            "        swapped.append(rel)\n"
            "init.write_new = racing\n"
            "try:\n"
            "    init.do_init([root])\n"
            "except SystemExit as stop:\n"
            "    sys.exit(stop.code)\n"
        )
        team = str(self.src / ".agents" / "bin" / "team")
        for how in ("next-write", "fail"):
            with self.subTest(how=how):
                root, outside = self.base / f"project-{how}", self.base / f"victim-{how}"
                root.mkdir()
                outside.mkdir()
                (outside / "_template.md").write_text("USER DATA\n")
                before = tree(outside)
                done = subprocess.run([sys.executable, "-I", "-B", "-c", driver, team, str(root), str(outside), how],
                                      capture_output=True, text=True, env=self.env, timeout=120)
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertEqual(tree(outside), before)


if __name__ == "__main__":
    unittest.main()
